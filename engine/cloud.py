"""Deploy the engine to Google Cloud Run, with keys kept in Secret Manager (issue #7).

Usage:
  python -m engine.cloud check   --target outbound       which settings are set, never shows values
  python -m engine.cloud secrets --project my-project    commands that copy your keys into Secret Manager
  python -m engine.cloud deploy  --project my-project --target outbound

This module only prints gcloud commands. It never runs them, never sends a key
anywhere, and never places a call. You read the commands, then run them yourself.

Two targets:
- outbound: a Cloud Run job that runs engine.outbound through Vapi. Nothing needs
  to stay running, so it costs nothing between calls.
- pipecat: a Cloud Run service running the Pipecat bot behind a public HTTPS address.

Full walk-through: docs/DEPLOY.md.
"""
from __future__ import annotations

import argparse
import os
import re
import shlex
from dataclasses import dataclass

from dotenv import load_dotenv

# Settings that must never sit in plain environment variables or in a command.
# Phone numbers on the consent list are personal data, so they count as secret too.
SECRETS = (
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "OPEN_WEIGHT_API_KEY",
    "DEEPGRAM_API_KEY",
    "ELEVENLABS_API_KEY",
    "VAPI_API_KEY",
    "CONSENTED_NUMBERS",
)
LLM_KEYS = {"claude": "ANTHROPIC_API_KEY", "gemini": "GOOGLE_API_KEY", "open_weight": "OPEN_WEIGHT_BASE_URL"}

DEFAULT_REGION = "europe-west2"  # London, closest to UK callers
REPOSITORY = "voice-agent-lab"
OUTBOUND_JOB = "outbound-call"
PIPECAT_SERVICE = "pipecat-bot"
MAX_REQUEST_SECONDS = 3600  # Cloud Run's longest request, so a call is never cut off early
CONTAINER_PORT = 8080  # Cloud Run's default port


@dataclass(frozen=True)
class Target:
    name: str
    extras: str  # pip extras baked into the image
    needs: tuple[str, ...]  # settings that must be set, besides the model key
    optional: tuple[str, ...] = ()


TARGETS = {
    "outbound": Target(
        "outbound",
        extras="",
        needs=("VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID", "CONSENTED_NUMBERS", "ELEVENLABS_VOICE_ID"),
        optional=("LLM_MODEL", "CALL_SCRIPT", "CALLER_ID"),
    ),
    "pipecat": Target(
        "pipecat",
        extras="pipecat",
        needs=("DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID"),
        optional=("LLM_MODEL", "CALL_SCRIPT"),
    ),
}


def secret_name(env_name: str) -> str:
    """VAPI_API_KEY -> vapi-api-key, the name the value is stored under in Secret Manager."""
    return env_name.lower().replace("_", "-")


def check_project(project: str) -> str:
    # Google's rule: 6 to 30 characters, lowercase letters, digits and hyphens, starting with a letter.
    if not re.fullmatch(r"[a-z][a-z0-9-]{4,28}[a-z0-9]", project):
        raise ValueError(f"{project!r} is not a valid Google Cloud project id")
    return project


def check_region(region: str) -> str:
    if not re.fullmatch(r"[a-z]+-[a-z]+\d+", region):
        raise ValueError(f"{region!r} is not a valid Cloud Run region")
    return region


def settings_for(target: Target, env: dict[str, str]) -> list[str]:
    """Every setting this target reads, in a stable order, given the chosen model provider."""
    provider = (env.get("LLM_PROVIDER") or "claude").strip().lower()
    if provider not in LLM_KEYS:
        raise ValueError(f"LLM_PROVIDER must be one of {tuple(LLM_KEYS)}, got {provider!r}")
    names = ["LLM_PROVIDER", LLM_KEYS[provider]]
    if provider == "open_weight":
        names.append("OPEN_WEIGHT_API_KEY")
    names += [n for n in (*target.needs, *target.optional) if n not in names]
    return names


def required_for(target: Target, env: dict[str, str]) -> set[str]:
    model_key = settings_for(target, env)[1]
    return {model_key, *target.needs}


def readiness(target: Target, env: dict[str, str]) -> list[tuple[str, str]]:
    """(setting, state) for each setting. State is set, missing or optional. Values are never returned."""
    required = required_for(target, env)
    rows = []
    for name in settings_for(target, env):
        if name == "LLM_PROVIDER":
            rows.append((name, f"set ({(env.get(name) or 'claude').strip().lower()})"))
        elif (env.get(name) or "").strip():
            rows.append((name, "set"))
        else:
            rows.append((name, "missing" if name in required else "optional, not set"))
    return rows


def present_secrets(target: Target, env: dict[str, str]) -> list[str]:
    return [n for n in settings_for(target, env) if n in SECRETS and (env.get(n) or "").strip()]


def plain_settings(target: Target, env: dict[str, str]) -> dict[str, str]:
    """Settings that are safe to pass as ordinary environment variables."""
    plain = {}
    for name in settings_for(target, env):
        value = (env.get(name) or "").strip()
        if name not in SECRETS and value:
            if "," in value:
                raise ValueError(f"{name} contains a comma, which gcloud cannot pass in --set-env-vars")
            plain[name] = value
    return plain


def image_url(project: str, region: str, target: Target) -> str:
    suffix = "-pipecat" if target.extras else ""
    return f"{region}-docker.pkg.dev/{project}/{REPOSITORY}/engine{suffix}:latest"


