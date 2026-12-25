# Two open-source call centres, tried side by side

Checked 25 Dec 2026. We ran both with pretend phone lines, then built the best parts into one app, `callcentre/`. No real calls were made.

| | [Dograh](https://github.com/dograh-hq/dograh) | [AI Native Call Center](https://github.com/rasonyang/ai-native-callcenter) |
|---|---|---|
| Version tried | 1.55.0, commit `348ca64` | commit `6a85ba0` |
| Built with | Python, Next.js, PostgreSQL, Redis, MinIO | Go, PostgreSQL, FreeSWITCH |
| Licence | BSD 2-Clause | Apache 2.0 |
| Best at | Building and trying a call flow | Dialling a list without mistakes |

## What we saw

**Dograh.** All five containers ran with a fake model and a fake phone line. The flow editor, test chat, CSV campaigns, duplicate checks, and limits on calls at once and per second all worked. In our run it dialled with no calling hours set, no consent check and no do-not-call check, and it dialled UK numbers written as 07... exactly as typed.

**AI Native Call Center.** Its own campaign test passed in 85 seconds: a US and a Chinese campaign, 29 attempts each. Numbers on the do-not-call list were never dialled. Flows are written as files, not drawn on a screen. It needs a FreeSWITCH phone server.

**Not tested:** a spoken conversation, a real phone line or a paid provider on either one, or AI Native Call Center's agent desktop.

## What went into our app

| Feature | From | In our app |
|---------|------|------------|
| Call flows with steps, arrows and endings | Dograh | Flow editor, with a do-not-call ending that is always there |
| Test chat before calling | Dograh | Test chat beside the editor |
| Lead list from CSV, details in the script | Dograh | Same, with UK numbers tidied and every bad row explained |
| Two versions of a flow compared | Dograh | Same, with bookings per version |
| Do-not-call checked right before each dial | AI Native Call Center | One gate that every call passes through |
| Never dial twice after a crash | AI Native Call Center | The attempt is saved first. Lost calls are looked up or shown to a person |
| Retries by type of failure, automatic pause | AI Native Call Center | Same idea, with our own waits and limits |
| Follow-ups for people to pick up | AI Native Call Center | Follow-ups page |
| Consent for each business, UK hours, AI disclosure | Ours | Required for every real call |

We did not join the two codebases. One is Python and one is Go, and each brings its own database and servers. Our app runs as one Python process with one SQLite file.

## Consent for AI calls in the UK

From the ICO's [guide to telephone marketing](https://ico.org.uk/for-organisations/direct-marketing-and-privacy-and-electronic-communications/guide-to-pecr/electronic-and-telephone-marketing/telephone-marketing/) (page dated 19 Nov 2024, read 25 Dec 2026). This is not legal advice.

- Automated marketing calls need the person's **specific consent to automated calls from you**. Consent to marketing in general, or to live calls, is not enough. The rule is the same for businesses.
- They must say who is calling and give a contact address or freephone number.
- You must show your number.
- Live calls must be checked against TPS and CTPS, and your own do-not-call list.

The guide describes automated calls as ones that play a recorded message. It does not say how it treats an AI that holds a conversation. The app takes the strict reading and treats AI calls as automated. In October 2026 the ICO wrote about "automated and AI-enabled marketing calls" when reporting [a five-year high in complaints](https://ico.org.uk/about-the-ico/media-centre/news-and-blogs/2026/10/complaints-about-automated-nuisance-calls-hit-five-year-high). Get proper advice before a campaign.
