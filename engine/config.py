"""Settings for the calling engine, read from environment variables.

Everyone runs on their own API keys, so nothing is hard-coded here.
Copy .env.example to .env and fill in the keys you want to use.
"""
from __future__ import annotations

import os
from dataclasses import dataclass

LLM_PROVIDERS = ("claude", "gemini", "open_weight")


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_model: str
    anthropic_api_key: str | None
    google_api_key: str | None
    open_weight_base_url: str | None
    caller_id: str | None

    @classmethod
    def from_env(cls) -> "Settings":
        provider = os.getenv("LLM_PROVIDER", "claude").strip().lower()
        if provider not in LLM_PROVIDERS:
            raise ValueError(f"LLM_PROVIDER must be one of {LLM_PROVIDERS}, got {provider!r}")
        settings = cls(
            llm_provider=provider,
            llm_model=os.getenv("LLM_MODEL", ""),
            anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
            google_api_key=os.getenv("GOOGLE_API_KEY") or None,
            open_weight_base_url=os.getenv("OPEN_WEIGHT_BASE_URL") or None,
            caller_id=os.getenv("CALLER_ID") or None,
        )
        settings.check()
        return settings

    def check(self) -> None:
        needed = {
            "claude": ("ANTHROPIC_API_KEY", self.anthropic_api_key),
            "gemini": ("GOOGLE_API_KEY", self.google_api_key),
            "open_weight": ("OPEN_WEIGHT_BASE_URL", self.open_weight_base_url),
        }[self.llm_provider]
        if not needed[1]:
            raise ValueError(f"{needed[0]} is required when LLM_PROVIDER={self.llm_provider}")
