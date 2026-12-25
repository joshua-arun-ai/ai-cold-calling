import io
import json
from datetime import datetime

import pytest

from callcentre.store import Store
from engine.calls import UK, CallRecord, classify_outcome, mask, normalise_uk_number, within_calling_hours
from engine.outbound import (
    call_payload,
    check_call_allowed,
    consented_numbers,
    main,
    place_call,
    read_transcript,
    record_from_vapi,
)

DAYTIME = datetime(2026, 12, 24, 14, 0, tzinfo=UK)
LATE = datetime(2026, 12, 24, 21, 30, tzinfo=UK)


@pytest.mark.parametrize(
    "raw",
    ["07700 900123", "+44 7700 900123", "+44 (0)7700 900123", "447700900123", "0044 7700 900123"],
)
def test_uk_numbers_are_normalised(raw):
    assert normalise_uk_number(raw) == "+447700900123"


@pytest.mark.parametrize("raw", ["+1 415 555 0100", "12345", "+44 07700 900123", "07700 9001"])
def test_bad_numbers_are_refused(raw):
    with pytest.raises(ValueError):
        normalise_uk_number(raw)


def test_mask_hides_most_digits():
    assert mask("+447700900123") == "+44*******123"


def test_calling_hours():
    assert within_calling_hours(DAYTIME)
    assert not within_calling_hours(LATE)
    assert not within_calling_hours(datetime(2026, 12, 24, 7, 59, tzinfo=UK))


def test_only_consented_numbers_can_be_called():
    allowed = consented_numbers("07700 900123, +447700900456")
    assert check_call_allowed("07700900123", allowed, DAYTIME) == "+447700900123"
    with pytest.raises(PermissionError, match="CONSENTED_NUMBERS"):
        check_call_allowed("07700900999", allowed, DAYTIME)
    with pytest.raises(PermissionError, match="9pm"):
        check_call_allowed("07700900123", allowed, LATE)


def test_empty_consent_list_blocks_everything():
    with pytest.raises(PermissionError):
        check_call_allowed("07700900123", consented_numbers(""), DAYTIME)


@pytest.mark.parametrize(
    "said, reason, expected",
    [
        ("Yes, Tuesday at ten, see you then.", "customer-ended-call", "Appointment booked"),
        ("Can you call me back next week?", "customer-ended-call", "Call back"),
        ("No thanks, we're fine.", "customer-ended-call", "Not interested"),
        ("That works, but please don't call this number again", None, "Not interested"),
        ("", "customer-did-not-answer", "No answer"),
        ("", "voicemail", "Voicemail"),
        ("", "assistant-ended-call", "No answer"),
        ("Hmm, maybe.", "customer-ended-call", "Call back"),
    ],
)
def test_outcome_guess(said, reason, expected):
    transcript = [{"role": "assistant", "text": "Hi, I'm an AI assistant. That works?"}]
    if said:
        transcript.append({"role": "user", "text": said})
    assert classify_outcome(transcript, reason) == expected


def test_record_round_trip(tmp_path):
    record = CallRecord(
        call_id="abc", stack="vapi", script="restaurant_cafe", to="+447700900123",
        started_at="2026-12-24T14:00:00Z", transcript=[{"role": "user", "text": "Hello"}],
        outcome="Call back",
    )
    path = record.save(tmp_path)
    assert path.name == "2026-12-24-vapi-abc.json"
    assert CallRecord.load(path) == record
    assert record.transcript_text() == "Them: Hello"


def test_record_refuses_unknown_outcome():
    with pytest.raises(ValueError):
        CallRecord(call_id="x", stack="vapi", script="s", to="+447700900123", started_at="2026", outcome="Sold")


VAPI_ENDED = {
    "id": "call-1",
    "status": "ended",
    "endedReason": "customer-ended-call",
    "startedAt": "2026-12-24T14:00:00Z",
    "endedAt": "2026-12-24T14:02:00Z",
    "cost": 0.23,
    "artifact": {
        "recordingUrl": "https://example.com/rec.wav",
        "messages": [
            {"role": "system", "message": "You are Sam..."},
            {"role": "bot", "message": "Hi, it's Sam, an AI assistant."},
            {"role": "user", "message": "Go on then, book it for Tuesday."},
        ],
    },
}


