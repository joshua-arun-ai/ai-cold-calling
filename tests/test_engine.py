import pytest

from engine.config import Settings
from engine.script import CallScript
from engine.scoring import summarise


def test_restaurant_script_builds_prompt():
    prompt = CallScript.load("restaurant_cafe").system_prompt()
    assert "AI assistant" in prompt
    assert "Brightside Bookings" in prompt


def test_settings_need_key_for_provider(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    with pytest.raises(ValueError):
        Settings.from_env()


def test_scoring_ranks_stacks(tmp_path):
    f = tmp_path / "s.csv"
    f.write_text(
        "date,stack,llm,script,tester,latency,voice,interruptions,on_script,notes\n"
        "2027-01-01,pipecat,claude,restaurant_cafe,a,4,4,4,4,\n"
        "2027-01-01,vapi,gemini,restaurant_cafe,b,2,2,2,2,\n"
    )
    result = summarise(str(f))
    assert result[0]["stack"] == "pipecat"
    assert result[0]["overall"] == 4
