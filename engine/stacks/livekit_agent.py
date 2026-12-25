"""LiveKit Agents test bot.

Usage: python -m engine.stacks.livekit_agent console
Console mode talks through your own microphone, so it needs no phone number
and no LiveKit server. Pick another script with CALL_SCRIPT=name.
"""
from __future__ import annotations

from dotenv import load_dotenv
from livekit.agents import Agent, AgentServer, AgentSession, JobContext, cli
from livekit.plugins import deepgram, elevenlabs, silero

from engine.stacks.common import TestSetup, load_setup, require_env


def build_llm(setup: TestSetup):
    if setup.llm_provider == "claude":
        from livekit.plugins import anthropic

        return anthropic.LLM(model=setup.llm_model, api_key=setup.llm_api_key)
    if setup.llm_provider == "gemini":
        from livekit.plugins import google

        return google.LLM(model=setup.llm_model, api_key=setup.llm_api_key)
    from livekit.plugins import openai

    return openai.LLM(model=setup.llm_model, api_key=setup.llm_api_key, base_url=setup.llm_base_url)


def build_parts(setup: TestSetup) -> dict:
    return {
        "stt": deepgram.STT(
            model=setup.stt_model,
            language=setup.stt_language,
            api_key=require_env("DEEPGRAM_API_KEY"),
        ),
        "llm": build_llm(setup),
        "tts": elevenlabs.TTS(
            voice_id=setup.voice_id,
            model=setup.tts_model,
            api_key=require_env("ELEVENLABS_API_KEY"),
        ),
    }


server = AgentServer()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    setup = load_setup()
    session = AgentSession(vad=silero.VAD.load(), **build_parts(setup))
    await session.start(agent=Agent(instructions=setup.system_prompt), room=ctx.room)
    # Say the opening line word for word, the same as the other stacks.
    await session.say(setup.script.opening)


# Plugins must be imported on the main thread, so load the model ones up front.
if __name__ == "__main__":
    load_dotenv()
    from livekit.plugins import anthropic, google, openai  # noqa: F401

    cli.run_app(server)
