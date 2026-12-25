"""Phone lines. A line places one call and later reports how it went.

PracticeLine never touches a phone: it acts out calls with made-up people.
VapiLine places real calls through Vapi.
"""
from __future__ import annotations

import hashlib
import os
import socket
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Protocol
from urllib.parse import urlencode

from callcentre.brain import KeywordBrain, next_turn, open_call
from callcentre.flows import RESULTS, Flow
from engine import outbound
from engine.calls import classify_outcome, is_opt_out
from engine.stacks.common import setup_for
from engine.stacks.vapi_hosted import assistant_payload


@dataclass(frozen=True)
class CallResult:
    outcome: str  # one of rules.OUTCOMES
    result: str | None = None  # one of flows.RESULTS, for answered calls
    opted_out: bool = False
    ai_failed: bool = False
    transcript: list[dict] = field(default_factory=list)
    ended_reason: str = ""
    summary: str = ""
    interest: str = "none"
    when: str = ""
    cost_usd: float | None = None
    recording_url: str | None = None


class NotPlaced(Exception):
    """The line definitely did not dial. kind: number, line or setup (nothing will work until fixed)."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class Unconfirmed(Exception):
    """We asked for a call and never heard back, so it may or may not have dialled."""


class Line(Protocol):
    def place(self, attempt: dict, flow: Flow, details: dict[str, str]) -> str:
        """Dial and return the call's id. Raises NotPlaced or Unconfirmed."""

    def find(self, attempt: dict) -> str | None:
        """Look for a call we never got an id for."""

    def check(self, attempt: dict, flow: Flow, details: dict[str, str], now: datetime) -> CallResult | None:
        """How the call went, or None while it is still going."""


# --- Practice ----------------------------------------------------------------

# Made-up people: what they say, or what the phone does. The last number is how common they are.
PEOPLE = {
    "books": (["Yes, go on then.", "Yes, Tuesday at ten works for me.", "Yes, that's fine."], 18),
    "asks_first": (["Yes, if it's quick.", "How much is it?", "OK yes, Wednesday afternoon is fine.", "Yes."], 10),
    "call_back": (["I'm busy right now, can you call back tomorrow morning?"], 12),
    "declines": (["No thanks, I'm not interested."], 16),
    "opts_out": (["Please don't call me again."], 6),
    "wrong_person": (["You've got the wrong number, there's no one by that name here."], 4),
    "hangs_up": ([], 6),
    "voicemail": ("voicemail", 10),
    "no_answer": ("no_answer", 10),
    "busy": ("busy", 4),
    "bad_number": ("bad_number", 2),
    "line_problem": ("line_problem", 2),
}


def pick_person(number: str) -> str:
    """The same number always meets the same person."""
    roll = int.from_bytes(hashlib.sha256(number.encode()).digest()[:8], "big") % sum(w for _, w in PEOPLE.values())
    for name, (_, weight) in PEOPLE.items():
        roll -= weight
        if roll < 0:
            return name
    raise AssertionError("weights cover every roll")


