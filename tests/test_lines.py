import io
import json
import socket
import threading
import urllib.error
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from callcentre import flows
from callcentre.dialler import DEFAULT_SETTINGS, Dialler
from callcentre.lines import NotPlaced, Unconfirmed, VapiLine, open_line, read_vapi_call, vapi_problems
from callcentre.store import Store, stamp
from engine import outbound
from engine.calls import UK

FLOW = next(f for f in flows.starters() if f.name == "Quote follow-up")
NOW = datetime(2026, 12, 15, 10, 0, tzinfo=UK)
ATTEMPT = {"id": 7, "number": "+447700900123", "started_at": stamp(NOW), "call_id": "call-1"}
DETAILS = {"first_name": "Amira", "service": "a new boiler"}


@pytest.fixture(autouse=True)
def keys(monkeypatch):
    for name in ("LLM_MODEL", "CALL_SCRIPT", "ALLOW_REAL_CALLS"):
        monkeypatch.delenv(name, raising=False)
    for name in ("ANTHROPIC_API_KEY", "ELEVENLABS_VOICE_ID", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID"):
        monkeypatch.setenv(name, "test-value")
    monkeypatch.setenv("LLM_PROVIDER", "claude")


def ended(reason, said=(), **data):
    messages = [{"role": "bot", "message": "Hi, I'm an AI assistant."}] + [{"role": "user", "message": s} for s in said]
    return {"id": "call-1", "status": "ended", "endedReason": reason, "endedAt": "2026-12-15T10:02:00Z", "cost": 0.2,
            "artifact": {"messages": messages}, "analysis": {"structuredData": data} if data else {}}


@pytest.mark.parametrize("call, outcome, result", [
    (ended("customer-ended-call", ["Yes, Tuesday"], result="booked"), "answered", "booked"),
    (ended("customer-ended-call", ["No thanks, not interested"]), "answered", "not_interested"),
    (ended("customer-ended-call"), "answered", "done"),
    (ended("voicemail"), "voicemail", None),
    (ended("assistant-ended-call", ["Leave a message after the tone"], machine=True), "voicemail", None),
    (ended("customer-did-not-answer"), "no_answer", None),
    (ended("customer-busy"), "busy", None),
    (ended("twilio-failed-to-connect-call"), "line_problem", None),
    (ended("silence-timed-out"), "unclear", None),
    (ended("something-new"), "unclear", None),
])
def test_vapi_calls_are_read(call, outcome, result):
    got = read_vapi_call(call)
    assert (got.outcome, got.result) == (outcome, result)


@pytest.mark.parametrize("call", [
    ended("customer-ended-call", ["Don't call me again"], result="not_interested", opted_out=False),
    ended("customer-ended-call", ["I'd rather you left me alone for good"], result="not_interested", opted_out=True),
])
def test_either_sign_of_an_opt_out_counts(call):
    got = read_vapi_call(call)
    assert got.opted_out and got.result == "opted_out"


def test_an_ai_failure_is_not_blamed_on_the_phone_line():
    got = read_vapi_call(ended("call.in-progress.error-providerfault-anthropic-llm-failed"))
    assert got.ai_failed and got.outcome == "unclear"


def test_no_structured_data_does_not_break_reading():
    call = ended("customer-ended-call", ["Yes"])
    call["analysis"] = {"structuredData": "oops"}
    assert read_vapi_call(call).outcome == "answered"


def failing(error):
    def opener(request, timeout):
        raise error
    return opener


def http_error(code, body=""):
    return urllib.error.HTTPError("https://api.vapi.ai/call", code, "error", {}, io.BytesIO(body.encode()))


@pytest.mark.parametrize("error, kind", [
    (http_error(401), "setup"), (http_error(402), "setup"), (http_error(429), "line"),
    (http_error(400, "customer.number must be a valid phone number"), "number"), (http_error(400, "bad voice"), "setup"),
    (urllib.error.URLError(ConnectionRefusedError()), "line"), (urllib.error.URLError(socket.gaierror()), "line"),
])
def test_calls_that_were_definitely_not_placed(error, kind):
    with pytest.raises(NotPlaced) as e:
        VapiLine("k", "pn", failing(error)).place(ATTEMPT, FLOW, DETAILS)
    assert e.value.kind == kind


@pytest.mark.parametrize("error", [http_error(500), TimeoutError(), ConnectionResetError(), urllib.error.URLError(TimeoutError())])
def test_calls_that_might_have_been_placed(error):
    with pytest.raises(Unconfirmed):
        VapiLine("k", "pn", failing(error)).place(ATTEMPT, FLOW, DETAILS)


def test_the_write_up_is_given_time_to_arrive():
    call = ended("customer-ended-call", ["Yes"])
    line = VapiLine("k", "pn", lambda request, timeout: io.BytesIO(json.dumps(call).encode()))
    ended_at = datetime.fromisoformat("2026-12-15T10:02:00+00:00")
    assert line.check(ATTEMPT, FLOW, DETAILS, ended_at + timedelta(seconds=5)) is None
    assert line.check(ATTEMPT, FLOW, DETAILS, ended_at + timedelta(seconds=95)).outcome == "answered"


def test_real_calls_are_off_until_switched_on(monkeypatch):
    with pytest.raises(ValueError, match="ALLOW_REAL_CALLS"):
        open_line("vapi")
    monkeypatch.setenv("ALLOW_REAL_CALLS", "yes")
    assert vapi_problems() == []
    monkeypatch.delenv("VAPI_API_KEY")
    assert "VAPI_API_KEY" in vapi_problems()[0]


class PretendVapi(BaseHTTPRequestHandler):
    """Just enough of Vapi's API to run a campaign over real HTTP."""
    calls: dict = {}
    lose_reply = False

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        call_id = f"call-{len(self.calls) + 1}"
        said = "Please don't call me again" if body["customer"]["number"].endswith("124") else "Yes, Tuesday at ten"
        done = ended("customer-ended-call", [said], result="booked", opted_out=False, machine=False,
                     interest="high", when="Tuesday at ten", summary="Wants a visit.")
        self.calls[call_id] = {**done, "id": call_id, "name": body["name"], "sent": body}
        if type(self).lose_reply:
            type(self).lose_reply = False
            self.connection.close()
            return
        self.reply({"id": call_id, "status": "queued"})

    def do_GET(self):
        path = self.path.partition("?")[0]
        self.reply(list(self.calls.values()) if path == "/call" else self.calls[path.rpartition("/")[2]])

    def reply(self, data):
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_a_real_campaign_against_a_pretend_vapi(monkeypatch):
    monkeypatch.setenv("ALLOW_REAL_CALLS", "yes")
    PretendVapi.calls, PretendVapi.lose_reply = {}, True
    server = HTTPServer(("127.0.0.1", 0), PretendVapi)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(outbound, "VAPI_URL", f"http://127.0.0.1:{server.server_port}")
    try:
        store = Store(":memory:")
        business = store.add("businesses", name="Northgate", created_at=stamp(NOW))
        spec = {**FLOW.to_dict(), "contact": "0800 000 0000"}
        campaign = store.add("campaigns", business_id=business, name="Test", line="vapi", created_at=stamp(NOW),
                             versions=[{"share": 100, "spec": spec}], settings=DEFAULT_SETTINGS)
        for number in ("+447700900123", "+447700900124", "+447700900125"):
            store.add("contacts", campaign_id=campaign, number=number, details=DETAILS, next_at=stamp(NOW))
        store.add_consents(business, {"+447700900123": "Said yes", "+447700900124": "Said yes"})
        dialler = Dialler(store)
        dialler.start(campaign, NOW)
        for second in range(0, 300, 10):
            dialler.tick(NOW + timedelta(seconds=second))
    finally:
        server.shutdown()
        server.server_close()

    # The first reply was lost, but that call was found again, not placed twice.
    sent = [c["sent"]["customer"]["number"] for c in PretendVapi.calls.values()]
    assert sent == ["+447700900123", "+447700900124"]
    states = [c["state"] for c in store.all("SELECT state FROM contacts ORDER BY id")]
    assert states == ["done", "do_not_call", "blocked"]
    assert store.one("SELECT when_text FROM attempts WHERE result = 'booked'")["when_text"] == "Tuesday at ten"
    assert store.do_not_call("+447700900124")

    assistant = PretendVapi.calls["call-1"]["sent"]["assistant"]
    assert assistant["firstMessage"].startswith("Hi Amira, this is Oliver, an AI assistant calling from Northgate Heating")
    assert "[check]" in assistant["model"]["messages"][0]["content"]
    hang_up = assistant["model"]["tools"][0]
    assert hang_up["type"] == "endCall"
    assert "0800 000 0000" in hang_up["messages"][0]["content"]
