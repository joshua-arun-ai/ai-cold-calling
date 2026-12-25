import io
import json

import pytest

from engine.stacks.common import load_setup
from engine.stacks.vapi_hosted import assistant_payload, create_assistant

KEYS = ("ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY")


@pytest.fixture(autouse=True)
def fake_env(monkeypatch):
    for name in ("LLM_MODEL", "CALL_SCRIPT", "OPEN_WEIGHT_API_KEY", "OPEN_WEIGHT_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    for name in KEYS:
        monkeypatch.setenv(name, "test-key")
    monkeypatch.setenv("LLM_PROVIDER", "claude")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "test-voice")


def test_setup_uses_shared_defaults():
    setup = load_setup()
    assert setup.script.name == "restaurant_cafe"
    assert setup.stt_language == "en-GB"
    assert setup.tts_model == "eleven_flash_v2_5"


def test_unfinished_script_is_refused(tmp_path, monkeypatch):
    import engine.script
    (tmp_path / "draft.yaml").write_text("caller_name: Sam\ncompany: Example\ngoal: TODO\nopening: Hi\n")
    monkeypatch.setattr(engine.script, "SCRIPTS_DIR", tmp_path)
    with pytest.raises(ValueError, match="not written"):
        load_setup("draft")


def test_voice_is_required(monkeypatch):
    monkeypatch.delenv("ELEVENLABS_VOICE_ID")
    with pytest.raises(ValueError, match="ELEVENLABS_VOICE_ID"):
        load_setup()


def test_vapi_payload_has_no_phone_number():
    payload = assistant_payload(load_setup())
    assert payload["model"]["provider"] == "anthropic"
    assert payload["voice"]["voiceId"] == "test-voice"
    assert "AI assistant" in payload["firstMessage"]
    assert not {"phoneNumber", "phoneNumberId", "customer"} & payload.keys()


def test_vapi_can_hang_up_and_reports_how_it_went():
    payload = assistant_payload(load_setup())
    assert [t["type"] for t in payload["model"]["tools"]] == ["endCall"]
    assert "endCall" in payload["model"]["messages"][0]["content"]
    schema = payload["analysisPlan"]["structuredDataPlan"]["schema"]
    assert set(schema["required"]) <= schema["properties"].keys()


def test_vapi_open_weight_needs_model_and_sends_url(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "open_weight")
    monkeypatch.setenv("OPEN_WEIGHT_BASE_URL", "http://model.local/v1")
    with pytest.raises(ValueError, match="LLM_MODEL"):
        load_setup()
    monkeypatch.setenv("LLM_MODEL", "some-model")
    model = assistant_payload(load_setup())["model"]
    assert model["provider"] == "custom-llm"
    assert model["url"] == "http://model.local/v1"


def test_vapi_create_posts_only_to_assistant_endpoint():
    seen = {}

    def opener(request, timeout):
        seen["url"] = request.full_url
        seen["body"] = json.loads(request.data)
        return io.BytesIO(b'{"id": "abc"}')

    assert create_assistant({"name": "x"}, "k", opener=opener) == "abc"
    assert seen == {"url": "https://api.vapi.ai/assistant", "body": {"name": "x"}}


# The two open-source stacks are heavy installs, so these skip if not present.
@pytest.mark.parametrize("provider", ["claude", "gemini", "open_weight"])
def test_pipecat_pipeline_builds(monkeypatch, provider):
    pytest.importorskip("pipecat")
    from pipecat.processors.frame_processor import FrameProcessor

    from engine.stacks.pipecat_bot import build_pipeline

    class Transport:
        def input(self):
            return FrameProcessor()

        def output(self):
            return FrameProcessor()

    _use(monkeypatch, provider)
    assert build_pipeline(Transport(), load_setup())


@pytest.mark.parametrize("provider", ["claude", "gemini", "open_weight"])
def test_livekit_parts_build(monkeypatch, provider):
    pytest.importorskip("livekit.agents")
    from engine.stacks.livekit_agent import build_parts

    _use(monkeypatch, provider)
    assert set(build_parts(load_setup())) == {"stt", "llm", "tts"}


def _use(monkeypatch, provider):
    monkeypatch.setenv("LLM_PROVIDER", provider)
    if provider == "open_weight":
        monkeypatch.setenv("OPEN_WEIGHT_BASE_URL", "http://model.local/v1")
        monkeypatch.setenv("LLM_MODEL", "some-model")
