# Cloud hosting on Google Cloud Run

Checked 25 December 2026. List prices in US dollars.

## Why Cloud Run

- Jobs run one task and stop, which fits a single outbound call through Vapi: nothing is paid for between calls.
- Services scale to zero and serve HTTPS and WebSockets, which fits a self-hosted Pipecat bot taking phone audio over WebSockets.
- Keys can come straight from Secret Manager as environment variables with `--set-secrets NAME=SECRET:VERSION`. The job's service account needs the Secret Manager Secret Accessor role. Google recommends pinning a version number for environment-variable secrets. `latest` is read when the instance starts. Source: [Configure secrets for jobs](https://docs.cloud.google.com/run/docs/configuring/jobs/secrets?hl=en).

## Prices

London (`europe-west2`) is a Tier 2 region. The free allowance is worked out at Tier 1 prices.

| Item | Price | Free each month |
|------|-------|-----------------|
| Jobs, CPU | $0.000018 per vCPU-second | 240,000 vCPU-seconds |
| Jobs, memory | $0.000002 per GiB-second | 450,000 GiB-seconds |
| Services (request-based), CPU while handling requests | $0.000024 per vCPU-second | 180,000 vCPU-seconds |
| Services (request-based), memory | $0.0000025 per GiB-second | 360,000 GiB-seconds |
| Services, requests | $0.40 per million | 2 million |
| Secret Manager, active secret version | about $0.06 a month | 6 versions |
| Secret Manager, access | $0.03 per 10,000 | 10,000 |

Sources: [Cloud Run pricing](https://cloud.google.com/run/pricing), [Secret Manager pricing](https://cloud.google.com/secret-manager/pricing).

### What a test call costs to host

A 5 minute call through the `outbound` job (1 vCPU, 512 MiB, about 6 minutes including start-up) uses about 360 vCPU-seconds and 180 GiB-seconds, so roughly $0.007 at list price, and nothing while inside the free allowance. That is about 660 such calls a month free on CPU alone. Hosting is a rounding error next to the call itself (about $0.06 to $0.12 a minute, see [costs.md](costs.md)).

Secrets: the outbound target needs three (model key, Vapi key, consent list). With the Pipecat keys as well it is five or six, still inside the free six versions as long as old versions are destroyed after a key is changed.

## Limits that matter

- **No inbound UDP.** Cloud Run accepts HTTP(S), WebSockets and gRPC only. Browser WebRTC from a Cloud Run service needs a TURN server to relay the audio, for example [Cloudflare TURN](https://developers.cloudflare.com/realtime/turn/). Phone audio over WebSocket media streams is not affected.
- **60 minute request limit.** A WebSocket call is one request, so the service is deployed with `--timeout 3600`.
- **Files do not last.** The container's disk is cleared after each run. Call records need a mounted Cloud Storage bucket or another store.

## Not tested yet

- A real deploy to a Google Cloud project (needs a project with billing).
- The Pipecat image on Cloud Run. The light outbound image was built and run locally: it reports settings without showing values, refuses calls outside UK hours, and runs as a non-root user that can write to `/app/calls`.