def _join(parts: list[str]) -> str:
    return " \\\n  ".join(parts)


def secret_commands(project: str, names: list[str]) -> list[str]:
    """Commands that read each key from your shell, so the value never appears in the command itself."""
    project = check_project(project)
    commands = [f"gcloud services enable secretmanager.googleapis.com --project {project}"]
    for name in names:
        if name not in SECRETS:
            raise ValueError(f"{name} is not a secret setting")
        commands.append(
            f'printf %s "${name}" | gcloud secrets create {secret_name(name)} --data-file=- --project {project}'
            f' \\\n  || printf %s "${name}" | gcloud secrets versions add {secret_name(name)} --data-file=- --project {project}'
        )
    return commands


def deploy_commands(project: str, region: str, target: Target, env: dict[str, str], bucket: str | None = None) -> list[str]:
    project, region = check_project(project), check_region(region)
    missing = [n for n, state in readiness(target, env) if state == "missing"]
    if missing:
        raise ValueError(f"Set these before deploying: {', '.join(missing)}")
    image = image_url(project, region, target)
    account = f"engine-runner@{project}.iam.gserviceaccount.com"
    secrets = present_secrets(target, env)
    plain = plain_settings(target, env)

    commands = [
        f"gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com --project {project}",
        _join([f"gcloud artifacts repositories create {REPOSITORY}", "--repository-format docker",
               f"--location {region}", f"--project {project}"]),
        _join(["gcloud iam service-accounts create engine-runner",
               '--display-name "Voice Agent Lab engine"', f"--project {project}"]),
    ]
    for name in secrets:
        commands.append(_join([f"gcloud secrets add-iam-policy-binding {secret_name(name)}",
                               f"--member serviceAccount:{account}",
                               "--role roles/secretmanager.secretAccessor", f"--project {project}"]))
    commands.append(_join(["gcloud builds submit", "--config deploy/cloudbuild.yaml",
                           f"--substitutions _IMAGE={image},_EXTRAS={target.extras or 'none'}",
                           f"--project {project}"]))

    flags = [f"--image {image}", f"--region {region}", f"--project {project}", f"--service-account {account}"]
    if secrets:
        flags.append("--set-secrets " + ",".join(f"{n}={secret_name(n)}:latest" for n in secrets))
    if plain:
        flags.append("--set-env-vars " + shlex.quote(",".join(f"{k}={v}" for k, v in plain.items())))
    if bucket:
        if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,61}[a-z0-9]", bucket):
            raise ValueError(f"{bucket!r} is not a valid bucket name")
        commands.insert(-1, _join([f"gcloud storage buckets add-iam-policy-binding gs://{bucket}",
                                   f"--member serviceAccount:{account}", "--role roles/storage.objectUser"]))
        flags += [f"--add-volume name=calls,type=cloud-storage,bucket={bucket}",
                  "--add-volume-mount volume=calls,mount-path=/app/calls"]

    if target.name == "outbound":
        commands.append(_join([f"gcloud run jobs deploy {OUTBOUND_JOB}", *flags,
                               "--max-retries 0", "--task-timeout 15m"]))
        # A dry run by default: the job only dials when --dial is added at run time.
        commands.append(_join([f"gcloud run jobs execute {OUTBOUND_JOB}", f"--region {region}", f"--project {project}",
                               "--args=-m,engine.outbound,--to,YOUR_NUMBER", "--wait"]))
    else:
        commands.append(_join([f"gcloud run deploy {PIPECAT_SERVICE}", *flags,
                               f"--args=-m,engine.stacks.pipecat_bot,--host,0.0.0.0,--port,{CONTAINER_PORT}",
                               f"--port {CONTAINER_PORT}", "--allow-unauthenticated",
                               f"--timeout {MAX_REQUEST_SECONDS}", "--min-instances 0", "--max-instances 2",
                               "--memory 2Gi", "--cpu 2"]))
    return commands


def _env() -> dict[str, str]:
    return dict(os.environ)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "secrets", "deploy"):
        p = sub.add_parser(name)
        p.add_argument("--target", choices=sorted(TARGETS), default="outbound")
        if name != "check":
            p.add_argument("--project", required=True, help="Google Cloud project id")
        if name == "deploy":
            p.add_argument("--region", default=DEFAULT_REGION)
            p.add_argument("--bucket", help="Cloud Storage bucket to keep call records in")
    args = parser.parse_args(argv)
    load_dotenv()
    env, target = _env(), TARGETS[args.target]

    if args.command == "check":
        rows = readiness(target, env)
        width = max(len(n) for n, _ in rows)
        for name, state in rows:
            print(f"{name.ljust(width)}  {state}")
        missing = [n for n, s in rows if s == "missing"]
        print(f"\nReady to deploy the {target.name} target." if not missing
              else f"\nMissing for the {target.name} target: {', '.join(missing)}")
        return

    if args.command == "secrets":
        names = present_secrets(target, env)
        if not names:
            raise SystemExit("No keys are set in .env for this target, so there is nothing to copy.")
        print("# Run these in a shell where your .env is loaded, for example: set -a; . ./.env; set +a")
        print("\n\n".join(secret_commands(args.project, names)))
        return

    print("# Run these one at a time. Creating something that already exists just prints an error you can ignore.")
    print("\n\n".join(deploy_commands(args.project, args.region, target, env, args.bucket)))


if __name__ == "__main__":
    main()
