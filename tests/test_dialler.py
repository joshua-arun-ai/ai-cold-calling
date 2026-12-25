import os
import stat
from datetime import datetime, timedelta

import pytest

from callcentre import flows
from callcentre.dialler import DEFAULT_SETTINGS, Dialler, check_settings
from callcentre.lines import CallResult, NotPlaced, PracticeLine, Unconfirmed
from callcentre.store import Store, stamp
from engine.calls import UK

TUESDAY = datetime(2026, 12, 15, 10, 0, tzinfo=UK)
NUMBERS = [f"+4477009001{n:02}" for n in range(1, 13)]
SPEC = next(f for f in flows.starters() if f.name == "Quote follow-up").to_dict()


class FakeLine:
    """Records who was dialled. Results are given by number, or everyone answers."""

    def __init__(self):
        self.dialled, self.results, self.refuse, self.found = [], {}, None, None

    def place(self, attempt, flow, details):
        if self.refuse:
            raise self.refuse
        self.dialled.append(attempt["number"])
        return f"call-{attempt['id']}"

    def find(self, attempt):
        return self.found

    def check(self, attempt, flow, details, now):
        return self.results.get(attempt["number"], CallResult("answered", "not_interested"))


class Desk:
    """A business with one campaign, wired to a fake line."""

    def __init__(self, path=":memory:"):
        self.store, self.line = Store(path), FakeLine()
        self.dialler = Dialler(self.store, lambda kind: self.line)
        self.business = self.store.add("businesses", name="Northgate", created_at=stamp(TUESDAY))

    def campaign(self, count=1, line="vapi", consent=True, details=None, start=True, **settings):
        campaign = self.store.add(
            "campaigns", business_id=self.business, name="Test", line=line, versions=[{"share": 100, "spec": SPEC}],
            settings={**DEFAULT_SETTINGS, "at_once": 10, "per_minute": 30, **settings}, created_at=stamp(TUESDAY))
        for number in NUMBERS[:count]:
            self.store.add("contacts", campaign_id=campaign, number=number, next_at=stamp(TUESDAY),
                           details={"service": "a boiler"} if details is None else details)
        if consent:
            self.store.add_consents(self.business, {n: "Said yes" for n in NUMBERS})
        if start:
            self.dialler.start(campaign, TUESDAY)
        return campaign

    def tick(self, **after):
        self.dialler.tick(TUESDAY + timedelta(**after))

    def contact(self, number=NUMBERS[0]):
        return self.store.one("SELECT * FROM contacts WHERE number = ? ORDER BY id DESC", number)

    def status(self, campaign):
        return self.store.one("SELECT * FROM campaigns WHERE id = ?", campaign)


@pytest.fixture
def desk():
    return Desk()


def test_a_call_is_placed_once_and_recorded(desk):
    campaign = desk.campaign()
    for minute in range(5):
        desk.tick(minutes=minute)
    assert desk.line.dialled == NUMBERS[:1]
    assert desk.contact()["state"] == "done"
    assert desk.status(campaign)["status"] == "finished"


def test_nobody_is_called_without_consent(desk):
    campaign = desk.campaign(consent=False)
    desk.tick()
    assert desk.line.dialled == []
    assert desk.contact()["state"] == "blocked"
    # Once they have agreed, the finished campaign can carry on.
    desk.tick(seconds=1)
    assert desk.status(campaign)["status"] == "finished"
    desk.store.add_consents(desk.business, {NUMBERS[0]: "Said yes"})
    desk.dialler.start(campaign, TUESDAY)
    desk.tick(seconds=2)
    assert desk.line.dialled == NUMBERS[:1]


def test_consent_to_one_business_does_not_cover_another(desk):
    other = desk.store.add("businesses", name="Other", created_at=stamp())
    desk.store.add_consents(other, {NUMBERS[0]: "Said yes to Other"})
    desk.campaign(consent=False)
    desk.tick()
    assert desk.line.dialled == []


def test_do_not_call_is_checked_at_the_last_moment(desk):
    desk.campaign()
    desk.store.add_do_not_call(NUMBERS[:1], "added after the campaign started")
    desk.tick()
    assert desk.line.dialled == []
    assert desk.contact()["state"] == "do_not_call"


