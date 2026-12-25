"""Start the call centre: python -m callcentre"""
from __future__ import annotations

import argparse
import os
import sys

from dotenv import load_dotenv


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="AI call centre: flows, campaigns, follow-ups")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: this computer only)")
    parser.add_argument("--port", type=int, default=8400)
    args = parser.parse_args(argv)
    load_dotenv()

    if args.host not in ("127.0.0.1", "localhost", "::1") and not os.getenv("CALLCENTRE_PASSWORD"):
        sys.exit("Set CALLCENTRE_PASSWORD in .env before letting other computers connect. The app holds phone numbers.")
    try:
        import uvicorn

        from callcentre.app import create_app
    except ImportError:
        sys.exit('The app needs a few more packages: pip install -e ".[app]"')
    print(f"Call centre running at http://{'localhost' if args.host == '127.0.0.1' else args.host}:{args.port}")
    uvicorn.run(create_app(), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
