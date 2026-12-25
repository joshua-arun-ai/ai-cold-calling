"""When to call, when to call again, and when to stop.

The split between "we reached the phone" and "the line let us down", each with
its own number of tries, the order the endings are checked in, and the circuit
breakers are ported from AI Native Call Center (Apache-2.0). The A/B split is
ported from Dograh (BSD 2-Clause). Both were rewritten in Python and changed.
See THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

from engine.calls import CALLING_HOURS, UK

MINUTE, HOUR = 60, 3600

# What happened to one attempt.
OUTCOMES = {
    "answered": "Answered",
    "voicemail": "Voicemail",
    "no_answer": "No answer",
    "busy": "Busy",
    "rejected": "Declined",
    "unclear": "Unclear",
    "bad_number": "Number not in use",
    "line_problem": "Line problem",
}

# Outcomes that mean the phone was tried, and how long to wait before trying again.
RETRY_AFTER = {
    "no_answer": 2 * HOUR,
    "busy": 30 * MINUTE,
    "rejected": 24 * HOUR,
    "voicemail": 24 * HOUR,
    "unclear": 24 * HOUR,
}


@dataclass(frozen=True)
class Policy:
    max_attempts: int = 3
    # Tries lost to the phone line are counted apart, so a bad line does not use up a lead.
    max_line_retries: int = 5
    retry_after: dict[str, int] = field(default_factory=lambda: dict(RETRY_AFTER))
    line_backoff: tuple[int, int, int] = (5 * MINUTE, 3, 4 * HOUR)  # first wait, multiplier, longest wait


@dataclass(frozen=True)
class Settled:
    state: str  # waiting, done, exhausted or do_not_call
    wait: float | None = None  # seconds until the next try, when state is waiting


def settle(outcome: str, opted_out: bool, attempts: int, line_retries: int, policy: Policy = Policy()) -> Settled:
    """Decide what happens to a lead after an attempt. The counts include that attempt."""
    if opted_out:
        return Settled("do_not_call")
    if outcome == "answered":
        return Settled("done")  # someone picked up, so this campaign never calls them again
    if outcome == "bad_number":
        return Settled("exhausted")
    if outcome == "line_problem":
        if line_retries > policy.max_line_retries:
            return Settled("exhausted")
        first, factor, longest = policy.line_backoff
        return Settled("waiting", min(first * factor ** (line_retries - 1), longest))
    if attempts >= policy.max_attempts:
        return Settled("exhausted")
    return Settled("waiting", policy.retry_after[outcome])


@dataclass(frozen=True)
class Window:
    """Days (Monday is 0) and UK times a campaign may call. Never outside 8am to 9pm."""
    days: tuple[int, ...] = (0, 1, 2, 3, 4)
    start: time = time(9, 0)
    end: time = time(18, 0)

    def __post_init__(self) -> None:
        if not self.days or not set(self.days) <= set(range(7)):
            raise ValueError("Pick at least one day to call on")
        if not self.start < self.end:
            raise ValueError("Calling must stop later than it starts")
        if self.start < CALLING_HOURS[0] or self.end > CALLING_HOURS[1]:
            raise ValueError("Calling hours must sit between 8am and 9pm UK time")

    def is_open(self, now: datetime) -> bool:
        local = now.astimezone(UK)
        return local.weekday() in self.days and self.start <= local.time() < self.end

    def next_open(self, moment: datetime) -> datetime:
        if self.is_open(moment):
            return moment
        local = moment.astimezone(UK)
        for ahead in range(8):
            opens = datetime.combine(local.date() + timedelta(days=ahead), self.start, tzinfo=UK)
            if opens.weekday() in self.days and opens > local:
                return opens.astimezone(moment.tzinfo)
        raise AssertionError("a window with a day in it always opens within a week")


# Pause a campaign when this many finished attempts in a row went the same bad way.
BREAKERS = {
    "line_problem": (5, "The phone line failed 5 times in a row"),
    "bad_number": (5, "5 numbers in a row were not in use. Check the lead list"),
    "ai_failed": (3, "The AI broke down on 3 answered calls in a row"),
}


def tripped(recent: list[str]) -> str | None:
    """recent holds the latest signals, newest first. Returns why to pause, or None."""
    for signal, (limit, reason) in BREAKERS.items():
        if len(recent) >= limit and all(r == signal for r in recent[:limit]):
            return reason
    return None


def pick_variant(seed: str, number: str, weights: list[float]) -> int:
    """Choose an A/B version. The same number always gets the same one."""
    if len(weights) < 2:
        return 0
    bucket = int.from_bytes(hashlib.sha256(f"{seed}:{number}".encode()).digest()[:8], "big") % 10_000
    total, edge = sum(weights), 0.0
    for i, weight in enumerate(weights):
        edge += weight / total * 10_000
        if bucket < edge:
            return i
    return len(weights) - 1
