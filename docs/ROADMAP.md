# Roadmap

Each stage is a GitHub milestone, and the issues under it are the steps.

## 1. Test AI on calls

- Shortlist open-source voice agent and telephony stacks, plus one hosted option. **Done**
- Choose British voices and speech models. **Done**, final voices chosen by ear
- Run the same script on Pipecat, LiveKit Agents and Vapi. **Done**
- Work out cost per minute for each. **Done**
- Score 20 test calls for latency, voice, interruptions and staying on script, then choose a stack. *In progress*

## 2. First working caller

- Connect a UK number to the chosen stack.
- Deploy the engine to the cloud.
- One command places a real outbound call and saves the transcript and outcome. **Code done**, waiting on a number

## 3. Campaign MVP

- Simple UI: load a lead list, set the script and goal, start a campaign. **Done** ([guide](CALL_CENTRE.md))
- Queue and dial a batch of calls. **Code done**, not yet tried on real calls
- Log outcome, transcript and booked appointments to a CRM (Notion first).

## 4. Compliant and scaled

- TPS and CTPS screening before every call. The do-not-call list takes pasted results, automatic lookups are still to do
- Valid caller ID on every number, abandoned-call limits respected.
- A written view on PECR consent for AI calls. First notes in [research](../research/call-centre-apps.md)
- Five or more numbers calling in parallel.
