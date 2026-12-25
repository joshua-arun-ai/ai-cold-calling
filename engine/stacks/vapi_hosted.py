"""Vapi (hosted platform) test assistant.

Usage:
  python -m engine.stacks.vapi_hosted            print the assistant settings
  python -m engine.stacks.vapi_hosted --create   save it to your Vapi account

This only creates an assistant to talk to in the Vapi dashboard. It never
places a phone call. Talking to it uses your Vapi credit.
"""
from __future__ import annotations

import argparse
import json
import urllib.request

from dotenv import load_dotenv

from engine.stacks.common import TestSetup, load_setup, require_env

API_URL = "https://api.vapi.ai/assistant"
PROVIDERS = {"claude": "anthropic", "gemini": "google", "open_weight": "custom-llm"}
MAX_CALL_SECONDS = 300

HANG_UP = (
    "When the conversation is finished, or they ask to stop, or they say goodbye, use the endCall tool "
    "straight away. It says goodbye for you, so do not say goodbye yourself."
)

# What Vapi reads out of the transcript after each call. It lands in call.analysis.structuredData.
CALL_RESULT_SCHEMA = {
    "type": "object",
    "properties": {
        "result": {
            "type": "string",
            "enum": ["booked", "callback", "not_interested", "opted_out", "wrong_person", "unclear"],
            "description": "How the conversation ended. booked only if they agreed a time. "
                           "opted_out if they asked not to be called again in any words.",
        },
        "opted_out": {"type": "boolean", "description": "They asked not to be called or contacted again."},
        "machine": {"type": "boolean", "description": "A voicemail, recorded message or phone menu answered, not a person."},
        "interest": {"type": "string", "enum": ["high", "medium", "low", "none"]},
        "when": {"type": "string", "description": "The time they gave for the appointment or call back, in their words."},
        "summary": {"type": "string", "description": "One or two plain sentences on what they said."},
    },
    "required": ["result", "opted_out", "machine", "interest", "summary"],
}


def assistant_payload(setup: TestSetup) -> dict:
    model = {
        "provider": PROVIDERS[setup.llm_provider],
        "model": setup.llm_model,
        "messages": [{"role": "system", "content": f"{setup.system_prompt}\n{HANG_UP}"}],
        "tools": [{
            "type": "endCall",
            "messages": [{"type": "request-start", "content": setup.script.goodbye()}],
        }],
    }
    if setup.llm_base_url:
        model["url"] = setup.llm_base_url
    return {
        "name": f"acc-test-{setup.script.name}"[:40],
        "firstMessage": setup.script.opening,
        "model": model,
        "transcriber": {
            "provider": "deepgram",
            "model": setup.stt_model,
            "language": setup.stt_language,
        },
        "voice": {"provider": "11labs", "voiceId": setup.voice_id, "model": setup.tts_model},
        "maxDurationSeconds": MAX_CALL_SECONDS,
        # With no voicemailMessage set, Vapi hangs up when it hears a voicemail.
        "voicemailDetection": {
            "provider": "vapi",
            "backoffPlan": {"startAtSeconds": 2, "frequencySeconds": 2.5, "maxRetries": 5},
        },
        "analysisPlan": {
            "structuredDataPlan": {"enabled": True, "schema": CALL_RESULT_SCHEMA, "timeoutSeconds": 20},
        },
    }


def create_assistant(payload: dict, api_key: str, opener=urllib.request.urlopen) -> str:
    """Create the assistant and return its id."""
    request = urllib.request.Request(
        API_URL,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "User-Agent": "ai-cold-calling",
        },
        method="POST",
    )
    with opener(request, timeout=30) as response:
        return json.load(response)["id"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--script", help="script name in engine/scripts/")
    parser.add_argument("--create", action="store_true", help="save the assistant to Vapi")
    args = parser.parse_args(argv)
    load_dotenv()
    payload = assistant_payload(load_setup(args.script))
    if args.create:
        print("Created assistant", create_assistant(payload, require_env("VAPI_API_KEY")))
    else:
        print(json.dumps(payload, indent=2))


if __name__ == "__main__":
    main()
