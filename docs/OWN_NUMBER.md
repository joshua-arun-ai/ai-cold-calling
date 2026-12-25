# Call out from your own mobile number

The person you call sees your mobile number. The number stays on its SIM and its network, and nothing is moved. When someone rings back, your mobile rings as normal.

This route follows the Twilio and Vapi documentation. **We have not made a real call with it yet.** Why we chose it: [research/own-number.md](../research/own-number.md).

## Before you start

- The mobile, switched on and in signal, to receive one code.
- A Twilio account that has been upgraded from the free trial.
- A Vapi account in the US region, which is the one this app talks to.

Keep the number out of chats, issues and commits. It belongs only in `.env`, Twilio and Vapi.

## 1. Set up Twilio

1. Add the mobile under [Verified Caller IDs](https://console.twilio.com/us1/develop/phone-numbers/manage/verified). Twilio sends a code to it, which you type in.
2. Create an [Elastic SIP trunk](https://www.twilio.com/docs/sip-trunking). Under Termination, pick a name. You get an address such as `my-trunk.pstn.twilio.com`. Use the Dublin one, `my-trunk.pstn.dublin.twilio.com`.
3. Still under Termination, add an IP access control list with Vapi's two addresses, `44.229.228.186` and `44.238.177.138`. Check them against [Vapi's guide](https://docs.vapi.ai/advanced/sip/twilio) first.
4. Under Voice geographic permissions, allow the United Kingdom.

You do not need to buy a Twilio number.

## 2. Connect it to Vapi

Put these in `.env`:

```
CALLER_ID=            # your mobile number
TWILIO_TRUNK_HOST=    # my-trunk.pstn.dublin.twilio.com
VAPI_API_KEY=
```

Then run:

```bash
python -m engine.own_number             # dry run: checks and prints what would be sent
python -m engine.own_number --connect   # adds the number to Vapi. Calls nobody
```

It prints a `VAPI_PHONE_NUMBER_ID` line to put in `.env`. The rest of the app then works as described in [CALL_CENTRE.md](CALL_CENTRE.md#make-real-calls).

## 3. Test it

Call a **different** phone from the one whose number you are showing. Check that the right number appears, then ring it back.

## Good to know

- **Someone has to answer call-backs.** They reach the mobile, not the AI. Set a voicemail greeting that says which business it is.
- Keep the SIM active. The number shown on a call has to be one that people can ring back.
- The calls do not use the SIM's minutes. Twilio charges for them.
- **From 15 July 2027** UK networks must hide UK mobile numbers on calls that enter the UK from abroad, unless the call is verified. Ask Twilio how it will handle this before relying on the number after that date. Marketing calls have to show a number.
- Showing your own number does not change the consent rules.