class PracticeLine:
    """Acts out calls so a campaign can be rehearsed. A lead's "practice" column can name who picks up."""

    def __init__(self, seconds_per_turn: float = 1.0):
        self.seconds_per_turn = seconds_per_turn

    def place(self, attempt: dict, flow: Flow, details: dict[str, str]) -> str:
        person = details.get("practice", "")
        if person not in PEOPLE:
            person = pick_person(attempt["number"])
        return f"practice-{person}-{uuid.uuid4().hex[:8]}"

    def find(self, attempt: dict) -> str | None:
        return None

    def check(self, attempt: dict, flow: Flow, details: dict[str, str], now: datetime) -> CallResult | None:
        person = attempt["call_id"].split("-")[1]
        result = self._act(person, flow, details)
        takes = timedelta(seconds=self.seconds_per_turn * (1 + len(result.transcript)))
        return result if now - datetime.fromisoformat(attempt["started_at"]) >= takes else None

    def _act(self, person: str, flow: Flow, details: dict[str, str]) -> CallResult:
        says, _ = PEOPLE[person]
        if isinstance(says, str):
            return CallResult(says, ended_reason=f"practice: {says.replace('_', ' ')}")
        turn = open_call(flow, details)
        transcript = [{"role": "assistant", "text": turn.text}]
        if not says:
            return CallResult("answered", "done", transcript=transcript, ended_reason="practice: hung up",
                              summary="Picked up and hung up without speaking.")
        brain = KeywordBrain()
        for i in range(8):
            transcript.append({"role": "user", "text": says[min(i, len(says) - 1)]})
            turn = next_turn(brain, flow, details, turn.step.id, transcript)
            transcript.append({"role": "assistant", "text": turn.text})
            if turn.step.is_end:
                break
        ending = turn.step.result or "unclear"
        return CallResult(
            "answered", ending, opted_out=ending == "opted_out", transcript=transcript,
            ended_reason="practice: call finished", summary=f"Practice call. Ended at: {turn.step.title}.",
            interest={"booked": "high", "callback": "medium"}.get(ending, "none"),
            when=max(says, key=len) if ending in ("booked", "callback") else "",
        )


# --- Vapi --------------------------------------------------------------------

_LINE_WORDS = ("sip", "twilio", "vonage", "telnyx", "phone-call-provider", "transport")
_BAD_NUMBER_WORDS = ("misdialed", "unallocated")
_CRM_TO_RESULT = {"Appointment booked": "booked", "Call back": "callback", "Not interested": "not_interested"}


def read_vapi_call(call: dict) -> CallResult:
    """Turn a finished Vapi call into our own result. Reasons: https://docs.vapi.ai/calls/call-ended-reason"""
    reason = (call.get("endedReason") or "").lower()
    transcript = outbound.read_transcript(call)
    data = (call.get("analysis") or {}).get("structuredData")
    data = data if isinstance(data, dict) else {}
    artifact = call.get("artifact") or {}
    spoke = any(t["role"] in ("user", "customer") for t in transcript)
    broke = "error" in reason or "fault" in reason or "failed" in reason
    on_the_line = any(w in reason for w in _LINE_WORDS)
    ai_failed = broke and not on_the_line

    if reason == "voicemail" or data.get("machine") is True:
        outcome = "voicemail"
    elif spoke:
        outcome = "answered"
    elif "busy" in reason:
        outcome = "busy"
    elif "did-not-answer" in reason or "480-temporarily-unavailable" in reason:
        outcome = "no_answer"
    elif any(w in reason for w in _BAD_NUMBER_WORDS):
        outcome = "bad_number"
    elif "rejected" in reason:
        outcome = "rejected"
    elif on_the_line:
        outcome = "line_problem"
    elif reason == "customer-ended-call":
        outcome = "answered"  # picked up and hung up without a word
    else:
        # Silence, or the AI broke before anyone spoke. Someone may have picked up, so wait a day.
        outcome = "unclear"

    # Trust either sign of an opt-out: the model's reading or the words themselves.
    opted_out = data.get("opted_out") is True or data.get("result") == "opted_out" or is_opt_out(transcript)
    result = None
    if outcome == "answered":
        result = data.get("result")
        if opted_out:
            result = "opted_out"
        elif not spoke:
            result = "done"
        elif result not in RESULTS and result != "unclear":
            result = _CRM_TO_RESULT.get(classify_outcome(transcript, reason), "unclear")
    interest = data.get("interest")
    return CallResult(
        outcome, result, opted_out, ai_failed, transcript, call.get("endedReason") or "",
        summary=str(data.get("summary") or "")[:1000],
        interest=interest if interest in ("high", "medium", "low") and outcome == "answered" else "none",
        when=str(data.get("when") or "")[:200],
        cost_usd=call.get("cost"),
        recording_url=artifact.get("recordingUrl") or call.get("recordingUrl"),
    )