def test_transcript_skips_system_prompt():
    turns = read_transcript(VAPI_ENDED)
    assert [t["role"] for t in turns] == ["assistant", "user"]


def test_transcript_falls_back_to_plain_text():
    turns = read_transcript({"transcript": "AI: Hello\nUser: Who is this?"})
    assert turns == [{"role": "assistant", "text": "Hello"}, {"role": "user", "text": "Who is this?"}]


def test_record_from_vapi():
    record = record_from_vapi(VAPI_ENDED, "restaurant_cafe", "+447700900123")
    assert record.outcome == "Appointment booked"
    assert record.recording_url == "https://example.com/rec.wav"
    assert record.cost_usd == 0.23


def test_place_call_posts_then_polls_until_ended():
    replies = [{"id": "call-1", "status": "queued"}, {"id": "call-1", "status": "in-progress"}, VAPI_ENDED]
    seen = []

    def opener(request, timeout):
        seen.append((request.get_method(), request.full_url))
        return io.BytesIO(json.dumps(replies.pop(0)).encode())

    payload = call_payload({"name": "test"}, "pn-1", "+447700900123")
    call = place_call(payload, "key", opener=opener, sleep=lambda s: None)
    assert call["status"] == "ended"
    assert seen[0] == ("POST", "https://api.vapi.ai/call")
    assert seen[1:] == [("GET", "https://api.vapi.ai/call/call-1")] * 2


def test_place_call_gives_up_after_max_wait():
    def opener(request, timeout):
        return io.BytesIO(json.dumps({"id": "call-1", "status": "in-progress"}).encode())

    call = place_call({}, "key", opener=opener, sleep=lambda s: None, max_wait=10)
    assert call["status"] == "in-progress"


@pytest.fixture
def call_env(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY"):
        monkeypatch.setenv(name, "test-key")
    for name in ("LLM_MODEL", "CALL_SCRIPT", "VAPI_PHONE_NUMBER_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "test-voice")
    monkeypatch.setenv("CONSENTED_NUMBERS", "07700900123")
    monkeypatch.setattr("engine.outbound.load_dotenv", lambda: None)
    monkeypatch.setattr("engine.outbound.check_call_allowed",
                        lambda to, allowed: check_call_allowed(to, allowed, DAYTIME))


def test_dry_run_sends_nothing_and_masks_number(call_env, monkeypatch, capsys):
    def no_network(*args, **kwargs):
        raise AssertionError("dry run must not call Vapi")

    monkeypatch.setattr("engine.outbound.place_call", no_network)
    main(["--to", "07700900123"])
    out = capsys.readouterr().out
    assert "Dry run" in out
    assert "+447700900123" not in out
    assert "+44*******123" in out


def test_dial_needs_phone_number_id(call_env):
    with pytest.raises(ValueError, match="VAPI_PHONE_NUMBER_ID"):
        main(["--to", "07700900123", "--dial"])


def test_unconsented_number_is_blocked_before_anything_loads(call_env):
    with pytest.raises(PermissionError):
        main(["--to", "07700900999"])


def test_do_not_call_list_blocks_a_consented_number(call_env):
    Store.open().add_do_not_call(["+447700900123"], "TPS check")
    with pytest.raises(PermissionError, match="do-not-call"):
        main(["--to", "07700900123"])


def test_opt_out_is_saved_after_the_call(call_env, monkeypatch, tmp_path, capsys):
    ended = {**VAPI_ENDED, "artifact": {"messages": [{"role": "user", "message": "Please don't call me again."}]}}
    monkeypatch.setenv("VAPI_PHONE_NUMBER_ID", "pn-1")
    monkeypatch.setenv("VAPI_API_KEY", "test-key")
    monkeypatch.setattr("engine.outbound.place_call", lambda *a: ended)
    monkeypatch.setattr(CallRecord, "save", lambda self: tmp_path / "call.json")
    main(["--to", "07700900123", "--dial"])
    assert "do-not-call list" in capsys.readouterr().out
    with pytest.raises(PermissionError, match="do-not-call"):
        main(["--to", "07700900123"])
