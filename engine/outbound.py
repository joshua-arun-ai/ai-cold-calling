"""Place one outbound test call and save the transcript and outcome (issue #8).

Usage:
  python -m engine.outbound --to 07700900123              dry run: checks and prints the request
  python -m engine.outbound --to 07700900123 --dial       really dials, uses Vapi credit

Vapi is used first because it can dial without hosting anything yourself. It needs a
phone number imported into Vapi (free Vapi numbers cannot call out).

Safety checks, all before anything is sent:
- the number must be a UK number
- it must be on CONSENTED_NUMBERS in .env (comma separated), so only people
  who have agreed are ever called
- it must not be on the do-not-call list shared with the call centre app
- UK time must be between 8am and 9pm
- --dial must be given, otherwise nothing leaves this machine

Anyone who asks not to be called again goes on that list when the call ends.

Settings in .env: VAPI_API_KEY, VAPI_PHONE_NUMBER_ID, CONSENTED_NUMBERS, plus
the usual model and voice keys from .env.example.
"""
from __future__ import annotations

import argparse
import json
import os
import time
import urllib.request
from datetime import datetime, timezone
from typing import Callable

from dotenv import load_dotenv

from callcentre.store import Store
from engine.calls import (
    CallRecord,
    classify_outcome,
    is_opt_out,
    mask,
    normalise_uk_number,
    within_calling_hours,
)
from engine.stacks.common import load_setup, require_env
from engine.stacks.vapi_hosted import assistant_payload

VAPI_URL = "https://api.vapi.ai"
POLL_SECONDS = 5
MAX_WAIT_SECONDS = 600


def consented_numbers(raw: str | None = None) -> set[str]:
    raw = os.getenv("CONSENTED_NUMBERS", "") if raw is None else raw
    numbers = set()
    for part in raw.split(","):
        if part.strip():
            numbers.add(normalise_uk_number(part))
    return numbers


def check_call_allowed(to: str, allowed: set[str], now: datetime | None = None) -> str:
    """Return the cleaned number, or raise with the reason the call is blocked."""
    number = normalise_uk_number(to)
    if number not in allowed:
        raise PermissionError(
            f"{mask(number)} is not on CONSENTED_NUMBERS. Only call people who have said yes."
        )
    if not within_calling_hours(now):
        raise PermissionError("Outside 8am to 9pm UK time, try again later.")
    return number


def call_payload(assistant: dict, phone_number_id: str, to: str) -> dict:
    return {"assistant": assistant, "phoneNumberId": phone_number_id, "customer": {"number": to}}


def _request(method: str, path: str, api_key: str, body: dict | None, opener) -> dict:
    request = urllib.request.Request(
        VAPI_URL + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ai-cold-calling",
        },
        method=method,
    )
    with opener(request, timeout=30) as response:
        return json.load(response)


def read_transcript(call: dict) -> list[dict]:
    """Pull the turns out of a Vapi call object, skipping the system prompt."""
    artifact = call.get("artifact") or {}
    messages = artifact.get("messages") or call.get("messages") or []
    turns = []
    for m in messages:
        role = m.get("role")
        text = m.get("message") or m.get("content") or ""
        if role in ("assistant", "bot", "user", "customer") and text.strip():
            turns.append({"role": "assistant" if role == "bot" else role, "text": text.strip()})
    if not turns and (artifact.get("transcript") or call.get("transcript")):
        for line in (artifact.get("transcript") or call["transcript"]).splitlines():
            speaker, _, text = line.partition(":")
            if text.strip():
                role = "assistant" if speaker.strip().lower() in ("ai", "assistant", "bot") else "user"
                turns.append({"role": role, "text": text.strip()})
    return turns


def record_from_vapi(call: dict, script: str, to: str) -> CallRecord:
    transcript = read_transcript(call)
    artifact = call.get("artifact") or {}
    record = CallRecord(
        call_id=call["id"],
        stack="vapi",
        script=script,
        to=to,
        started_at=call.get("startedAt") or call.get("createdAt") or datetime.now(timezone.utc).isoformat(),
        ended_at=call.get("endedAt"),
        status=call.get("status", "unknown"),
        ended_reason=call.get("endedReason"),
        transcript=transcript,
        recording_url=artifact.get("recordingUrl") or call.get("recordingUrl"),
        cost_usd=call.get("cost"),
    )
    if record.status == "ended":
        record.outcome = classify_outcome(transcript, record.ended_reason)
    return record


def place_call(
    payload: dict,
    api_key: str,
    opener=urllib.request.urlopen,
    sleep: Callable[[float], None] = time.sleep,
    max_wait: int = MAX_WAIT_SECONDS,
) -> dict:
    """Start the call, then wait until Vapi says it has ended. Returns the final call object."""
    call = _request("POST", "/call", api_key, payload, opener)
    waited = 0
    while call.get("status") != "ended" and waited < max_wait:
        sleep(POLL_SECONDS)
        waited += POLL_SECONDS
        call = _request("GET", f"/call/{call['id']}", api_key, None, opener)
    return call


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--to", required=True, help="UK number to call, must be on CONSENTED_NUMBERS")
    parser.add_argument("--script", help="script name in engine/scripts/")
    parser.add_argument("--dial", action="store_true", help="really place the call")
    args = parser.parse_args(argv)
    load_dotenv()

    to = check_call_allowed(args.to, consented_numbers())
    store = Store.open()
    if store.do_not_call(to):
        raise PermissionError(f"{mask(to)} is on the do-not-call list.")
    setup = load_setup(args.script)
    phone_number_id = os.getenv("VAPI_PHONE_NUMBER_ID", "<VAPI_PHONE_NUMBER_ID>")
    payload = call_payload(assistant_payload(setup), phone_number_id, to)

    if not args.dial:
        shown = dict(payload, customer={"number": mask(to)})
        print(json.dumps(shown, indent=2))
        print(f"\nDry run. Add --dial to call {mask(to)} with the {setup.script.name} script.")
        return

    require_env("VAPI_PHONE_NUMBER_ID")
    print(f"Calling {mask(to)} with the {setup.script.name} script...")
    call = place_call(payload, require_env("VAPI_API_KEY"))
    record = record_from_vapi(call, setup.script.name, to)
    path = record.save()
    if is_opt_out(record.transcript):
        store.add_do_not_call([to], source="asked on a call", note=f"engine.outbound call {record.call_id}")
        print("They asked not to be called again, so the number is now on the do-not-call list.")
    print(f"Status: {record.status} ({record.ended_reason or 'no reason given'})")
    print(f"Outcome guess: {record.outcome}. Check it against the transcript.")
    print(f"Saved to {path}")


if __name__ == "__main__":
    main()
