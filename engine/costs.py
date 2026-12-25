"""Full cost per call minute for each stack (issue #5).

Adds up the four parts of a call: platform or hosting fee, phone line,
speech (STT plus TTS, from engine/voices.py) and the LLM. List prices in US
dollars, checked 22 Dec 2026. See research/costs.md for sources.

Usage: python -m engine.costs [--to mobile|landline] [--minutes-per-call 2] [--calls 200]
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

from engine.voices import DEFAULT_PAIRING, speech_cost_per_minute

# --- Phone line (outbound to UK numbers) ------------------------------------


@dataclass(frozen=True)
class TelephonyRate:
    key: str
    provider: str
    usd_per_min_landline: float
    usd_per_min_mobile: float
    usd_per_number_month: float
    notes: str = ""

    def per_minute(self, to: str) -> float:
        if to not in ("landline", "mobile"):
            raise ValueError(f"to must be 'landline' or 'mobile', got {to!r}")
        return self.usd_per_min_mobile if to == "mobile" else self.usd_per_min_landline


TELEPHONY: dict[str, TelephonyRate] = {
    t.key: t
    for t in (
        TelephonyRate("twilio_voice", "Twilio Programmable Voice", 0.0158, 0.0305, 2.50,
                      "Used by Pipecat (media streams) and Vapi (bring your own Twilio)."),
        TelephonyRate("twilio_sip", "Twilio Elastic SIP Trunking", 0.0118, 0.0265, 2.50,
                      "SIP trunk into LiveKit SIP or Pipecat SIP. Mobile number price shown."),
    )
}

# --- LLM ----------------------------------------------------------------------


@dataclass(frozen=True)
class LLMPrice:
    key: str
    model: str
    usd_per_m_input: float
    usd_per_m_output: float
    notes: str = ""


LLM_PRICES: dict[str, LLMPrice] = {
    p.key: p
    for p in (
        LLMPrice("claude_haiku_4_5", "claude-haiku-4-5", 1.00, 5.00, "Current test default."),
        LLMPrice("claude_haiku_5_5", "claude-haiku-5-5", 0.10, 0.50,
                 "As listed on anthropic.com for prompts up to 100K tokens. Not yet in Vapi's SDK."),
        LLMPrice("gemini_3_flash", "gemini-3-flash", 0.50, 3.00, "Rate as listed by LiveKit Inference."),
        LLMPrice("gpt_4_1_nano", "gpt-4.1-nano", 0.10, 0.40, "Cheapest LLM LiveKit lists."),
    )
}

# A voice agent re-sends the system prompt and the conversation so far on every
# turn. Rough figures for a short cold call: about 4 AI turns a minute, about
# 2,500 input tokens per turn on average (prompt plus history) and 60 output
# tokens per reply. Change these once we have real call logs.
TURNS_PER_MINUTE = 4
INPUT_TOKENS_PER_TURN = 2500
OUTPUT_TOKENS_PER_TURN = 60


def llm_cost_per_minute(llm_key: str,
                        turns_per_minute: float = TURNS_PER_MINUTE,
                        input_tokens: int = INPUT_TOKENS_PER_TURN,
                        output_tokens: int = OUTPUT_TOKENS_PER_TURN) -> float:
    if llm_key not in LLM_PRICES:
        raise KeyError(f"Unknown LLM {llm_key!r}, pick from {sorted(LLM_PRICES)}")
    p = LLM_PRICES[llm_key]
    per_turn = (input_tokens * p.usd_per_m_input + output_tokens * p.usd_per_m_output) / 1_000_000
    return round(per_turn * turns_per_minute, 4)


# --- Stacks -------------------------------------------------------------------


@dataclass(frozen=True)
class StackOption:
    key: str
    stack: str
    hosting: str
    usd_platform_per_min: float
    telephony: str
    free_minutes_a_month: int = 0
    notes: str = ""


STACK_OPTIONS: dict[str, StackOption] = {
    s.key: s
    for s in (
        StackOption("vapi", "Vapi", "Vapi hosted", 0.05, "twilio_voice", 0,
                    "Flat 5c a minute on top of providers at cost. $10 free credit on sign-up."),
        StackOption("pipecat_self", "Pipecat", "Self-hosted", 0.0, "twilio_voice", 0,
                    "Hosting on your own cloud account, not counted per minute."),
        StackOption("pipecat_cloud", "Pipecat", "Pipecat Cloud (agent-1x)", 0.01, "twilio_voice", 0,
                    "Twilio dial-out billed by Twilio. Krisp noise filter free for 10k min a month."),
        StackOption("livekit_self", "LiveKit Agents", "Self-hosted", 0.0, "twilio_sip", 0,
                    "Run livekit-server and livekit-sip ourselves. More setup."),
        StackOption("livekit_cloud", "LiveKit Agents", "LiveKit Cloud (Ship)", 0.014, "twilio_sip", 1000,
                    "$0.01 agent minute + $0.004 third-party SIP minute after the included minutes. "
                    "Build plan is free with 1,000 agent and SIP minutes a month."),
    )
}


def cost_breakdown(stack_key: str, to: str = "mobile", llm_key: str = "claude_haiku_4_5",
                   tts_key: str = DEFAULT_PAIRING["tts"], stt_key: str = DEFAULT_PAIRING["stt"]) -> dict:
    """Cost of one call minute, split into its parts, in US dollars."""
    if stack_key not in STACK_OPTIONS:
        raise KeyError(f"Unknown stack {stack_key!r}, pick from {sorted(STACK_OPTIONS)}")
    s = STACK_OPTIONS[stack_key]
    parts = {
        "platform": s.usd_platform_per_min,
        "phone": TELEPHONY[s.telephony].per_minute(to),
        "speech": speech_cost_per_minute(tts_key, stt_key),
        "llm": llm_cost_per_minute(llm_key),
    }
    parts["total"] = round(sum(parts.values()), 4)
    return {"stack": s.stack, "hosting": s.hosting, **parts}


def campaign_cost(stack_key: str, calls: int, minutes_per_call: float, **kwargs) -> float:
    """Rough cost of a batch of calls, ignoring free minutes and number rental."""
    if calls < 0 or minutes_per_call < 0:
        raise ValueError("calls and minutes_per_call must not be negative")
    return round(cost_breakdown(stack_key, **kwargs)["total"] * calls * minutes_per_call, 2)


def compare(to: str = "mobile", llm_key: str = "claude_haiku_4_5") -> list[dict]:
    """Every stack option, cheapest first."""
    rows = [{"key": k, **cost_breakdown(k, to=to, llm_key=llm_key)} for k in STACK_OPTIONS]
    return sorted(rows, key=lambda r: r["total"])


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--to", choices=("mobile", "landline"), default="mobile")
    ap.add_argument("--llm", choices=sorted(LLM_PRICES), default="claude_haiku_4_5")
    ap.add_argument("--minutes-per-call", type=float, default=2.0)
    ap.add_argument("--calls", type=int, default=200)
    args = ap.parse_args(argv)
    cols = ["key", "platform", "phone", "speech", "llm", "total"]
    print(" | ".join(cols) + f" | {args.calls} calls x {args.minutes_per_call} min")
    for r in compare(args.to, args.llm):
        batch = campaign_cost(r["key"], args.calls, args.minutes_per_call, to=args.to, llm_key=args.llm)
        print(" | ".join(str(r[c]) for c in cols) + f" | ${batch}")


if __name__ == "__main__":
    main()
