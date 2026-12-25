# Choosing a setup

The main choices, with what each costs and when it fits. Prices are list prices in US dollars, checked 20 to 24 December 2026. Sources are in [research/](../research).

## Stack

| Stack | Cost a minute to UK mobiles | Good | Catch |
|-------|-----------------------------|------|-------|
| LiveKit Agents | $0.061 self-hosted, $0.075 on LiveKit Cloud | Built-in turn detection. The free Build plan includes 1,000 agent and 1,000 SIP minutes a month | Bring your own SIP trunk |
| Pipecat | $0.065 self-hosted, $0.075 on Pipecat Cloud | Most flexible, swap any part | More to wire up yourself |
| Vapi | $0.115 | No hosting, numbers built in | Nearly double the cost, mostly platform fee |

Cost barely separates LiveKit and Pipecat, so score real calls before choosing (`python -m engine.scoring decide`).

## Phone line

| Option | Cost | Good | Catch |
|--------|------|------|-------|
| Twilio Elastic SIP trunk | $0.0265 a minute to mobiles, $0.0118 to landlines; numbers $1.15 local or $2.50 mobile a month | Cheapest priced, works with LiveKit | A little more setup |
| Twilio Programmable Voice | $0.0305 mobiles, $0.0158 landlines | Simplest with Pipecat | About half a cent a minute more |
| Vapi numbers | $2 a month | Zero setup | Only if you stay on Vapi; imported numbers needed for outbound |

## Voice

| Option | Speech cost a minute | Note |
|--------|----------------------|------|
| ElevenLabs Flash v2.5 | about $0.023 | Default. Large library of British voices |
| Cartesia Sonic | about $0.018 | Very fast, good with interruptions |
| Deepgram Aura-2 | about $0.018 | Same key as speech to text |
| Google Chirp 3 HD (en-GB) | about $0.018 | First 1M characters a month free |

Keep one voice fixed while comparing stacks, then try two or three on the winner and choose by ear.

## Brain

| Option | Note |
|--------|------|
| Claude Haiku 4.5 | Default, works on all three stacks, about 1.1c a minute |
| Claude Haiku 5.5 | Listed at a tenth of the price; Vapi's SDK does not list it yet |
| Gemini Flash | Good if you already run on Google Cloud |
| Open-weight model | Any OpenAI-compatible endpoint, most work to host |
