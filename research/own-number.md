# Calling out from a mobile number we already have

Checked 25 Dec 2026, from published documentation. Nothing here has been tried on a real call.

## Result

Show the mobile as a **verified caller ID** on calls that travel through Twilio. Set-up: [docs/OWN_NUMBER.md](../docs/OWN_NUMBER.md).

| Route | Works with Vapi | Who gets call-backs | Verdict |
|-------|-----------------|---------------------|---------|
| Verified caller ID over a Twilio SIP trunk | Yes, documented | The mobile | **Use this.** Free to set up and easy to undo |
| Move (port) the number to Twilio | Yes, as a normal Twilio number | Twilio, so the AI could answer | Only if the AI should answer call-backs. The SIM stops working, and it is hard to undo |
| Call through the handset and its SIM | Not directly. Needs a gateway we would build | The mobile | No. The networks we checked restrict it |

## Verified caller ID

- Twilio lets a number from another network be shown on calls once a code sent to it is entered. Calls to that number still go to its own network. [1]
- New free trial accounts cannot use verified caller IDs, so the account must be upgraded. [2]
- Over a Twilio SIP trunk, the number shown must be a Twilio number on the account or a verified caller ID. Both Twilio [3] and Vapi [4] say so.
- Vapi's simpler "Import Twilio" form asks for a number you hold on Twilio [5], and its documentation does not say whether that form takes a verified caller ID. So we use the trunk.
- Price to UK mobiles is $0.0265 a minute, against $0.0305 for Twilio's normal voice service. [6]

## UK rules on the number shown

- The number must be in service, able to be rung back, and one the caller has authority to use. A number assigned to you qualifies. [7]
- From 15 July 2027, UK providers are expected to withhold UK mobile numbers on calls arriving from abroad unless verified. [8] Twilio and Vapi may carry the call outside the UK, and we have not found Twilio's plan for this.

## The handset

- Android keeps call audio away from normal apps. Only apps built into the phone can have it. [9]
- A Linux computer can pose as a Bluetooth headset and carry the audio, for example with Asterisk. It handles one call at a time for each phone and adapter. [10]
- The networks are the real obstacle. O2 rules out gateway devices for automated calls without written consent [11]. Vodafone bans them for automated calls [12]. EE needs written consent for a gateway [13]. giffgaff bans any automated use and any commercial use [14]. We did not check every network.

## Moving the number

Twilio accepts UK mobile numbers with a PAC code, in about 5 to 7 working days. [15] Afterwards the SIM no longer has the number.

## Sources

1. [Twilio: using a non-Twilio number as caller ID](https://help.twilio.com/articles/223179848-Using-a-non-Twilio-number-as-the-caller-ID-for-outgoing-calls)
2. [Twilio: adding a verified caller ID](https://help.twilio.com/articles/223180048-Adding-a-Verified-Phone-Number-or-Caller-ID-with-Twilio)
3. [Twilio: Elastic SIP Trunking](https://www.twilio.com/docs/sip-trunking)
4. [Vapi: Twilio](https://docs.vapi.ai/phone-systems/twilio) and [Twilio SIP integration](https://docs.vapi.ai/advanced/sip/twilio)
5. [Vapi: import a number from Twilio](https://docs.vapi.ai/phone-numbers/import-twilio)
6. [Twilio SIP trunking prices, UK](https://www.twilio.com/en-us/sip-trunking/pricing/gb)
7. [Ofcom CLI guidance](https://www.ofcom.org.uk/siteassets/resources/documents/consultations/category-2-6-weeks/232897-improving-accuracy-of-cli-data/associated-documents/cli-guidance.pdf?v=422482), paragraphs 4.10 and 5.5 to 5.7
8. [Ofcom statement, July 2026](https://www.ofcom.org.uk/siteassets/resources/documents/consultations/category-1-10-weeks/tackling-scam-calls-from-abroad/statement-tackling-scam-calls-from-abroad.pdf?v=422475)
9. [Android: sharing audio input](https://developer.android.com/media/platform/sharing-audio-input)
10. [Asterisk: mobile channel](https://docs.asterisk.org/Configuration/Channel-Drivers/Mobile-Channel/Mobile-Channel-Concepts)
11. [O2 fair usage policy](http://www.o2.co.uk/termsandconditions/mobile/o2-consumer-fair-usage-policy)
12. [Vodafone business acceptable use policy](https://www.vodafone.co.uk/cs/groups/public/documents/document/business-acceptable-use-080425.pdf)
13. [EE pay monthly terms](https://ee.co.uk/content/dam/help/terms-and-conditions/mobile/pay-monthly/network/ee-mobile-paym-network-terms-251126.pdf), 4.7.10
14. [giffgaff terms](https://www.giffgaff.com/terms), 3.5
15. [Twilio: UK porting](https://www.twilio.com/en-us/guidelines/gb/porting)
