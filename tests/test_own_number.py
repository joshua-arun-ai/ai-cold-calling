import io
import json
import urllib.error

import pytest

from engine import own_number

NUMBER = "+447700900123"
HOST = "my-trunk.pstn.dublin.twilio.com"


class PretendVapi:
    def __init__(self, numbers=(), refuse=None):
        self.numbers, self.refuse, self.sent = list(numbers), refuse, []

    def __call__(self, request, timeout):
        path = request.full_url.removeprefix("https://api.vapi.ai")
        if request.method == "GET":
            return io.BytesIO(json.dumps(self.numbers).encode())
        if path == self.refuse:
            raise urllib.error.HTTPError(request.full_url, 400, "bad", {}, io.BytesIO(b"number not allowed"))
        self.sent.append((path, json.loads(request.data)))
        return io.BytesIO(json.dumps({"id": f"id-of-{path.strip('/')}"}).encode())


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setattr(own_number, "load_dotenv", lambda: None)
    monkeypatch.setenv("CALLER_ID", "07700 900123")
    monkeypatch.setenv("TWILIO_TRUNK_HOST", HOST)
    monkeypatch.setenv("VAPI_API_KEY", "test-value")


def test_connecting_adds_the_trunk_then_the_number():
    vapi = PretendVapi()
    assert own_number.connect(NUMBER, own_number.trunk_payload(HOST), "k", opener=vapi) == "id-of-phone-number"
    (first, trunk), (second, number) = vapi.sent
    assert (first, second) == ("/credential", "/phone-number")
    assert trunk["gateways"] == [{"ip": HOST, "port": 5060, "inboundEnabled": False, "outboundEnabled": True}]
    assert (number["number"], number["credentialId"]) == (NUMBER, "id-of-credential")


def test_running_it_twice_adds_nothing():
    vapi = PretendVapi([{"id": "pn-1", "provider": "byo-phone-number", "number": NUMBER}])
    assert own_number.connect(NUMBER, own_number.trunk_payload(HOST), "k", opener=vapi) == "pn-1"
    assert vapi.sent == []


def test_a_trunk_already_in_vapi_can_be_reused():
    vapi = PretendVapi()
    own_number.connect(NUMBER, own_number.trunk_payload(HOST), "k", "cred-1", vapi)
    assert [(path, body["credentialId"]) for path, body in vapi.sent] == [("/phone-number", "cred-1")]


def test_a_failed_second_step_says_how_to_carry_on(capsys):
    with pytest.raises(urllib.error.HTTPError):
        own_number.connect(NUMBER, own_number.trunk_payload(HOST), "k", opener=PretendVapi(refuse="/phone-number"))
    assert "--credential id-of-credential" in capsys.readouterr().out


@pytest.mark.parametrize("host", ["", "example.com", "my-trunk.pstn.twilio.com.example.com", "https://my-trunk.pstn.twilio.com"])
def test_only_a_twilio_trunk_is_accepted(host):
    with pytest.raises(ValueError, match="TWILIO_TRUNK_HOST"):
        own_number.trunk_payload(host)


def test_dry_run_sends_nothing_and_hides_the_number(settings, monkeypatch, capsys):
    monkeypatch.setattr(own_number, "connect", lambda *a, **k: pytest.fail("sent something"))
    own_number.main([])
    out = capsys.readouterr().out
    assert "Dry run" in out and HOST in out
    assert "7700900123" not in out and "900123" not in out.replace(" ", "")


def test_connect_prints_the_setting_to_save(settings, monkeypatch, capsys):
    monkeypatch.setattr(own_number, "connect", lambda *a, **k: "pn-9")
    own_number.main(["--connect"])
    out = capsys.readouterr().out
    assert "VAPI_PHONE_NUMBER_ID=pn-9" in out and "900123" not in out