def test_opt_out_on_a_call_stops_every_campaign(desk):
    desk.line.results[NUMBERS[0]] = CallResult("answered", "opted_out", opted_out=True)
    desk.campaign()
    desk.tick()
    desk.tick(seconds=5)
    assert desk.store.do_not_call(NUMBERS[0])["source"] == "asked on a call"
    assert desk.store.value("SELECT count(*) FROM follow_ups") == 0
    desk.campaign()
    desk.tick(days=7)
    assert len(desk.line.dialled) == 1


def test_practice_opt_outs_do_not_block_real_calls(desk):
    desk.line.results[NUMBERS[0]] = CallResult("answered", "opted_out", opted_out=True)
    desk.campaign(line="practice")
    desk.tick()
    desk.tick(seconds=5)
    assert desk.store.do_not_call(NUMBERS[0], practice=True)
    assert not desk.store.do_not_call(NUMBERS[0])


def test_no_calls_outside_the_window(desk):
    desk.campaign()
    desk.tick(hours=9)  # 7pm
    desk.tick(days=4)  # Saturday
    assert desk.line.dialled == []
    desk.tick(days=6)  # Monday 10am
    assert len(desk.line.dialled) == 1


def test_retries_wait_and_then_give_up(desk):
    desk.line.results[NUMBERS[0]] = CallResult("no_answer")
    desk.campaign(max_attempts=2)
    desk.tick()
    desk.tick(seconds=30)
    desk.tick(hours=1, minutes=59)
    assert len(desk.line.dialled) == 1
    desk.tick(hours=2, minutes=1)
    desk.tick(hours=2, minutes=2)
    assert len(desk.line.dialled) == 2
    assert desk.contact()["state"] == "exhausted"


def test_a_late_retry_waits_for_the_next_calling_day(desk):
    desk.line.results[NUMBERS[0]] = CallResult("no_answer")
    desk.campaign()
    desk.tick(hours=7, minutes=30)
    desk.tick(hours=7, minutes=31)
    assert datetime.fromisoformat(desk.contact()["next_at"]).astimezone(UK) == TUESDAY.replace(day=16, hour=9)


