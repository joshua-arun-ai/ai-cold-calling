"""British voice and speech-to-text options for the test calls (issue #2).

Prices are list prices in US dollars, checked 20 Dec 2026. See research/voices.md
for sources. Voice IDs are left to the person running the test, because each
provider's voice library changes often: pick by ear from the shortlisted names.
"""
from __future__ import annotations

from dataclasses import dataclass

# Rough speaking rate: about 150 words a minute, about 6 characters a word.
CHARS_PER_SPOKEN_MINUTE = 900
# On a cold call the AI talks for roughly half of the call.
AI_TALK_SHARE = 0.5


@dataclass(frozen=True)
class TTSOption:
    key: str
    provider: str
    model: str
    usd_per_1k_chars: float
    british_voices: tuple[str, ...]
    notes: str = ""

    def cost_per_call_minute(self, talk_share: float = AI_TALK_SHARE) -> float:
        chars = CHARS_PER_SPOKEN_MINUTE * talk_share
        return round(chars / 1000 * self.usd_per_1k_chars, 4)


@dataclass(frozen=True)
class STTOption:
    key: str
    provider: str
    model: str
    usd_per_minute: float
    language: str = "en-GB"
    notes: str = ""


TTS_OPTIONS: dict[str, TTSOption] = {
    o.key: o
    for o in (
        TTSOption("elevenlabs_flash", "ElevenLabs", "eleven_flash_v2_5", 0.04,
                  ("British male and female voices from the voice library, filter by accent: British",),
                  "Lowest-latency ElevenLabs model, made for agents."),
        TTSOption("cartesia_sonic", "Cartesia", "sonic", 0.03,
                  ("British voices in the Cartesia library, filter by accent",),
                  "About 1 credit per character. Dollar price depends on plan; 0.03 is an estimate to confirm."),
        TTSOption("deepgram_aura2", "Deepgram", "aura-2", 0.03,
                  ("Aura-2 English voices with a British accent, check by ear",),
                  "Same vendor as the STT, so one key and one bill."),
        TTSOption("google_chirp3_hd", "Google Cloud", "Chirp 3: HD (en-GB)", 0.03,
                  ("en-GB Chirp 3 HD voices",),
                  "First 1M characters a month free. Good fit on Google Cloud."),
        TTSOption("google_neural2", "Google Cloud", "Neural2 (en-GB)", 0.016,
                  ("en-GB-Neural2 voices",),
                  "Cheaper fallback, less natural. First 1M characters a month free."),
    )
}

STT_OPTIONS: dict[str, STTOption] = {
    o.key: o
    for o in (
        STTOption("deepgram_nova3", "Deepgram", "nova-3", 0.0048,
                  notes="Streaming, set language=en-GB. $200 free credit to start."),
        STTOption("elevenlabs_scribe_rt", "ElevenLabs", "scribe realtime", round(0.22 / 60, 4),
                  notes="$0.22 an hour."),
    )
}

# What each stack is set up with for the first round of tests, so the
# comparison is about the stack and not the voice.
DEFAULT_PAIRING = {"tts": "elevenlabs_flash", "stt": "deepgram_nova3"}


def speech_cost_per_minute(tts_key: str, stt_key: str, talk_share: float = AI_TALK_SHARE) -> float:
    """Speech cost (TTS plus STT) for one minute of call, in US dollars."""
    if tts_key not in TTS_OPTIONS:
        raise KeyError(f"Unknown TTS option {tts_key!r}, pick from {sorted(TTS_OPTIONS)}")
    if stt_key not in STT_OPTIONS:
        raise KeyError(f"Unknown STT option {stt_key!r}, pick from {sorted(STT_OPTIONS)}")
    tts = TTS_OPTIONS[tts_key].cost_per_call_minute(talk_share)
    return round(tts + STT_OPTIONS[stt_key].usd_per_minute, 4)


def cheapest(n: int = 3, stt_key: str = DEFAULT_PAIRING["stt"]) -> list[tuple[str, float]]:
    """The n cheapest TTS options paired with the given STT, cheapest first."""
    costs = [(k, speech_cost_per_minute(k, stt_key)) for k in TTS_OPTIONS]
    return sorted(costs, key=lambda c: c[1])[:n]


def main() -> None:
    print("tts | stt | usd per call minute")
    for tts in TTS_OPTIONS:
        for stt in STT_OPTIONS:
            print(f"{tts} | {stt} | {speech_cost_per_minute(tts, stt)}")


if __name__ == "__main__":
    main()
