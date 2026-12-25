"""Call records: who we called, what was said, how it ended.

Every call the engine places is saved as one JSON file in calls/ (ignored by
git, because it holds phone numbers and transcripts). The outcome labels match
a simple CRM Outcome column, so they can be synced to a CRM later.
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

CALLS_DIR = Path(__file__).resolve().parent.parent / "calls"
UK = ZoneInfo("Europe/London")

# Outcome labels, also used as the CRM Outcome options.
OUTCOMES = (
    "Not called",
    "No answer",
    "Voicemail",
    "Not interested",
    "Call back",
    "Appointment booked",
)

# Good practice for UK calls: not before 8am or after 9pm, UK time.
CALLING_HOURS = (time(8, 0), time(21, 0))


def normalise_uk_number(raw: str) -> str:
    """Turn 07700 900123, 447700900123 or +44 (0)7700 900123 into +447700900123."""
    digits = re.sub(r"[^\d+]", "", raw.replace("(0)", ""))
    if digits.startswith("+44"):
        national = digits[3:]
    elif digits.startswith("0044"):
        national = digits[4:]
    elif digits.startswith("44") and len(digits) in (12, 13):
        national = digits[2:]
    elif digits.startswith("0"):
        national = digits[1:]
    else:
        raise ValueError(f"{raw!r} is not a UK number")
    if not national.isdigit() or len(national) not in (9, 10) or national[0] == "0":
        raise ValueError(f"{raw!r} is not a valid UK number")
    return "+44" + national


def mask(number: str) -> str:
    """Show only the last three digits, for anything printed or shared."""
    return number[:3] + "*" * (len(number) - 6) + number[-3:]


def within_calling_hours(now: datetime | None = None) -> bool:
    local = (now or datetime.now(UK)).astimezone(UK).time()
    return CALLING_HOURS[0] <= local < CALLING_HOURS[1]


# Ways people ask not to be called again. This errs on the side of believing them:
# a wrong match costs one lead, a missed one means calling someone who said no.
_CONTACT = r"(?:call|calling|ring|ringing|phone|phoning|contact|contacting)"
_OPT_OUT = re.compile(
    rf"\b(?:don'?t|do not|stop|quit)\s+(?:\w+\s+){{0,3}}?{_CONTACT}\b"
    rf"|\bnever\s+(?:ever\s+)?{_CONTACT}\b"
    r"|\b(?:remove|delete)\s+(?:me|my (?:phone )?(?:number|details|name)|this number)\b"
    r"|\blose my number\b|\btake (?:me|my (?:phone )?(?:number|details|name)|this number) off\b"
    r"|\boff (?:your|the|this) (?:list|database|system)\b"
    r"|\bopt(?:ing|ed)?[\s-]?(?:me\s)?out\b|\bunsubscribe\b|\bdo not call list\b",
    re.IGNORECASE,
)


def is_opt_out(transcript: list[dict]) -> bool:
    """True when the person called (not the AI) asked not to be called again."""
    return any(
        _OPT_OUT.search(turn["text"].replace("\u2019", "'"))
        for turn in transcript
        if turn.get("role") in ("user", "customer")
    )


# Phrases checked in order, strongest first. Only what the other person said counts.
_OUTCOME_PHRASES = (
    ("Appointment booked", ("see you then", "that works", "book it", "sounds good, put me down", "pencil me in", "yes, book")),
    ("Call back", ("call me back", "call back", "ring me back", "try me later", "another time", "next week")),
    ("Not interested", ("not interested", "no thanks", "no thank you", "we're fine", "we're all set")),
)
_NO_ANSWER_REASONS = ("customer-did-not-answer", "customer-busy", "no-answer", "busy")
_VOICEMAIL_REASONS = ("voicemail",)


def classify_outcome(transcript: list[dict], ended_reason: str | None = None) -> str:
    """Best guess at the CRM outcome from the transcript and how the call ended.

    This is a first pass to save typing. Read the transcript and correct
    the label by hand while testing.
    """
    reason = (ended_reason or "").lower()
    if any(r in reason for r in _VOICEMAIL_REASONS):
        return "Voicemail"
    if any(r in reason for r in _NO_ANSWER_REASONS):
        return "No answer"
    said = " ".join(t["text"].lower() for t in transcript if t.get("role") in ("user", "customer"))
    if not said.strip():
        return "No answer"
    if is_opt_out(transcript):
        return "Not interested"
    for outcome, phrases in _OUTCOME_PHRASES:
        if any(p in said for p in phrases):
            return outcome
    return "Call back"


@dataclass
class CallRecord:
    call_id: str
    stack: str
    script: str
    to: str
    started_at: str
    ended_at: str | None = None
    status: str = "queued"
    ended_reason: str | None = None
    transcript: list[dict] = field(default_factory=list)
    recording_url: str | None = None
    cost_usd: float | None = None
    outcome: str = "Not called"

    def __post_init__(self) -> None:
        if self.outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}, got {self.outcome!r}")

    @property
    def path_name(self) -> str:
        day = self.started_at[:10]
        return f"{day}-{self.stack}-{self.call_id}.json"

    def save(self, folder: Path = CALLS_DIR) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / self.path_name
        path.write_text(json.dumps(asdict(self), indent=2))
        return path

    @classmethod
    def load(cls, path: Path) -> "CallRecord":
        return cls(**json.loads(Path(path).read_text()))

    def transcript_text(self) -> str:
        names = {"assistant": "AI", "bot": "AI", "user": "Them", "customer": "Them"}
        return "\n".join(f"{names.get(t['role'], t['role'])}: {t['text']}" for t in self.transcript)
