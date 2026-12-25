# Stack shortlist (issue #1)

We test one hosted platform against two open-source stacks, all in Python, with the same script and the same scoring.

| Stack | Type | Licence | Telephony | Why it's on the list |
|-------|------|---------|-----------|----------------------|
| Pipecat | Open source framework | BSD-2 | Twilio / Telnyx media streams, SIP | Very flexible pipeline, swap any STT, LLM or TTS |
| LiveKit Agents | Open source framework | Apache 2.0 | LiveKit SIP (bring your own trunk) | Strong real-time infra, built-in turn detection |
| Vapi | Hosted platform | Proprietary | Built in, UK numbers available | Fastest to a working call, gives a quality baseline |

## How to run a test

All three use the same script, British transcription, voice and model (`engine/stacks/common.py`). None of them dials a phone number.

1. `python -m venv .venv && source .venv/bin/activate`
2. `pip install -e ".[dev,pipecat]"` or `pip install -e ".[dev,livekit]"` (separate virtual environments keep them from clashing)
3. `cp .env.example .env` and fill in the keys, including `ELEVENLABS_VOICE_ID`
4. Start one:
   - Pipecat: `python -m engine.stacks.pipecat_bot`, then open http://localhost:7860
   - LiveKit: `python -m engine.stacks.livekit_agent console` (needs a microphone; on Linux install PortAudio first)
   - Vapi: `python -m engine.stacks.vapi_hosted --create`, then talk to the assistant in the Vapi dashboard

Checked 22 Dec 2026 with pipecat-ai 1.19.0 and livekit-agents 1.9.6: all three build, and the Pipecat browser page connects. Spoken tests need your own keys.

Browser and microphone tests are fine for comparing voice, interruptions and script. Phone line delay will come on top, so latency needs a re-check once we have a number (issue #6).

The default model is Claude Haiku 4.5 because Vapi's published SDK does not list Haiku 5.5 yet ([Vapi server SDK](https://pypi.org/project/vapi_server_sdk/), [Vapi API](https://docs.vapi.ai/api-reference/assistants/create)). Change `LLM_MODEL` to try others.

## Models to try on each stack

- LLM: Claude, Gemini, or an open-weight model on any OpenAI-compatible endpoint
- Speech-to-text and text-to-speech: pick British voices in issue #2

## What we record per stack

- Setup time to first call
- Scores from `research/test-calls.md`
- Cost per minute (LLM + STT + TTS + telephony): see [costs.md](costs.md). Calling UK mobiles, about $0.06 a minute self-hosted, $0.075 on LiveKit Cloud or Pipecat Cloud, $0.115 on Vapi.

## Decision

To be filled in after the 20 test calls (issue #5).

## Outbound calls on Vapi (checked 24 Dec 2026)

- Start a call with `POST https://api.vapi.ai/call`, giving an assistant (saved `assistantId` or a one-off `assistant`), `phoneNumberId` and `customer.number`. `engine/outbound.py` sends the one-off assistant so all three stacks keep the same settings.
- Free Vapi numbers cannot make outbound calls, so we need a number imported into Vapi (for example a Twilio UK number, issue #6) before the first real call.
- Recordings and logs are fetched per call id (`/call/{id}/mono-recording`, `/call/{id}/call-logs` and so on), each a short-lived signed link.
- Our engine waits for the call to end, saves the transcript, recording link, cost and a guessed outcome to `calls/` (not in git), using fixed outcome labels ready for a CRM.

Sources: [Vapi outbound calling](https://docs.vapi.ai/calls/outbound-calling), [Vapi create call](https://docs.vapi.ai/api-reference/calls/create), [Vapi retrieve call artifacts](https://docs.vapi.ai/assistants/retrieve-call-artifacts)
