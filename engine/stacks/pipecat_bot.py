"""Pipecat test bot. Talk to it in your browser; no phone number needed.

Usage: python -m engine.stacks.pipecat_bot    then open the address it prints.
Pick another script with CALL_SCRIPT=name.
"""
from __future__ import annotations

from dotenv import load_dotenv
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
)
from pipecat.services.deepgram.stt import DeepgramSTTService
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService
from pipecat.transports.base_transport import BaseTransport, TransportParams
from pipecat.workers.runner import WorkerRunner
from pipecat.pipeline.worker import PipelineWorker

from engine.stacks.common import TestSetup, load_setup, require_env


def build_llm(setup: TestSetup):
    if setup.llm_provider == "claude":
        from pipecat.services.anthropic.llm import AnthropicLLMService as Service
        extra = {}
    elif setup.llm_provider == "gemini":
        from pipecat.services.google.llm import GoogleLLMService as Service
        extra = {}
    else:
        from pipecat.services.openai.llm import OpenAILLMService as Service
        extra = {"base_url": setup.llm_base_url}
    return Service(
        api_key=setup.llm_api_key,
        settings=Service.Settings(model=setup.llm_model, system_instruction=setup.system_prompt),
        **extra,
    )


def build_pipeline(transport: BaseTransport, setup: TestSetup) -> Pipeline:
    stt = DeepgramSTTService(
        api_key=require_env("DEEPGRAM_API_KEY"),
        settings=DeepgramSTTService.Settings(model=setup.stt_model, language=setup.stt_language),
    )
    tts = ElevenLabsTTSService(
        api_key=require_env("ELEVENLABS_API_KEY"),
        settings=ElevenLabsTTSService.Settings(voice=setup.voice_id, model=setup.tts_model),
    )
    user, assistant = LLMContextAggregatorPair(
        LLMContext(), user_params=LLMUserAggregatorParams(vad_analyzer=SileroVADAnalyzer())
    )
    return Pipeline(
        [transport.input(), stt, user, build_llm(setup), tts, transport.output(), assistant]
    )


async def bot(runner_args) -> None:
    """Entry point found by the Pipecat development runner."""
    from pipecat.runner.utils import create_transport

    setup = load_setup()
    transport = await create_transport(
        runner_args,
        {"webrtc": lambda: TransportParams(audio_in_enabled=True, audio_out_enabled=True)},
    )
    worker = PipelineWorker(build_pipeline(transport, setup))

    @transport.event_handler("on_client_connected")
    async def on_connected(transport, client):
        # Say the opening line word for word, the same as the other stacks.
        await worker.queue_frames([TTSSpeakFrame(setup.script.opening, append_to_context=True)])

    @transport.event_handler("on_client_disconnected")
    async def on_disconnected(transport, client):
        await worker.cancel()

    runner = WorkerRunner(handle_sigint=runner_args.handle_sigint)
    await runner.add_workers(worker)
    await runner.run()


if __name__ == "__main__":
    load_dotenv()
    from pipecat.runner.run import main

    main()