class VapiLine:
    ANALYSIS_WAIT = timedelta(seconds=90)

    def __init__(self, api_key: str, phone_number_id: str, opener=urllib.request.urlopen):
        self.api_key, self.phone_number_id, self._opener = api_key, phone_number_id, opener

    @staticmethod
    def call_name(attempt: dict) -> str:
        # Unique to this attempt, so a call whose reply was lost can be found again.
        started = datetime.fromisoformat(attempt["started_at"])
        return f"cc-{attempt['id']}-{int(started.timestamp() * 1000)}"

    def place(self, attempt: dict, flow: Flow, details: dict[str, str]) -> str:
        assistant = assistant_payload(setup_for(flow.script(details), flow.prompt(details)))
        payload = outbound.call_payload(assistant, self.phone_number_id, attempt["number"])
        payload["name"] = self.call_name(attempt)
        try:
            call = outbound._request("POST", "/call", self.api_key, payload, self._opener)
            return call["id"]
        except urllib.error.HTTPError as e:
            raise self._refusal(e) from None
        except urllib.error.URLError as e:
            # Refused, or the address was not found: nothing can have been dialled.
            if isinstance(e.reason, (ConnectionRefusedError, socket.gaierror)):
                raise NotPlaced("line", "Could not reach Vapi") from None
            raise Unconfirmed(f"No answer from Vapi ({e.reason})") from None
        except (OSError, ValueError, KeyError, TypeError) as e:
            raise Unconfirmed(f"No clear answer from Vapi ({type(e).__name__})") from None

    @staticmethod
    def _refusal(e: urllib.error.HTTPError) -> Exception:
        try:
            body = e.read(2000).decode(errors="replace")
        except OSError:
            body = ""
        if e.code in (401, 402, 403):
            return NotPlaced("setup", f"Vapi refused the account ({e.code}). Check the API key and credit")
        if e.code == 429:
            return NotPlaced("line", "Vapi is limiting how many calls can start")
        if e.code >= 500 or e.code == 408:
            return Unconfirmed(f"Vapi had an error ({e.code})")
        if "customer.number" in body or "customer number" in body.lower():
            return NotPlaced("number", "Vapi says the number is not valid")
        return NotPlaced("setup", f"Vapi refused the call settings ({e.code}): {body[:200]}")

    def find(self, attempt: dict) -> str | None:
        since = datetime.fromisoformat(attempt["started_at"]) - timedelta(minutes=1)
        query = urlencode({"createdAtGe": since.isoformat(), "limit": 1000, "phoneNumberId": self.phone_number_id})
        calls = outbound._request("GET", f"/call?{query}", self.api_key, None, self._opener)
        return next((c["id"] for c in calls if c.get("name") == self.call_name(attempt)), None)

    def check(self, attempt: dict, flow: Flow, details: dict[str, str], now: datetime) -> CallResult | None:
        call = outbound._request("GET", f"/call/{attempt['call_id']}", self.api_key, None, self._opener)
        if call.get("status") != "ended":
            return None
        ended = call.get("endedAt")
        analysed = bool((call.get("analysis") or {}).get("structuredData"))
        spoke = any(t["role"] in ("user", "customer") for t in outbound.read_transcript(call))
        if spoke and not analysed and ended:
            # The write-up arrives a little after the call ends.
            if now - datetime.fromisoformat(ended.replace("Z", "+00:00")) < self.ANALYSIS_WAIT:
                return None
        return read_vapi_call(call)


def vapi_problems() -> list[str]:
    """What still has to be set up before real calls can be made. Empty means ready."""
    problems = []
    if os.getenv("ALLOW_REAL_CALLS", "").strip().lower() != "yes":
        problems.append("ALLOW_REAL_CALLS is not set to yes in .env")
    for name in ("VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID", "ELEVENLABS_VOICE_ID"):
        if not os.getenv(name, "").strip():
            problems.append(f"{name} is not set in .env")
    from engine.config import Settings
    try:
        Settings.from_env()
    except ValueError as e:
        problems.append(str(e))
    return problems


def open_line(kind: str) -> Line:
    if kind == "practice":
        return PracticeLine()
    if problems := vapi_problems():
        raise ValueError(". ".join(problems))
    return VapiLine(os.environ["VAPI_API_KEY"].strip(), os.environ["VAPI_PHONE_NUMBER_ID"].strip())
