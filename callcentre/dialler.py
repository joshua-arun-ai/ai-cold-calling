"""Works through campaigns: picks who to call next, dials, and records what happened.

Two ideas here come from AI Native Call Center. Every dial goes through one gate
(`_claim`) that re-checks the do-not-call list at the last moment, and an attempt
is written down before the line is asked to dial, so a crash can never lead to
the same person being called twice. See THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, time, timedelta, timezone
from typing import Callable

from callcentre import flows
from callcentre.lines import CallResult, Line, NotPlaced, Unconfirmed, open_line
from callcentre.rules import OUTCOMES, Policy, Window, settle, tripped
from callcentre.store import Store, stamp
from engine.calls import UK, mask

logger = logging.getLogger(__name__)

DEFAULT_SETTINGS = {
    "days": [0, 1, 2, 3, 4], "start": "09:00", "end": "18:00",
    "at_once": 1, "per_minute": 5, "per_day": 100, "max_attempts": 3, "gap_hours": 24,
}
LIMITS = {"at_once": (1, 10), "per_minute": (1, 30), "per_day": (1, 2000), "max_attempts": (1, 5), "gap_hours": (1, 720)}

# Practice campaigns ignore the clock and never wait longer than this between tries.
PRACTICE_WAIT = 4.0
LOST_AFTER = timedelta(minutes=2)  # still "placing" after this long means we crashed mid-dial
STUCK_AFTER = timedelta(hours=1)
LOOK_EVERY = timedelta(seconds=30)


def check_settings(raw: dict) -> dict:
    """Fill in defaults and refuse anything outside the limits."""
    if unknown := raw.keys() - DEFAULT_SETTINGS.keys():
        raise ValueError(f"Unknown setting {sorted(unknown)[0]}")
    settings = {**DEFAULT_SETTINGS, **raw}
    for name, (low, high) in LIMITS.items():
        value = settings[name]
        if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
            raise ValueError(f"{name.replace('_', ' ')} must be a whole number from {low} to {high}")
    window_of(settings)
    return settings


def window_of(settings: dict) -> Window:
    try:
        return Window(tuple(settings["days"]), time.fromisoformat(settings["start"]), time.fromisoformat(settings["end"]))
    except TypeError:
        raise ValueError("Calling days and times are not readable") from None


class Dialler:
    def __init__(self, store: Store, line_for: Callable[[str], Line] = open_line):
        self.store, self._line_for = store, line_for
        self._flows: dict[int, list[flows.Flow]] = {}
        self._looked: dict[int, datetime] = {}
        self._ticking = threading.Lock()

    def versions(self, campaign: dict) -> list[flows.Flow]:
        """The campaign's flows as they were when it was created. Later edits do not change a campaign."""
        if campaign["id"] not in self._flows:
            self._flows[campaign["id"]] = [flows.parse(v["spec"]) for v in campaign["versions"]]
        return self._flows[campaign["id"]]

    # --- Starting and stopping ---------------------------------------------

    def start(self, campaign_id: int, now: datetime | None = None) -> None:
        now = now or datetime.now(timezone.utc)
        with self.store.together():
            campaign = self.store.one("SELECT * FROM campaigns WHERE id = ?", campaign_id)
            if campaign["status"] == "running":
                raise ValueError("This campaign is already running")
            if campaign["status"] == "finished" and not self.store.value(
                    "SELECT 1 FROM contacts WHERE campaign_id = ? AND state = 'blocked'", campaign_id):
                raise ValueError("This campaign has finished")
            # Give people who were blocked another look: consent may have been added since.
            self.store.run("UPDATE contacts SET state = 'waiting', reason = NULL WHERE campaign_id = ? AND state = 'blocked'",
                           campaign_id)
            self.store.run("UPDATE campaigns SET status = 'running', pause_reason = NULL, resumed_at = ? WHERE id = ?",
                           stamp(now), campaign_id)
            self.store.log("Campaign started", campaign_id, now)

    def pause(self, campaign_id: int, reason: str, now: datetime | None = None) -> None:
        with self.store.together():
            if self.store.run("UPDATE campaigns SET status = 'paused', pause_reason = ? WHERE id = ? AND status = 'running'",
                              reason, campaign_id):
                self.store.log(f"Paused: {reason}", campaign_id, now)

    # --- The loop ----------------------------------------------------------

    def tick(self, now: datetime | None = None) -> None:
        """Do everything that is due. Safe to call as often as you like."""
        with self._ticking:
            now = now or datetime.now(timezone.utc)
            self._check_open_calls(now)
            for campaign in self.store.all("SELECT * FROM campaigns WHERE status = 'running' ORDER BY id"):
                try:
                    self._run_campaign(campaign, now)
                except Exception:
                    logger.exception("Campaign %s failed", campaign["id"])
                    self.pause(campaign["id"], "Something went wrong in the app. See the log", now)

    def _run_campaign(self, campaign: dict, now: datetime) -> None:
        settings, practice = campaign["settings"], campaign["line"] == "practice"
        left = self.store.value(
            "SELECT count(*) FROM contacts WHERE campaign_id = ? AND state IN ('waiting', 'calling', 'check')", campaign["id"])
        if not left:
            with self.store.together():
                self.store.run("UPDATE campaigns SET status = 'finished' WHERE id = ?", campaign["id"])
                self.store.log("Campaign finished", campaign["id"], now)
            return
        if not practice and not window_of(settings).is_open(now):
            return
        try:
            line = self._line_for(campaign["line"])
        except ValueError as e:
            self.pause(campaign["id"], str(e), now)
            return
        while self._has_room(campaign, now):
            contact = self.store.one(
                "SELECT * FROM contacts WHERE campaign_id = ? AND state = 'waiting' AND next_at <= ? ORDER BY next_at, id",
                campaign["id"], stamp(now))
            if not contact:
                return
            attempt = self._claim(campaign, contact, now)
            if attempt and not self._dial(campaign, contact, attempt, line, now):
                return

    def _has_room(self, campaign: dict, now: datetime) -> bool:
        settings = campaign["settings"]
        if self.store.value("SELECT status FROM campaigns WHERE id = ?", campaign["id"]) != "running":
            return False
        busy = self.store.value(
            "SELECT count(*) FROM attempts WHERE campaign_id = ? AND status IN ('placing', 'unconfirmed', 'live')", campaign["id"])
        if busy >= settings["at_once"]:
            return False
        if campaign["line"] == "practice":
            return True
        started = "SELECT count(*) FROM attempts WHERE campaign_id = ? AND started_at > ?"
        midnight = datetime.combine(now.astimezone(UK).date(), time(0), tzinfo=UK)
        return (self.store.value(started, campaign["id"], stamp(now - timedelta(minutes=1))) < settings["per_minute"]
                and self.store.value(started, campaign["id"], stamp(midnight)) < settings["per_day"])

    def _claim(self, campaign: dict, contact: dict, now: datetime) -> dict | None:
        """The one gate every dial goes through. Returns the attempt to dial, or None if it must not happen."""
        practice, number = campaign["line"] == "practice", contact["number"]
        with self.store.together():
            if entry := self.store.do_not_call(number, practice):
                self._park(contact, "do_not_call", f"On the do-not-call list ({entry['source']})")
                return None
            if not self.store.consent(campaign["business_id"], number):
                self._park(contact, "blocked", "No record that they agreed to AI calls from this business")
                return None
            flow = self.versions(campaign)[contact["version"]]
            if missing := sorted(v for v in flow.variables() if not contact["details"].get(v.lower())):
                self._park(contact, "blocked", f"The lead list has no {missing[0]} for this person")
                return None
            if not practice:
                gap = timedelta(hours=campaign["settings"]["gap_hours"])
                last = self.store.value(
                    "SELECT max(started_at) FROM attempts WHERE number = ? AND line != 'practice' AND status != 'not_placed'"
                    " AND (campaign_id != ? OR status != 'finished')", number, campaign["id"])
                if last and datetime.fromisoformat(last) + gap > now:
                    again = window_of(campaign["settings"]).next_open(datetime.fromisoformat(last) + gap)
                    self.store.run("UPDATE contacts SET next_at = ?, reason = ? WHERE id = ?",
                                   stamp(again), "Waiting: another campaign called them recently", contact["id"])
                    return None
            if not self.store.run("UPDATE contacts SET state = 'calling', reason = NULL WHERE id = ? AND state = 'waiting'",
                                  contact["id"]):
                return None  # another copy of the app got there first
            attempt_id = self.store.add(
                "attempts", campaign_id=campaign["id"], contact_id=contact["id"], number=number, line=campaign["line"],
                version=contact["version"], status="placing", started_at=stamp(now))
            return self.store.one("SELECT * FROM attempts WHERE id = ?", attempt_id)

    def _park(self, contact: dict, state: str, reason: str) -> None:
        self.store.run("UPDATE contacts SET state = ?, reason = ? WHERE id = ?", state, reason, contact["id"])

    def _dial(self, campaign: dict, contact: dict, attempt: dict, line: Line, now: datetime) -> bool:
        """Ask the line to call. Returns False when the campaign had to stop."""
        flow = self.versions(campaign)[contact["version"]]
        try:
            call_id = line.place(attempt, flow, contact["details"])
        except NotPlaced as e:
            if e.kind == "setup":
                with self.store.together():
                    self.store.run("UPDATE attempts SET status = 'not_placed', ended_at = ?, ended_reason = ? WHERE id = ?",
                                   stamp(now), str(e), attempt["id"])
                    self.store.run("UPDATE contacts SET state = 'waiting' WHERE id = ?", contact["id"])
                    self.pause(campaign["id"], str(e), now)
                return False
            self.finish(attempt, CallResult("bad_number" if e.kind == "number" else "line_problem", ended_reason=str(e)), now)
            return True
        except Unconfirmed as e:
            self._mark_unconfirmed(attempt, str(e))
            return True
        except Exception as e:
            # We cannot tell how far it got, so treat it as possibly dialled and stop to be safe.
            logger.exception("Placing attempt %s failed", attempt["id"])
            self._mark_unconfirmed(attempt, f"The app failed while placing the call ({type(e).__name__})")
            self.pause(campaign["id"], "The app failed while placing a call. See the log", now)
            return False
        self.store.run("UPDATE attempts SET status = 'live', call_id = ? WHERE id = ?", call_id, attempt["id"])
        return True

    def _mark_unconfirmed(self, attempt: dict, reason: str) -> None:
        with self.store.together():
            self.store.run("UPDATE attempts SET status = 'unconfirmed', ended_reason = ? WHERE id = ? AND status IN ('placing', 'live')",
                           reason, attempt["id"])
            self.store.run("UPDATE contacts SET state = 'check', reason = ? WHERE id = ?",
                           "We do not know if this call rang. It will not be called again until someone checks",
                           attempt["contact_id"])

    # --- Calls in progress ---------------------------------------------------

    def _check_open_calls(self, now: datetime) -> None:
        for attempt in self.store.all("SELECT * FROM attempts WHERE status IN ('placing', 'unconfirmed', 'live') ORDER BY id"):
            started = datetime.fromisoformat(attempt["started_at"])
            if attempt["status"] == "placing":
                if now - started > LOST_AFTER:
                    self._mark_unconfirmed(attempt, "The app stopped while placing this call")
                continue
            if attempt["status"] == "unconfirmed":
                if now - started > STUCK_AFTER or now - self._looked.get(attempt["id"], started - LOOK_EVERY) < LOOK_EVERY:
                    continue
                self._looked[attempt["id"]] = now
            try:
                self._check_one(attempt, now)
            except Exception as e:
                logger.warning("Could not check attempt %s: %s", attempt["id"], e)
                if attempt["status"] == "live" and now - started > STUCK_AFTER:
                    self._mark_unconfirmed(attempt, "Lost track of this call")

    def _check_one(self, attempt: dict, now: datetime) -> None:
        line = self._line_for(attempt["line"])
        if attempt["status"] == "unconfirmed":
            if call_id := attempt["call_id"] or line.find(attempt):
                with self.store.together():
                    self.store.run("UPDATE attempts SET status = 'live', call_id = ?, ended_reason = NULL WHERE id = ?",
                                   call_id, attempt["id"])
                    self.store.run("UPDATE contacts SET state = 'calling', reason = NULL WHERE id = ?", attempt["contact_id"])
            return
        campaign = self.store.one("SELECT * FROM campaigns WHERE id = ?", attempt["campaign_id"])
        contact = self.store.one("SELECT * FROM contacts WHERE id = ?", attempt["contact_id"])
        flow = self.versions(campaign)[attempt["version"]]
        if result := line.check(attempt, flow, contact["details"], now):
            self.finish(attempt, result, now)
        elif now - datetime.fromisoformat(attempt["started_at"]) > STUCK_AFTER:
            self._mark_unconfirmed(attempt, "The line still says this call is going after an hour")

    def resolve(self, attempt_id: int, rang: bool, now: datetime | None = None) -> None:
        """A person has checked a call we lost track of."""
        now = now or datetime.now(timezone.utc)
        attempt = self.store.one("SELECT * FROM attempts WHERE id = ?", attempt_id)
        if not attempt or attempt["status"] != "unconfirmed":
            raise ValueError("This call does not need checking")
        reason = "Checked by a person: it rang" if rang else "Checked by a person: it never rang"
        self.finish(attempt, CallResult("unclear" if rang else "line_problem", ended_reason=reason), now)

    def finish(self, attempt: dict, call: CallResult, now: datetime) -> None:
        """Record how an attempt went and decide what happens to the lead."""
        assert call.outcome in OUTCOMES
        practice = attempt["line"] == "practice"
        with self.store.together():
            changed = self.store.run(
                "UPDATE attempts SET status = 'finished', ended_at = ?, outcome = ?, result = ?, ai_failed = ?, ended_reason = ?,"
                " transcript = ?, summary = ?, interest = ?, when_text = ?, cost_usd = ?, recording_url = ?"
                " WHERE id = ? AND status IN ('placing', 'unconfirmed', 'live')",
                stamp(now), call.outcome, call.result, int(call.ai_failed), call.ended_reason, json.dumps(call.transcript),
                call.summary, call.interest, call.when, call.cost_usd, call.recording_url, attempt["id"])
            if not changed:
                return
            campaign = self.store.one("SELECT * FROM campaigns WHERE id = ?", attempt["campaign_id"])
            contact = self.store.one("SELECT * FROM contacts WHERE id = ?", attempt["contact_id"])
            if call.opted_out:
                self.store.add_do_not_call([attempt["number"]], "asked on a call", f"Campaign: {campaign['name']}", practice, now)
                self.store.log(f"{mask(attempt['number'])} asked not to be called again", campaign["id"], now)

            line_retries = contact["line_retries"] + (call.outcome == "line_problem")
            attempts = contact["attempts"] + (call.outcome != "line_problem")
            after = settle(call.outcome, call.opted_out, attempts, line_retries,
                           Policy(max_attempts=campaign["settings"]["max_attempts"]))
            next_at = contact["next_at"]
            if after.wait is not None:
                again = now + timedelta(seconds=min(after.wait, PRACTICE_WAIT) if practice else after.wait)
                next_at = stamp(again if practice else window_of(campaign["settings"]).next_open(again))
            self.store.run("UPDATE contacts SET state = ?, attempts = ?, line_retries = ?, next_at = ?, reason = ? WHERE id = ?",
                           after.state, attempts, line_retries, next_at, OUTCOMES[call.outcome], contact["id"])

            # Only a conversation with a person makes a follow-up. Voicemails never do.
            if call.outcome == "answered" and not call.opted_out:
                kind = call.result if call.result in ("booked", "callback") else "interested" if call.interest == "high" else None
                if kind:
                    self.store.add("follow_ups", attempt_id=attempt["id"], kind=kind, created_at=stamp(now))

            recent = self.store.all(
                "SELECT outcome, ai_failed FROM attempts WHERE campaign_id = ? AND status = 'finished' AND ended_at >= ?"
                " ORDER BY ended_at DESC, id DESC LIMIT 10", campaign["id"], campaign["resumed_at"] or "")
            if why := tripped(["ai_failed" if r["ai_failed"] else r["outcome"] for r in recent]):
                self.pause(campaign["id"], why, now)


class Worker:
    """Runs the dialler in the background while the app is open."""

    def __init__(self, dialler: Dialler, every: float = 1.0):
        self._dialler, self._every = dialler, every
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="dialler", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=35)

    def _run(self) -> None:
        while not self._stop.wait(self._every):
            try:
                self._dialler.tick()
            except Exception:
                logger.exception("The dialler hit a problem and will try again")
