"""One shared test setup, so all three stacks get the same script, voice and models."""
from __future__ import annotations

import os
from dataclasses import dataclass

from engine.config import Settings
from engine.script import CallScript
from engine.voices import DEFAULT_PAIRING, STT_OPTIONS, TTS_OPTIONS

# Small, fast models that all three stacks accept. Set LLM_MODEL to try another.
DEFAULT_MODELS = {"claude": "claude-haiku-4-5-20251001", "gemini": "gemini-3.5-flash"}
DEFAULT_SCRIPT = "restaurant_cafe"


@dataclass(frozen=True)
class TestSetup:
    script: CallScript
    system_prompt: str
    llm_provider: str
    llm_model: str
    llm_api_key: str | None
    llm_base_url: str | None
    stt_model: str
    stt_language: str
    tts_model: str
    voice_id: str


def require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ValueError(f"{name} is not set, add it to your .env file")
    return value


def load_setup(script_name: str | None = None) -> TestSetup:
    return setup_for(CallScript.load(script_name or os.getenv("CALL_SCRIPT") or DEFAULT_SCRIPT))


def setup_for(script: CallScript, system_prompt: str | None = None) -> TestSetup:
    """Pair a script with the voice, speech and model settings from the environment."""
    settings = Settings.from_env()
    if script.goal.strip() == "TODO":
        raise ValueError(f"Script {script.name!r} is not written yet")
    model = settings.llm_model or DEFAULT_MODELS.get(settings.llm_provider)
    if not model:
        raise ValueError("LLM_MODEL is required when LLM_PROVIDER=open_weight")
    stt = STT_OPTIONS[DEFAULT_PAIRING["stt"]]
    return TestSetup(
        script=script,
        system_prompt=system_prompt or script.system_prompt(),
        llm_provider=settings.llm_provider,
        llm_model=model,
        llm_api_key={
            "claude": settings.anthropic_api_key,
            "gemini": settings.google_api_key,
            "open_weight": os.getenv("OPEN_WEIGHT_API_KEY") or "not-needed",
        }[settings.llm_provider],
        llm_base_url=settings.open_weight_base_url if settings.llm_provider == "open_weight" else None,
        stt_model=stt.model,
        stt_language=stt.language,
        tts_model=TTS_OPTIONS[DEFAULT_PAIRING["tts"]].model,
        voice_id=require_env("ELEVENLABS_VOICE_ID"),
    )
