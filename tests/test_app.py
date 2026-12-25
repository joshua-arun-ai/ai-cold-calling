import base64

import pytest
from fastapi.testclient import TestClient

from callcentre.app import create_app
from callcentre.dialler import Dialler
from callcentre.store import Store


class Office:
    def __init__(self, password="", host="localhost"):
        self.store = Store(":memory:")
        self.dialler = Dialler(self.store)
        self.web = TestClient(create_app(self.store, self.dialler, run_worker=False, password=password),
                              base_url=f"http://{host}")

    def set_up(self):
        setup = self.web.get("/api/setup").json()
        self.business = self.web.post("/api/businesses", json={"name": "Northgate Heating"}).json()["id"]
        self.spec = setup["starters"][0]
        self.flow = self.web.post(f"/api/businesses/{self.business}/flows", json={"spec": self.spec}).json()["id"]
        self.leads = setup["sample_leads"]
        return self

    def campaign(self, line="practice", leads=None, **more):
        return self.web.post("/api/campaigns", json={
            "business_id": self.business, "name": "January", "line": line,
            "versions": [{"flow_id": self.flow, "share": 100}], "leads": self.leads if leads is None else leads,
            "settings": {"at_once": 3}, **more})


@pytest.fixture
def office(monkeypatch):
    for name in ("ALLOW_REAL_CALLS", "ANTHROPIC_API_KEY", "GOOGLE_API_KEY", "LLM_PROVIDER", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    return Office().set_up()


def test_a_practice_campaign_from_start_to_export(office):
    from datetime import datetime, timedelta, timezone

    made = office.campaign().json()
    assert (made["leads"], made["problem_count"]) == (12, 0)
    path = f"/api/campaigns/{made['id']}"
    before = office.web.get(path).json()["before"]
    assert (before["to_call"], before["no_consent"], before["cost_usd"]) == (11, 1, 0)
    assert office.web.post(f"{path}/start", json={}).status_code == 200
    now = datetime.now(timezone.utc)
    for second in range(120):
        office.dialler.tick(now + timedelta(seconds=second))
    shown = office.web.get(path).json()
    assert shown["campaign"]["status"] == "finished"
    assert shown["counts"] == {"done": 7, "do_not_call": 1, "exhausted": 3, "blocked": 1}
    assert all("*" in c["number"] for c in shown["contacts"])
    export = office.web.get(f"{path}/export.csv").text
    assert "Appointment booked" in export and "+447700900101" in export

    follow_ups = office.web.get(f"/api/businesses/{office.business}/follow-ups").json()
    assert len(follow_ups) == 4
    take = f"/api/follow-ups/{follow_ups[0]['id']}"
    assert office.web.post(take, json={"status": "claimed", "owner": "Sam"}).status_code == 200
    assert office.web.post(take, json={"status": "claimed", "owner": "Alex"}).status_code == 422
    call = office.web.get(f"/api/attempts/{follow_ups[0]['attempt_id']}").json()
    assert call["transcript"] and "*" in call["number"]


def test_spreadsheet_formulas_are_defused(office):
    made = office.campaign(leads='phone,service,consent\n07700900123,"=HYPERLINK(1)",Yes 1 Dec').json()
    assert "'=HYPERLINK(1)" in office.web.get(f"/api/campaigns/{made['id']}/export.csv").text


def test_real_calls_need_setup_a_contact_and_a_clear_yes(office, monkeypatch):
    path = f"/api/campaigns/{office.campaign('vapi').json()['id']}/start"
    refused = office.web.post(path, json={"real_calls": True})
    assert refused.status_code == 422 and "ALLOW_REAL_CALLS" in refused.json()["detail"]
    for name in ("ANTHROPIC_API_KEY", "ELEVENLABS_VOICE_ID", "VAPI_API_KEY", "VAPI_PHONE_NUMBER_ID"):
        monkeypatch.setenv(name, "test-value")
    monkeypatch.setenv("ALLOW_REAL_CALLS", "yes")
    assert "contact address" in office.web.post(path, json={"real_calls": True}).json()["detail"]
    office.web.put(f"/api/flows/{office.flow}", json={"spec": {**office.spec, "contact": "0800 000 0000"}})
    path = f"/api/campaigns/{office.campaign('vapi').json()['id']}/start"
    assert "Confirm" in office.web.post(path, json={}).json()["detail"]


def test_a_campaign_keeps_the_flow_it_was_made_with(office):
    made = office.campaign().json()["id"]
    office.web.delete(f"/api/flows/{office.flow}")
    assert office.web.get(f"/api/campaigns/{made}").json()["versions"][0]["name"] == "Quote follow-up"


def test_flows_cannot_be_borrowed_from_another_business(office):
    other = office.web.post("/api/businesses", json={"name": "Other"}).json()["id"]
    assert office.campaign(business_id=other).status_code == 422


def test_flow_problems_are_listed(office):
    refused = office.web.post(f"/api/businesses/{office.business}/flows", json={"spec": {"name": "x"}})
    assert refused.status_code == 422
    assert len(refused.json()["problems"]) > 3


def test_a_test_chat(office):
    values = {"service": "a new boiler"}
    first = office.web.post("/api/chat", json={"spec": office.spec, "values": values}).json()
    history = [{"role": "assistant", "text": first["text"]}, {"role": "user", "text": "Don't call me again"}]
    last = office.web.post("/api/chat", json={"spec": office.spec, "values": values, "step": first["step"], "history": history})
    assert last.json()["result"] == "opted_out"
    assert office.web.get("/api/do-not-call").json()["count"] == 0  # a rehearsal, so nothing is saved


def test_do_not_call_and_consent_lists(office):
    body = {"numbers": "07700 900123\n07700 900124\nrubbish", "source": "TPS check"}
    assert office.web.post("/api/do-not-call", json=body).json() == {"added": 2, "found": 2, "skipped": 1}
    assert office.web.post("/api/do-not-call", json=body).json()["added"] == 0
    office.web.delete("/api/do-not-call/+447700900123")
    assert office.web.get("/api/do-not-call").json()["count"] == 1
    added = office.web.post("/api/consents", json={**body, "business_id": office.business})
    assert added.json()["added"] == 2


def test_the_page_and_its_files_are_served(office):
    page = office.web.get("/")
    assert "script-src 'self'" in page.headers["content-security-policy"]
    for name in ("app.js", "style.css"):
        assert f"/static/{name}" in page.text
        assert office.web.get(f"/static/{name}").status_code == 200


def test_other_websites_are_kept_out(office):
    assert Office(host="evil.example").web.get("/api/setup").status_code == 403
    body = {"name": "Sneaky"}
    send = office.web.post
    assert send("/api/businesses", json=body, headers={"Origin": "https://evil.example"}).status_code == 403
    assert send("/api/businesses", json=body, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert send("/api/businesses", content='{"name": "Sneaky"}', headers={"Content-Type": "text/plain"}).status_code == 415
    assert send("/api/businesses", json=body, headers={"Origin": "http://localhost"}).status_code == 201


def test_password_is_asked_for_when_set():
    office = Office(password="long secret", host="calls.example")
    assert office.web.get("/api/setup").status_code == 401
    for given, code in (("wrong", 401), ("long secret", 200)):
        header = "Basic " + base64.b64encode(f"me:{given}".encode()).decode()
        assert office.web.get("/api/setup", headers={"Authorization": header}).status_code == code


def test_it_will_not_listen_to_other_computers_without_a_password(monkeypatch):
    import callcentre.__main__ as cli
    monkeypatch.setattr(cli, "load_dotenv", lambda: None)
    monkeypatch.delenv("CALLCENTRE_PASSWORD", raising=False)
    with pytest.raises(SystemExit, match="CALLCENTRE_PASSWORD"):
        cli.main(["--host", "0.0.0.0"])
