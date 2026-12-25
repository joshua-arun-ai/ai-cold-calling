# AI Cold Calling

**An open-source toolkit for building, testing and running AI phone callers with UK numbers and natural British voices.**

[![Tests](https://github.com/joshua-arun-ai/ai-cold-calling/actions/workflows/tests.yml/badge.svg)](https://github.com/joshua-arun-ai/ai-cold-calling/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

AI Cold Calling lets you write a call script once in YAML and run it on three voice stacks side by side (Pipecat, LiveKit Agents and Vapi), score each test call, compare the real cost per minute, and place a single outbound call with a saved transcript and outcome. The call centre app puts a screen on top: draw a call flow, load a lead list and run a campaign for any business. Safety checks are built in from the start: consent lists, UK calling hours and dry runs by default.

![A call flow with a test chat beside it](docs/images/flow.png)

---

## Features

- **Call centre app.** Edit a call flow, try it in a test chat, import leads, compare two versions, and follow up the people who said yes. Practise with made-up people before any phone rings.
- **Careful dialling.** Every call is checked for consent, do-not-call, hours and limits at the moment it is dialled. Anyone who asks not to be called again is never called again.
- **One script, three stacks.** The same script, voice, speech model and LLM run on [Pipecat](https://github.com/pipecat-ai/pipecat), [LiveKit Agents](https://github.com/livekit/agents) and [Vapi](https://vapi.ai), so comparisons are like for like.
- **British by default.** UK English speech recognition (Deepgram Nova-3 `en-GB`), a shortlist of British voices and UK number handling.
- **Swap the brain.** Claude, Gemini or any OpenAI-compatible open-weight model, chosen with one setting.
- **Cost per minute calculator.** Telephony, speech, voice and LLM costs per stack, to UK mobiles or landlines.
- **Test-call scoring.** A fair call order across stacks, a validated score sheet, and a pick that weighs quality against cost.
- **One-command outbound call.** Dials through Vapi, waits for the call to end, and saves the transcript, recording link, cost and an outcome guess.
- **Safe by design.** Calls only numbers on your consent list, only between 8am and 9pm UK time, and never dials unless you pass `--dial`.

## Quick start

```bash
git clone https://github.com/joshua-arun-ai/ai-cold-calling.git
cd ai-cold-calling
python -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -e ".[dev,pipecat]"
pytest
cp .env.example .env                                # add your own keys
```

Open the call centre and run a practice campaign, no keys needed:

```bash
python -m callcentre                                # then open http://localhost:8400
```

How to use it, and how to switch on real calls: **[docs/CALL_CENTRE.md](docs/CALL_CENTRE.md)**.

Talk to the Pipecat bot in your browser:

```bash
python -m engine.stacks.pipecat_bot                 # then open http://localhost:7860
```

Full setup, keys and every command: **[docs/GETTING_STARTED.md](docs/GETTING_STARTED.md)**.

## Commands

| Command | What it does |
|---------|--------------|
| `python -m callcentre` | The call centre app, at http://localhost:8400 |
| `python -m engine.stacks.pipecat_bot` | Pipecat bot you can talk to in the browser |
| `python -m engine.stacks.livekit_agent console` | LiveKit Agents bot in the terminal (needs a microphone) |
| `python -m engine.stacks.vapi_hosted --create` | Creates the same assistant on Vapi |
| `python -m engine.outbound --to <number>` | Checks and prints an outbound call. Add `--dial` to place it |
| `python -m engine.costs` | Cost per minute for each stack |
| `python -m engine.voices` | British voice and speech model shortlist with costs |
| `python -m engine.testplan` | A fair order for a round of test calls |
| `python -m engine.scoring add ...` | Log a scored test call |
| `python -m engine.scoring decide` | Suggest a stack from scores and cost |

## Writing a call script

Scripts live in [`engine/scripts/`](engine/scripts) and every stack reads the same file:

```yaml
caller_name: Sophie
company: Brightside Bookings
goal: Book a 15 minute chat with the owner.
opening: Hi, this is Sophie, an AI assistant calling from Brightside Bookings. Have I caught you at an OK time?
key_points:
  - Answers enquiries and bookings automatically
objections:
  "We're too busy": Completely understand. Could I book 15 minutes at a quieter time this week?
close: Would Tuesday or Wednesday afternoon suit?
```

The caller always says it is an AI assistant, and stops calling anyone who asks it to.

## Cost at a glance

Calling UK mobiles with the same voice and model on every stack (list prices, December 2026):

| Stack | Cost a minute |
|-------|---------------|
| LiveKit Agents, self-hosted | about $0.061 |
| Pipecat, self-hosted | about $0.065 |
| LiveKit Cloud or Pipecat Cloud | about $0.075 |
| Vapi | about $0.115 |

Breakdown, assumptions and sources: [research/costs.md](research/costs.md).

## Calling rules (UK)

Read this before calling anyone. This is not legal advice.

- Automated or AI-voiced marketing calls need the person's **specific consent to automated calls from you** under PECR. Consent to marketing in general is not enough, and the rule is the same for businesses. The ICO does not spell out how it treats AI that holds a conversation, so this project takes the strict reading. Test on yourself and on people who have said yes.
- Live marketing calls must be screened against the **TPS and CTPS** registers unless the person has consented.
- Every call must show a **valid caller ID**, and Ofcom limits abandoned and silent calls.

Sources: [ICO guide to telephone marketing](https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/guide-to-pecr/electronic-and-telephone-marketing/telephone-marketing/), [Ofcom on abandoned and silent calls](https://www.ofcom.org.uk/phones-and-broadband/unwanted-calls-and-messages/silent-calls).

## Project layout

```
callcentre/        call centre app: flows, campaigns, dialler, screens
  flows/           starter call flows (YAML)
engine/            calling engine
  scripts/         call scripts (YAML)
  stacks/          Pipecat, LiveKit Agents and Vapi setups
  calls.py         call records, UK numbers, outcomes
  outbound.py      one-command outbound call
  costs.py         cost per minute
  voices.py        voice and speech model shortlist
  scoring.py       test-call score sheet and stack pick
  testplan.py      test-call order
research/          stack, voice and cost research with sources
docs/              call centre guide, getting started, choosing a setup, roadmap
tests/             pytest suite
```

## Roadmap

1. **Test AI on calls**: three stacks scored on 20 test calls. *In progress*
2. **First working caller**: a UK number places a real call and saves the transcript. *Code ready, waiting on a number*
3. **Campaign MVP**: load a lead list and script, run a batch, log outcomes to a CRM. *App ready, CRM and first real campaign to do*
4. **Compliant and scaled**: TPS and CTPS screening, caller ID, several numbers in parallel

Details in [docs/ROADMAP.md](docs/ROADMAP.md).

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Authors

Built by **Joshua Boladuro** ([@joshuaboladuro](https://github.com/joshuaboladuro)) and **Arun McGoay** ([@Arun-FEDEV](https://github.com/Arun-FEDEV)).

## License

[MIT](LICENSE). Parts of the call centre app are derived from [Dograh](https://github.com/dograh-hq/dograh) (BSD 2-Clause) and [AI Native Call Center](https://github.com/rasonyang/ai-native-callcenter) (Apache 2.0). See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and [how we chose](research/call-centre-apps.md).
