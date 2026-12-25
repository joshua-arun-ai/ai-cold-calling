# The call centre app

Write a call flow, load a lead list, rehearse it, then run a campaign. It works for any number of businesses, B2B or B2C.

![A call flow with a test chat beside it](images/flow.png)

## Start it

```bash
pip install -e ".[app]"
python -m callcentre        # then open http://localhost:8400
```

No keys are needed to practise. Add a model key to `.env` and the test chat uses the same model as your phone calls. Without one it matches simple words.

## Run a practice campaign

1. **Add a business.** Consent and flows belong to a business. The do-not-call list covers all of them.
2. **Pick a starter flow and edit it.** Use `{{first_name|there}}` for a detail from the lead list, with a fallback. The first step must say it is an AI and who is calling.
3. **Try it in the test chat.** Play the person being called, including the awkward ones.
4. **Create a campaign.** Choose the flow, or two versions to compare, and use the sample leads.
5. **Start it.** Practice calls are acted out by made-up people. Nothing touches a phone.

![A finished practice campaign](images/campaign.png)

## Lead lists

A CSV with a `phone`, `number` or `mobile` column. Other columns fill in `{{names}}` in the flow. Put where and when each person agreed to AI calls in a `consent` column:

```csv
phone,first_name,service,consent
07700 900101,Amira,a new boiler,Ticked the AI calls box on the web form 1 Dec 2026
```

People with no consent stay in the campaign but are not called. You can add consent later under **Who we can call**.

## Make real calls

Real calls go through Vapi and are off until you set these in `.env`:

| Setting | What it is |
|---------|------------|
| `ALLOW_REAL_CALLS=yes` | The main switch |
| `VAPI_API_KEY`, `VAPI_PHONE_NUMBER_ID` | Your Vapi account and a number that can call out. To use a mobile you already have, see [OWN_NUMBER.md](OWN_NUMBER.md) |
| `ELEVENLABS_VOICE_ID` | The voice |
| `ANTHROPIC_API_KEY`, or another model | See [GETTING_STARTED.md](GETTING_STARTED.md) |

The flow also needs a contact address or freephone number, which the AI gives when it says goodbye. Start with your own phone.

Every real call passes these checks at the moment it is dialled:

- the number is not on the do-not-call list
- this business has a record that the person agreed to AI calls
- it is inside the campaign's days and hours, never before 8am or after 9pm UK time
- no other campaign called them in the last day
- the limits on calls at once, per minute and per day have room

Anyone who asks not to be called again goes on the do-not-call list straight after the call. A campaign pauses itself if the phone line or the AI keeps failing. If the app loses track of a call, it looks for it in Vapi and the campaign leaves that person alone until the call is found or someone has checked.

## Letting other people in

The app listens only to your own computer. To share it, set a long `CALLCENTRE_PASSWORD` and put it behind HTTPS, then run `python -m callcentre --host 0.0.0.0`. Without HTTPS the password and your leads can be read on the way.

Everything is kept in `data/callcentre.db`, which git ignores. It holds phone numbers and transcripts, so look after it. Set `CALLCENTRE_DB` to keep it somewhere else. Run one copy of the app at a time.

## What it does not do yet

- **It has not made a real call.** The Vapi connection is tested against a pretend Vapi only.
- Bookings are not put in a calendar or a CRM. They appear under Follow-ups for a person to confirm.
- It does not look numbers up on TPS or CTPS. Paste your screening results into the do-not-call list.
- On real calls the flow is a set of instructions to the model, so it can stray from the steps. The rules on this page do not depend on it.
- If someone hangs up first, they do not hear the contact details.
- One phone number for all campaigns, and no live transfer to a person.
