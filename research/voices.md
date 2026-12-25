# British voices and speech models (issue #2)

Checked 20 Dec 2026. List prices in US dollars. Code version: `engine/voices.py`
(run `python -m engine.voices` for the cost table).

## Shortlist

| Use | Option | Price | Why |
|-----|--------|-------|-----|
| Voice (TTS) | ElevenLabs Flash v2.5 | $0.04 per 1k characters | Built for low-latency agents, big library of British voices. Default for the first round. |
| Voice (TTS) | Cartesia Sonic | about 1 credit per character, dollar rate depends on plan | Very fast, good for interruptions. Pipecat and LiveKit both support it. |
| Voice (TTS) | Deepgram Aura-2 | $0.030 per 1k characters | Same vendor as the speech-to-text, so one key. Check British voices by ear. |
| Voice (TTS) | Google Chirp 3: HD (en-GB) | $30 per 1M characters, first 1M a month free | First 1M characters a month free on Google Cloud. |
| Voice (TTS) | Google Neural2 (en-GB) | $16 per 1M characters, first 1M a month free | Cheap fallback. |
| Hearing (STT) | Deepgram Nova-3, `language=en-GB` | $0.0048 a minute streaming | Fast, cheap, $200 free credit. Default. |
| Hearing (STT) | ElevenLabs Scribe realtime | $0.22 an hour | Backup if Nova-3 struggles with accents. |

## Cost per call minute (speech only)

Assumes about 900 characters per spoken minute and the AI talking half the call.
Telephony and the LLM come on top and go in issue #5.

- ElevenLabs Flash + Nova-3: about $0.023 a minute
- Cartesia, Aura-2 or Chirp 3 HD + Nova-3: about $0.018 a minute
- Google Neural2 + Nova-3: about $0.012 a minute

Speech is a small share of the cost. Voice quality should decide, not price.

## How to test

1. Keep the voice fixed (ElevenLabs Flash + Nova-3) while comparing stacks, so the score is about the stack.
2. Then, on the winning stack, run the same script with 2 or 3 voices and score `voice` only.
3. Pick one male and one female British voice; note the voice ID in `research/scores.csv` notes.

## Sources

- [Google Cloud Text-to-Speech pricing](https://cloud.google.com/text-to-speech/pricing)
- [Deepgram pricing](https://deepgram.com/pricing)
- [Cartesia pricing docs](https://docs.cartesia.ai/pricing.md) and [plans](https://cartesia.ai/pricing)
- [ElevenLabs API pricing](https://elevenlabs.io/pricing/api)
- [ElevenLabs models (Flash)](https://elevenlabs.io/docs/models)
