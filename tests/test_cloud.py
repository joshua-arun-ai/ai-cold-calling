from pathlib import Path

import pytest

from engine.cloud import (
    SECRETS,
    TARGETS,
    check_project,
    deploy_commands,
    image_url,
    main,
    plain_settings,
    readiness,
    secret_commands,
    secret_name,
)

ROOT = Path(__file__).resolve().parent.parent
FAKE_KEY = "sk-test-not-a-real-key-123"
FAKE_NUMBERS = "+447700900123,+447700900456"

OUTBOUND_ENV = {
    "LLM_PROVIDER": "claude",
    "ANTHROPIC_API_KEY": FAKE_KEY,
    "VAPI_API_KEY": FAKE_KEY + "-vapi",
    "VAPI_PHONE_NUMBER_ID": "pn-1234",
    "CONSENTED_NUMBERS": FAKE_NUMBERS,
    "ELEVENLABS_VOICE_ID": "voice-abc",
    "CALL_SCRIPT": "restaurant_cafe",
}


def test_secret_names_follow_secret_manager_rules():
    assert secret_name("VAPI_API_KEY") == "vapi-api-key"


@pytest.mark.parametrize("bad", ["My-Project", "ab", "1project", "project-", "has_underscore"])
def test_bad_project_ids_are_refused(bad):
    with pytest.raises(ValueError):
        check_project(bad)


def test_readiness_reports_missing_without_values():
    env = dict(OUTBOUND_ENV, VAPI_API_KEY="")
    rows = dict(readiness(TARGETS["outbound"], env))
    assert rows["VAPI_API_KEY"] == "missing"
    assert rows["ANTHROPIC_API_KEY"] == "set"
    assert rows["CALLER_ID"] == "optional, not set"
    assert all(FAKE_KEY not in state for state in rows.values())


def test_model_key_follows_the_provider():
    env = dict(OUTBOUND_ENV, LLM_PROVIDER="gemini")
    rows = dict(readiness(TARGETS["outbound"], env))
    assert rows["GOOGLE_API_KEY"] == "missing"
    assert "ANTHROPIC_API_KEY" not in rows


def test_unknown_provider_is_refused():
    with pytest.raises(ValueError):
        readiness(TARGETS["outbound"], dict(OUTBOUND_ENV, LLM_PROVIDER="other"))


def test_consent_list_is_never_a_plain_setting():
    assert "CONSENTED_NUMBERS" in SECRETS
    plain = plain_settings(TARGETS["outbound"], OUTBOUND_ENV)
    assert "CONSENTED_NUMBERS" not in plain
    assert plain["VAPI_PHONE_NUMBER_ID"] == "pn-1234"


def test_deploy_commands_reference_secrets_and_never_contain_values():
    text = "\n".join(deploy_commands("acc-test-project", "europe-west2", TARGETS["outbound"], OUTBOUND_ENV))
    assert FAKE_KEY not in text
    assert "+447700900123" not in text
    assert "VAPI_API_KEY=vapi-api-key:latest" in text
    assert "CONSENTED_NUMBERS=consented-numbers:latest" in text
    assert "ANTHROPIC_API_KEY=anthropic-api-key:latest" in text
    assert "VAPI_PHONE_NUMBER_ID=pn-1234" in text
    assert "gcloud run jobs deploy outbound-call" in text
    assert "--max-retries 0" in text  # a failed job must never redial on its own


def test_outbound_job_runs_as_a_dry_run_unless_dial_is_added():
    commands = deploy_commands("acc-test-project", "europe-west2", TARGETS["outbound"], OUTBOUND_ENV)
    execute = next(c for c in commands if "jobs execute" in c)
    assert "engine.outbound" in execute
    assert "--dial" not in execute


def test_each_secret_gets_access_for_the_runner_account():
    commands = deploy_commands("acc-test-project", "europe-west2", TARGETS["outbound"], OUTBOUND_ENV)
    bindings = [c for c in commands if "add-iam-policy-binding" in c]
    assert len(bindings) == 3  # Anthropic, Vapi and the consent list
    assert all("roles/secretmanager.secretAccessor" in c for c in bindings)


def test_deploy_refuses_when_something_is_missing():
    with pytest.raises(ValueError, match="VAPI_PHONE_NUMBER_ID"):
        deploy_commands("acc-test-project", "europe-west2", TARGETS["outbound"], dict(OUTBOUND_ENV, VAPI_PHONE_NUMBER_ID=""))


def test_pipecat_service_listens_on_cloud_run_port():
    env = {"ANTHROPIC_API_KEY": FAKE_KEY, "DEEPGRAM_API_KEY": "d", "ELEVENLABS_API_KEY": "e", "ELEVENLABS_VOICE_ID": "v"}
    text = "\n".join(deploy_commands("acc-test-project", "europe-west2", TARGETS["pipecat"], env))
    assert "gcloud run deploy pipecat-bot" in text
    assert "--host,0.0.0.0,--port,8080" in text
    assert "--timeout 3600" in text
    assert "_EXTRAS=pipecat" in text
    assert image_url("acc-test-project", "europe-west2", TARGETS["pipecat"]).endswith("/engine-pipecat:latest")


def test_bucket_is_mounted_where_call_records_are_saved():
    text = "\n".join(deploy_commands("acc-test-project", "europe-west2", TARGETS["outbound"], OUTBOUND_ENV, "acc-calls"))
    assert "bucket=acc-calls" in text
    assert "mount-path=/app/calls" in text
    assert "roles/storage.objectUser" in text


def test_secret_commands_read_values_from_the_shell():
    text = "\n".join(secret_commands("acc-test-project", ["VAPI_API_KEY"]))
    assert 'printf %s "$VAPI_API_KEY"' in text
    assert "--data-file=-" in text
    with pytest.raises(ValueError):
        secret_commands("acc-test-project", ["VAPI_PHONE_NUMBER_ID"])


def test_check_command_prints_states_not_values(monkeypatch, capsys):
    monkeypatch.setattr("engine.cloud.load_dotenv", lambda: None)
    for name in ("LLM_PROVIDER", "ANTHROPIC_API_KEY", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID",
                 "CONSENTED_NUMBERS", "ELEVENLABS_VOICE_ID", "LLM_MODEL", "CALL_SCRIPT", "CALLER_ID"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", FAKE_KEY)
    main(["check", "--target", "outbound"])
    out = capsys.readouterr().out
    assert FAKE_KEY not in out
    assert "Missing for the outbound target" in out


def test_dockerfile_keeps_keys_out_of_the_image():
    dockerfile = (ROOT / "Dockerfile").read_text()
    ignored = (ROOT / ".dockerignore").read_text().splitlines()
    assert ".env" in ignored
    assert "USER engine" in dockerfile
    for name in SECRETS:
        assert name not in dockerfile
