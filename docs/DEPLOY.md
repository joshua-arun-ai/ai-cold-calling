# Deploying to Google Cloud

This puts the engine on [Cloud Run](https://cloud.google.com/run) in London (`europe-west2`), with every key kept in [Secret Manager](https://cloud.google.com/secret-manager). Nothing secret goes into the image, the command line or plain environment variables.

`python -m engine.cloud` prints the `gcloud` commands for you. It never runs them, never sends a key anywhere and never places a call.

## Two ways to run it

| Target | What runs | Good for | Cost when idle |
|--------|-----------|----------|----------------|
| `outbound` | A Cloud Run **job** that runs `engine.outbound` once and stops | Placing calls through Vapi | Nothing |
| `pipecat` | A Cloud Run **service** running the Pipecat bot | Hosting your own voice stack | Nothing with `--min-instances 0` |

Start with `outbound`. Vapi does the talking, so the job only has to start the call, wait for it to end and save the record.

## Before you start

- A Google Cloud project with billing turned on, and the [gcloud CLI](https://cloud.google.com/sdk/docs/install) signed in (`gcloud auth login`).
- Your `.env` filled in for the target. Check it:

```bash
python -m engine.cloud check --target outbound
```

Every line should say `set` or `optional`. Values are never printed.

## 1. Copy your keys into Secret Manager

```bash
set -a; . ./.env; set +a
python -m engine.cloud secrets --project YOUR_PROJECT --target outbound
```

Run the commands it prints. Each one reads the key from your shell (`printf %s "$VAPI_API_KEY" | gcloud secrets create ...`), so the key never appears in your shell history. The consent list (`CONSENTED_NUMBERS`) is stored as a secret too, because it holds phone numbers.

## 2. Build and deploy

```bash
python -m engine.cloud deploy --project YOUR_PROJECT --target outbound
```

This prints, in order:

1. Turn on Cloud Run, Artifact Registry and Cloud Build.
2. Create an image repository in London.
3. Create a service account, `engine-runner`, and give it read access to each secret it needs, and nothing else.
4. Build the image on Cloud Build from `Dockerfile` (`deploy/cloudbuild.yaml`).
5. Deploy the job with `--set-secrets`, so Cloud Run reads the keys from Secret Manager when the job starts.

The job is deployed with `--max-retries 0`, so a failed run never dials again on its own.

### Keep call records

Inside Cloud Run the `calls/` folder disappears when the job ends. To keep the saved transcripts, create a bucket in London and add `--bucket`:

```bash
gcloud storage buckets create gs://YOUR_BUCKET --location europe-west2 --project YOUR_PROJECT
python -m engine.cloud deploy --project YOUR_PROJECT --target outbound --bucket YOUR_BUCKET
```

The bucket is mounted where the engine saves records, and `engine-runner` is given write access to that bucket only. Vapi also keeps the transcript and recording in its dashboard.

## 3. Place a test call from the cloud

First a dry run. It checks the number is on your consent list and inside 8am to 9pm UK time, and prints the request without dialling:

```bash
gcloud run jobs execute outbound-call --region europe-west2 --project YOUR_PROJECT \
  --args=-m,engine.outbound,--to,YOUR_NUMBER --wait
```

Then the real call, only to a number that has agreed to it:

```bash
gcloud run jobs execute outbound-call --region europe-west2 --project YOUR_PROJECT \
  --args=-m,engine.outbound,--to,YOUR_NUMBER,--dial --wait
```

Read the result in the job's logs (`gcloud run jobs executions logs read` or the Cloud Run page in the console).

Running the job with no arguments prints which settings reached the container, which is a quick way to check the secrets are wired up.

## The Pipecat target

```bash
python -m engine.cloud check --target pipecat
python -m engine.cloud deploy --project YOUR_PROJECT --target pipecat
```

This builds the larger image with Pipecat included and deploys a public HTTPS service on port 8080, with the longest request time Cloud Run allows (60 minutes) so a call is never cut off.

One limit to know about: Cloud Run only accepts HTTP and WebSocket traffic, not the UDP that browser WebRTC normally uses. Phone audio over WebSockets (Twilio, Telnyx or Plivo media streams) works as it is. The browser test page needs a TURN server, passed with Pipecat's `--ice-servers` option. For browser tests, running the bot on your own machine is simpler.

## What it costs

For a handful of test calls, Cloud Run and Secret Manager fit inside Google's free monthly allowance. The call itself (number, speech, voice and model) is what costs money: see [research/costs.md](../research/costs.md). Hosting figures and sources: [research/cloud-hosting.md](../research/cloud-hosting.md).
