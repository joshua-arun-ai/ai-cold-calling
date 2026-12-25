"""Show your own mobile number on calls made through Vapi, without moving it off its network.

Usage:
  python -m engine.own_number            dry run: checks the settings and prints what would be sent
  python -m engine.own_number --connect  adds the number to your Vapi account. Calls nobody

The calls travel over a Twilio SIP trunk, and Twilio only lets you show a number you have
proved is yours. So first, in Twilio: verify the number as a caller ID and make the trunk.
Steps: docs/OWN_NUMBER.md

Settings in .env: CALLER_ID (your number), TWILIO_TRUNK_HOST and VAPI_API_KEY.
"""
from __future__ import annotations

import argparse
import json
import re
import urllib.error
import urllib.request

from dotenv import load_dotenv

from engine import outbound
from engine.calls import mask, normalise_uk_number
from engine.stacks.common import require_env

# Such as my-trunk.pstn.twilio.com or my-trunk.pstn.dublin.twilio.com
_TRUNK_HOST = re.compile(r"[a-z0-9][a-z0-9.-]*\.pstn(\.[a-z0-9-]+)?\.twilio\.com")


def trunk_payload(host: str) -> dict:
    host = host.strip().lower().removeprefix("sip:")
    if not _TRUNK_HOST.fullmatch(host):
        raise ValueError("TWILIO_TRUNK_HOST should look like my-trunk.pstn.dublin.twilio.com")
    return {
        "provider": "byo-sip-trunk",
        "name": "Own number trunk",
        # Calls out only. People who ring back reach the mobile itself, not Vapi.
        "gateways": [{"ip": host, "port": 5060, "inboundEnabled": False, "outboundEnabled": True}],
        "outboundLeadingPlusEnabled": True,
    }


def number_payload(number: str, credential_id: str) -> dict:
    return {"provider": "byo-phone-number", "name": "Own number", "number": number, "credentialId": credential_id}


def connect(number: str, trunk: dict, api_key: str, credential_id: str | None = None,
            opener=urllib.request.urlopen) -> str:
    """Add the number to Vapi and return its phone number id. Safe to run twice."""
    for known in outbound._request("GET", "/phone-number", api_key, None, opener):
        if known.get("number") == number and known.get("provider") == "byo-phone-number":
            return known["id"]
    if not credential_id:
        credential_id = outbound._request("POST", "/credential", api_key, trunk, opener)["id"]
        print(f"Trunk added to Vapi. If the next step fails, try again with --credential {credential_id}")
    return outbound._request("POST", "/phone-number", api_key, number_payload(number, credential_id), opener)["id"]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--connect", action="store_true", help="really add the number to Vapi")
    parser.add_argument("--credential", help="reuse a trunk already added to Vapi")
    args = parser.parse_args(argv)
    load_dotenv()

    number = normalise_uk_number(require_env("CALLER_ID"))
    trunk = trunk_payload(require_env("TWILIO_TRUNK_HOST"))
    if not args.connect:
        print(json.dumps([trunk, number_payload(mask(number), args.credential or "<from the first step>")], indent=2))
        print(f"\nDry run. Add --connect to add {mask(number)} to Vapi.")
        return
    try:
        phone_number_id = connect(number, trunk, require_env("VAPI_API_KEY"), args.credential)
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Vapi refused ({e.code}): {e.read(500).decode(errors='replace')}") from None
    print(f"{mask(number)} is in Vapi. Put this line in .env:\nVAPI_PHONE_NUMBER_ID={phone_number_id}")


if __name__ == "__main__":
    main()