def test_limits_on_calls_at_once_per_minute_and_per_day(desk):
    desk.campaign(count=12, at_once=3)
    desk.tick()
    assert len(desk.line.dialled) == 3
    other = Desk()
    other.campaign(count=12, per_minute=2, per_day=5)
    for second in range(0, 600, 5):
        other.tick(seconds=second)
        assert len(other.line.dialled) <= 2 * (second // 60 + 1)
    assert len(other.line.dialled) == 5
    other.tick(days=1)
    assert len(other.line.dialled) == 7


def test_two_campaigns_leave_a_gap_between_calls_to_one_person(desk):
    desk.line.results[NUMBERS[0]] = CallResult("no_answer")
    desk.campaign(max_attempts=1)
    desk.tick()
    desk.tick(seconds=5)
    desk.campaign()
    desk.tick(hours=1)
    assert len(desk.line.dialled) == 1
    desk.tick(days=1, minutes=1)
    assert len(desk.line.dialled) == 2


def test_missing_lead_details_block_the_call(desk):
    desk.campaign(details={})
    desk.tick()
    assert desk.line.dialled == []
    assert "service" in desk.contact()["reason"]


def test_a_crash_while_dialling_never_calls_twice(tmp_path):
    desk = Desk(tmp_path / "cc.db")
    desk.campaign()

    class Crash(BaseException):
        pass

    desk.line.refuse = Crash()
    with pytest.raises(Crash):
        desk.tick()
    desk.store.close()

    after = FakeLine()
    store = Store(tmp_path / "cc.db")
    dialler = Dialler(store, lambda kind: after)
    for minute in (0, 1, 3, 60, 60 * 24 * 7):
        dialler.tick(TUESDAY + timedelta(minutes=minute))
    assert after.dialled == []
    assert store.one("SELECT * FROM contacts")["state"] == "check"


def test_a_lost_call_is_found_again(desk):
    desk.line.refuse = Unconfirmed("timed out")
    desk.campaign()
    desk.tick()
    assert desk.contact()["state"] == "check"
    desk.line.refuse, desk.line.found = None, "call-found"
    desk.tick(seconds=31)
    desk.tick(seconds=62)
    assert desk.contact()["state"] == "done"
    assert desk.line.dialled == []


@pytest.mark.parametrize("rang", [True, False])
def test_a_person_can_settle_a_lost_call(desk, rang):
    desk.line.refuse = Unconfirmed("timed out")
    desk.campaign()
    desk.tick()
    desk.dialler.resolve(1, rang, TUESDAY + timedelta(minutes=5))
    assert desk.contact()["state"] == "waiting"
    assert desk.contact()["attempts"] == int(rang)
    with pytest.raises(ValueError):
        desk.dialler.resolve(1, rang)


def test_setup_errors_pause_and_do_not_use_up_the_lead(desk):
    desk.line.refuse = NotPlaced("setup", "Vapi refused the account (401)")
    campaign = desk.campaign(count=3)
    desk.tick()
    assert desk.status(campaign)["pause_reason"] == "Vapi refused the account (401)"
    assert (desk.contact()["state"], desk.contact()["attempts"]) == ("waiting", 0)


def test_a_failing_line_pauses_the_campaign(desk):
    desk.line.refuse = NotPlaced("line", "Could not reach Vapi")
    campaign = desk.campaign(count=12)
    desk.tick()
    assert desk.status(campaign)["status"] == "paused"
    assert desk.store.value("SELECT count(*) FROM attempts") == 5
    # Carrying on starts the count again.
    desk.line.refuse = None
    desk.dialler.start(campaign, TUESDAY + timedelta(minutes=2))
    desk.tick(minutes=2)
    assert desk.status(campaign)["status"] == "running"
    assert len(desk.line.dialled) == 7


def test_pausing_stops_new_calls_but_finishes_live_ones(desk):
    campaign = desk.campaign(count=2, at_once=1)
    desk.tick()
    desk.dialler.pause(campaign, "Paused by you")
    desk.tick(seconds=5)
    assert desk.contact()["state"] == "done"
    assert len(desk.line.dialled) == 1


def test_only_conversations_make_follow_ups(desk):
    desk.line.results = {
        NUMBERS[0]: CallResult("answered", "booked", interest="high"),
        NUMBERS[1]: CallResult("answered", "callback"),
        NUMBERS[2]: CallResult("voicemail", interest="high"),
        NUMBERS[3]: CallResult("answered", "unclear", interest="high"),
    }
    desk.campaign(count=5)
    desk.tick()
    desk.tick(seconds=5)
    assert [f["kind"] for f in desk.store.all("SELECT kind FROM follow_ups ORDER BY id")] == ["booked", "callback", "interested"]


def test_practice_line_acts_out_a_call():
    desk = Desk()
    desk.line = PracticeLine()
    desk.campaign(line="practice", details={"service": "a boiler", "practice": "books"})
    for second in range(20):
        desk.tick(days=4, seconds=second)  # a Saturday: practice ignores the clock
    attempt = desk.store.one("SELECT * FROM attempts")
    assert attempt["result"] == "booked"
    assert "AI assistant" in attempt["transcript"][0]["text"]


@pytest.mark.parametrize("bad", [
    {"at_once": 0}, {"at_once": 11}, {"per_day": "100"}, {"max_attempts": True}, {"start": "07:00"}, {"days": []},
    {"days": 3}, {"start": "nine"}, {"speed": 1},
])
def test_bad_settings_are_refused(bad):
    with pytest.raises(ValueError):
        check_settings(bad)


def test_the_database_is_private(tmp_path):
    path = tmp_path / "private" / "cc.db"
    store = Store(path)
    store.log("hello")
    for file in path.parent.iterdir():
        assert stat.S_IMODE(os.stat(file).st_mode) == 0o600, file.name


def test_changes_happen_together_or_not_at_all(desk):
    with pytest.raises(RuntimeError):
        with desk.store.together():
            desk.store.add_do_not_call(NUMBERS[:1], "test")
            raise RuntimeError
    assert not desk.store.do_not_call(NUMBERS[0])
