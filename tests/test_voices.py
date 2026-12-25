import pytest

from engine.voices import (
    DEFAULT_PAIRING,
    STT_OPTIONS,
    TTS_OPTIONS,
    cheapest,
    speech_cost_per_minute,
)


def test_default_pairing_exists():
    assert DEFAULT_PAIRING["tts"] in TTS_OPTIONS
    assert DEFAULT_PAIRING["stt"] in STT_OPTIONS


def test_stt_is_british_english():
    assert all(o.language == "en-GB" for o in STT_OPTIONS.values())


def test_cost_per_minute_maths():
    # 900 chars a minute * 0.5 talk share = 450 chars at $0.04 per 1k = $0.018, plus $0.0048 STT
    assert speech_cost_per_minute("elevenlabs_flash", "deepgram_nova3") == pytest.approx(0.0228)


def test_more_talking_costs_more():
    low = speech_cost_per_minute("elevenlabs_flash", "deepgram_nova3", talk_share=0.3)
    high = speech_cost_per_minute("elevenlabs_flash", "deepgram_nova3", talk_share=0.7)
    assert high > low


def test_unknown_option_raises():
    with pytest.raises(KeyError):
        speech_cost_per_minute("nope", "deepgram_nova3")


def test_cheapest_is_sorted():
    result = cheapest(3)
    assert len(result) == 3
    assert [c for _, c in result] == sorted(c for _, c in result)
    assert result[0][0] == "google_neural2"
