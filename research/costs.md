# Cost per call minute by stack (issue #5)

Checked 22 Dec 2026. List prices in US dollars. Code version: `engine/costs.py`
(run `python -m engine.costs`, add `--to landline`, `--llm claude_haiku_5_5` or `--calls 20`).

## Result, calling UK mobiles

Same voice (ElevenLabs Flash + Deepgram Nova-3) and LLM (Claude Haiku 4.5) on every stack.

| Option | Platform | Phone line | Speech | LLM | Total a minute | 200 calls x 2 min |
|--------|----------|-----------|--------|-----|----------------|-------------------|
| LiveKit Agents, self-hosted | 0 | 0.0265 | 0.0228 | 0.0112 | **$0.061** | $24 |
| Pipecat, self-hosted | 0 | 0.0305 | 0.0228 | 0.0112 | **$0.065** | $26 |
| Pipecat Cloud | 0.01 | 0.0305 | 0.0228 | 0.0112 | $0.075 | $30 |
| LiveKit Cloud (Ship) | 0.014 | 0.0265 | 0.0228 | 0.0112 | $0.075 | $30 |
| Vapi | 0.05 | 0.0305 | 0.0228 | 0.0112 | **$0.115** | $46 |

Calling landlines drops every row by about 1.5 cents a minute.

## What this tells us

- Vapi costs nearly double the open-source stacks, almost all of it the 5c platform fee. Fine as a quality baseline for the 20 test calls, not for campaigns.
- The phone line is now the biggest single cost (UK mobiles about 3c a minute). A SIP trunk is a bit cheaper than Twilio's normal voice API.
- LiveKit Cloud's free Build plan covers 1,000 agent and 1,000 SIP minutes a month, which covers a full test phase. So for testing, LiveKit Cloud is effectively as cheap as self-hosting with much less setup.
- The LLM is small. Claude Haiku 5.5 is listed at a tenth of Haiku 4.5's price, which would take the LLM to about 0.1c a minute, but Vapi's SDK does not list it yet.
- Cost does not separate Pipecat and LiveKit much. The test-call scores should decide (issue #4).

## Assumptions to check against real calls

- About 4 AI turns a minute, 2,500 input tokens per turn (prompt plus history), 60 output tokens. Prompt caching would cut the LLM cost further.
- The AI speaks half the call (see `research/voices.md`).
- Cloud hosting for the self-hosted options is left out, as it depends on your own account and credits.
- Free minutes, number rental (about $2.50 a month for a UK mobile number on Twilio) and Twilio media stream fees are left out.

## Prices used

| Item | Price |
|------|-------|
| Twilio Programmable Voice, outbound UK | $0.0158 landline, $0.0305 mobile a minute |
| Twilio Elastic SIP Trunking, outbound UK | $0.0118 landline, $0.0265 mobile a minute; numbers $1.15 local, $2.50 mobile a month |
| Vapi | $0.05 a minute platform fee, providers at cost, $10 free credit, numbers $2 a month |
| LiveKit Cloud | Build free (1,000 agent min, 1,000 SIP min); Ship $50 a month then $0.01 agent min and $0.004 SIP min |
| Pipecat Cloud | agent-1x $0.01 a minute; Twilio dial-out billed by Twilio; Daily PSTN $0.018 a minute |
| Claude Haiku 4.5 | $1 input, $5 output per million tokens |
| Claude Haiku 5.5 | $0.10 input, $0.50 output per million tokens (prompts up to 100K) |
| Gemini 3 Flash | $0.50 input, $3 output per million tokens (LiveKit Inference rate) |

Telnyx does not publish UK rates on its Voice API page, so it is not in the table yet. Worth a check in issue #6.

## Sources

- [Twilio Voice pricing, United Kingdom](https://www.twilio.com/en-us/voice/pricing/gb)
- [Twilio Elastic SIP Trunking pricing, United Kingdom](https://twilio.com/en-us/sip-trunking/pricing/gb)
- [Vapi pricing](https://docs.vapi.ai/pricing)
- [LiveKit pricing](https://livekit.com/pricing)
- [Pipecat Cloud pricing](https://www.daily.co/pricing/pipecat-cloud)
- [Claude Haiku 4.5 announcement](https://www.anthropic.com/news/claude-haiku-4-5)
- [Claude Haiku](https://anthropic.com/claude/haiku)
- [Telnyx Voice API pricing](https://telnyx.com/pricing/voice-api)
