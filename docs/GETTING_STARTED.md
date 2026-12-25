# Getting started

## 1. Install

```bash
git clone https://github.com/joshua-arun-ai/ai-cold-calling.git
cd ai-cold-calling
python -m venv .venv && source .venv/bin/activate   # Python 3.11 or newer
pip install -e ".[dev,pipecat]"
pytest
```

Pipecat and LiveKit Agents pin different versions of some packages, so use a second virtual environment for LiveKit: `pip install -e ".[dev,livekit]"`.

## 2. Add your keys

```bash
cp .env.example .env
```

| Setting | For | Notes |
|---------|-----|-------|
| `DEEPGRAM_API_KEY` | Speech to text | Free credit on sign-up |
| `ELEVENLABS_API_KEY`, `ELEVENLABS_VOICE_ID` | The voice | Pick a British voice from the ElevenLabs voice library |
| `LLM_PROVIDER` and `ANTHROPIC_API_KEY` or `GOOGLE_API_KEY` | The brain | `claude`, `gemini` or `open_weight` |
| `OPEN_WEIGHT_BASE_URL` | Self-hosted model | Any OpenAI-compatible endpoint |
| `VAPI_API_KEY` | Vapi stack and outbound calls | Private key from the Vapi dashboard |
| `VAPI_PHONE_NUMBER_ID` | Outbound calls | A number imported into Vapi, or [your own mobile number](OWN_NUMBER.md). Free Vapi numbers cannot call out |
| `CONSENTED_NUMBERS` | Outbound calls | Comma-separated UK numbers that have agreed to be called |
| `CALL_SCRIPT` | All stacks | A script name from `engine/scripts/` |

`.env` is ignored by git. Never commit keys, phone numbers or lead data.

## 3. Talk to a bot

| Stack | Command |
|-------|---------|
| Pipecat | `python -m engine.stacks.pipecat_bot`, then open http://localhost:7860 |
| LiveKit Agents | `python -m engine.stacks.livekit_agent console` (needs a microphone; on Linux install PortAudio) |
| Vapi | `python -m engine.stacks.vapi_hosted --create`, then talk to it in the Vapi dashboard |

Browser and microphone tests leave out phone line delay, so re-check latency on a real call.

## 4. Place one outbound call

```bash
python -m engine.outbound --to 07700900123           # dry run: checks and prints the request
python -m engine.outbound --to 07700900123 --dial    # places the call
```

The call is blocked unless the number is a UK number on `CONSENTED_NUMBERS` and it is between 8am and 9pm UK time. When the call ends, the transcript, recording link, cost and an outcome guess are saved to `calls/` (ignored by git). Outcomes are one of: No answer, Voicemail, Not interested, Call back, Appointment booked.

A number on the call centre's do-not-call list is refused too, and anyone who asks not to be called again is added to it.

To call a whole list, use the [call centre app](CALL_CENTRE.md).

## 5. Score a round of test calls

```bash
python -m engine.testplan --testers alex,sam --out research/test-plan.csv
python -m engine.scoring add --stack pipecat --llm claude --script restaurant_cafe \
    --tester alex --latency 4 --voice 3 --interruptions 4 --on-script 5 --notes "paused after objection"
python -m engine.scoring            # averages per stack and model
python -m engine.scoring decide     # suggests a stack once each has 5 scored calls
```

The score sheet is explained in [research/test-calls.md](../research/test-calls.md). To choose between stacks, voices and phone lines, see [CHOOSING_A_SETUP.md](CHOOSING_A_SETUP.md).
