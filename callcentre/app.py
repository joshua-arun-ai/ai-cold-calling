"""The web app: a small JSON API and one page of screens."""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from callcentre import flows, reports
from callcentre.brain import BrainError, configured_brain, next_turn, open_call
from callcentre.dialler import DEFAULT_SETTINGS, Dialler, Worker, check_settings
from callcentre.leads import read_leads, read_numbers
from callcentre.lines import PEOPLE, vapi_problems
from callcentre.rules import pick_variant
from callcentre.store import Store, stamp
from engine.calls import mask, normalise_uk_number

STATIC = Path(__file__).parent / "static"
SAMPLE_LEADS = Path(__file__).parent / "sample_leads.csv"
MAX_BODY = 8 * 1024 * 1024
LOCAL_NAMES = {"localhost", "127.0.0.1", "::1"}


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class NewBusiness(Body):
    name: str = Field(min_length=1, max_length=100)


class FlowSpec(Body):
    spec: dict


class ChatMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(max_length=2000)


class Chat(Body):
    spec: dict
    values: dict[str, str] = {}
    step: str | None = None
    history: list[ChatMessage] = Field(default=[], max_length=60)


class Version(Body):
    flow_id: int
    share: int = Field(ge=1, le=100)


class NewCampaign(Body):
    business_id: int
    name: str = Field(min_length=1, max_length=100)
    line: str = Field(pattern="^(practice|vapi)$")
    versions: list[Version] = Field(min_length=1, max_length=5)
    leads: str
    settings: dict = {}


class Start(Body):
    real_calls: bool = False


class Resolve(Body):
    rang: bool


class FollowUp(Body):
    status: str = Field(pattern="^(open|claimed|done)$")
    owner: str = Field(default="", max_length=80)


class Numbers(Body):
    numbers: str
    source: str = Field(min_length=3, max_length=200)


class Consent(Numbers):
    business_id: int


def create_app(store: Store | None = None, dialler: Dialler | None = None, run_worker: bool = True,
               password: str | None = None) -> FastAPI:
    store = store or Store.open()
    dialler = dialler or Dialler(store)
    password = password if password is not None else os.getenv("CALLCENTRE_PASSWORD", "")

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        worker = Worker(dialler) if run_worker else None
        if worker:
            worker.start()
        yield
        if worker:
            worker.stop()

    app = FastAPI(title="AI call centre", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        problem = _refuse(request, password)
        if problem:
            return problem
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = (
            "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self';"
            " form-action 'none'; frame-ancestors 'none'; base-uri 'none'")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(flows.FlowError)
    async def flow_error(_: Request, e: flows.FlowError):
        return JSONResponse({"detail": "This flow needs fixing", "problems": e.problems}, 422)

    @app.exception_handler(ValueError)
    async def value_error(_: Request, e: ValueError):
        return JSONResponse({"detail": str(e)}, 422)

    @app.exception_handler(BrainError)
    async def brain_error(_: Request, e: BrainError):
        return JSONResponse({"detail": str(e)}, 502)

    def find(table: str, row_id: int) -> dict:
        row = store.one(f"SELECT * FROM {table} WHERE id = ?", row_id)
        if not row:
            raise HTTPException(404, "Not found. It may have been removed")
        return row

    # --- Pages ---------------------------------------------------------------

    @app.get("/")
    def page():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/setup")
    def setup():
        brain = configured_brain()
        return {
            "businesses": store.all("SELECT * FROM businesses ORDER BY name"),
            "brain": {"label": brain.label, "is_model": brain.is_model},
            "real_calls_need": vapi_problems(),
            "starters": [f.to_dict() for f in flows.starters()],
            "results": flows.RESULTS, "triggers": flows.TRIGGERS,
            "default_settings": DEFAULT_SETTINGS, "practice_people": list(PEOPLE),
            "sample_leads": SAMPLE_LEADS.read_text(),
        }

    @app.post("/api/businesses", status_code=201)
    def add_business(body: NewBusiness):
        if store.value("SELECT 1 FROM businesses WHERE name = ?", body.name):
            raise ValueError("There is already a business with that name")
        return {"id": store.add("businesses", name=body.name, created_at=stamp())}

    # --- Flows ---------------------------------------------------------------

    @app.get("/api/businesses/{business_id}/flows")
    def list_flows(business_id: int):
        return store.all("SELECT * FROM flows WHERE business_id = ? ORDER BY name", business_id)

    @app.post("/api/flows/check")
    def check_flow(body: FlowSpec):
        flow = flows.parse(body.spec)
        return {"variables": sorted(flow.variables())}

    @app.post("/api/businesses/{business_id}/flows", status_code=201)
    def add_flow(business_id: int, body: FlowSpec):
        find("businesses", business_id)
        flow = flows.parse(body.spec)
        return {"id": store.add("flows", business_id=business_id, name=flow.name, spec=flow.to_dict(), updated_at=stamp())}

    @app.put("/api/flows/{flow_id}")
    def save_flow(flow_id: int, body: FlowSpec):
        find("flows", flow_id)
        flow = flows.parse(body.spec)
        store.run("UPDATE flows SET name = ?, spec = ?, updated_at = ? WHERE id = ?",
                  flow.name, json.dumps(flow.to_dict()), stamp(), flow_id)
        return {"id": flow_id}

    @app.delete("/api/flows/{flow_id}", status_code=204)
    def delete_flow(flow_id: int):
        store.run("DELETE FROM flows WHERE id = ?", flow_id)  # campaigns keep their own copy

    @app.post("/api/chat")
    def chat(body: Chat):
        """One turn of a test chat. The browser holds the conversation, nothing is saved."""
        flow = flows.parse(body.spec)
        values = {k.lower(): v for k, v in body.values.items()}
        if body.step is None:
            turn = open_call(flow, values)
        else:
            turn = next_turn(configured_brain(), flow, values, body.step, [m.model_dump() for m in body.history])
        return {"text": turn.text, "step": turn.step.id, "ended": turn.step.is_end, "result": turn.step.result}

    # --- Campaigns -----------------------------------------------------------

    @app.get("/api/businesses/{business_id}/campaigns")
    def list_campaigns(business_id: int):
        rows = store.all("SELECT id, name, line, status, pause_reason, created_at FROM campaigns WHERE business_id = ?"
                         " ORDER BY id DESC", business_id)
        return [{**r, "counts": reports.counts(store, r["id"]),
                 "booked": store.value("SELECT count(*) FROM attempts WHERE campaign_id = ? AND result = 'booked'", r["id"])}
                for r in rows]

    @app.post("/api/campaigns", status_code=201)
    def add_campaign(body: NewCampaign):
        find("businesses", body.business_id)
        settings = check_settings(body.settings)
        versions = []
        for v in body.versions:
            row = find("flows", v.flow_id)
            if row["business_id"] != body.business_id:
                raise ValueError("That flow belongs to another business")
            versions.append({"share": v.share, "spec": flows.parse(row["spec"]).to_dict()})
        leads, problems = read_leads(body.leads)
        if not leads:
            raise ValueError(f"None of the leads can be used. Row {problems[0]['row']}: {problems[0]['problem']}"
                             if problems else "The lead list has no rows")
        with store.together():
            now = stamp()
            campaign_id = store.add("campaigns", business_id=body.business_id, name=body.name, line=body.line,
                                    versions=versions, settings=settings, created_at=now)
            for lead in leads:
                store.add("contacts", campaign_id=campaign_id, number=lead.number, details=lead.details, next_at=now,
                          version=pick_variant(str(campaign_id), lead.number, [v["share"] for v in versions]))
            store.add_consents(body.business_id, {
                lead.number: f"{lead.consent} (lead list for {body.name})" for lead in leads if lead.consent})
            store.log(f"Campaign created with {len(leads)} leads", campaign_id)
        return {"id": campaign_id, "leads": len(leads), "problems": problems[:200], "problem_count": len(problems)}

    @app.get("/api/campaigns/{campaign_id}")
    def show_campaign(campaign_id: int):
        campaign = find("campaigns", campaign_id)
        contacts = store.all("SELECT id, number, details, version, state, reason, attempts, next_at FROM contacts"
                             " WHERE campaign_id = ? ORDER BY id LIMIT 2000", campaign_id)
        latest = {a["contact_id"]: a for a in store.all(
            "SELECT id, contact_id, status, outcome, result FROM attempts WHERE campaign_id = ? AND status != 'not_placed'"
            " ORDER BY id", campaign_id)}
        for c in contacts:
            attempt = latest.get(c["id"])
            c["number"] = mask(c["number"])
            c["attempt_id"] = attempt and attempt["id"]
            c["result"] = attempt and attempt["outcome"] == "answered" and attempt["result"] or None
            c["last"] = reports.label(attempt["outcome"], attempt["result"]) if attempt else ""
        problems = []
        if campaign["line"] == "vapi":
            problems = vapi_problems() + _contact_problems(campaign)
        return {
            "campaign": campaign, "counts": reports.counts(store, campaign_id), "contacts": contacts,
            "outcomes": reports.outcomes(store, campaign_id), "versions": reports.versions(store, campaign),
            "before": reports.before_you_start(store, campaign), "problems": problems,
            "log": store.all("SELECT at, message FROM log WHERE campaign_id = ? ORDER BY id DESC LIMIT 30", campaign_id),
        }

    def _contact_problems(campaign: dict) -> list[str]:
        return [f"The flow {v['spec']['name']!r} has no contact address or freephone number. Automated marketing calls must give one"
                for v in campaign["versions"] if v["spec"]["contact"] in ("", flows.PLACEHOLDER_CONTACT)]

    @app.post("/api/campaigns/{campaign_id}/start")
    def start_campaign(campaign_id: int, body: Start):
        campaign = find("campaigns", campaign_id)
        if campaign["line"] == "vapi":
            if problems := vapi_problems() + _contact_problems(campaign):
                raise ValueError("Real calls are not ready: " + ". ".join(problems))
            if not body.real_calls:
                raise ValueError("Confirm that this will call real people")
        dialler.start(campaign_id)
        return {"status": "running"}

    @app.post("/api/campaigns/{campaign_id}/pause")
    def pause_campaign(campaign_id: int):
        find("campaigns", campaign_id)
        dialler.pause(campaign_id, "Paused by you")
        return {"status": "paused"}

    @app.get("/api/campaigns/{campaign_id}/export.csv")
    def export_campaign(campaign_id: int):
        find("campaigns", campaign_id)
        return Response(reports.export(store, campaign_id), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="campaign-{campaign_id}.csv"'})

    @app.get("/api/attempts/{attempt_id}")
    def show_attempt(attempt_id: int):
        attempt = find("attempts", attempt_id)
        attempt["number"] = mask(attempt["number"])
        attempt["label"] = reports.label(attempt["outcome"], attempt["result"])
        attempt["details"] = store.one("SELECT details FROM contacts WHERE id = ?", attempt["contact_id"])["details"]
        return attempt

    @app.post("/api/attempts/{attempt_id}/resolve")
    def resolve_attempt(attempt_id: int, body: Resolve):
        dialler.resolve(attempt_id, body.rang)
        return {"ok": True}

    # --- Follow-ups ----------------------------------------------------------

    @app.get("/api/businesses/{business_id}/follow-ups")
    def list_follow_ups(business_id: int):
        return store.all(
            "SELECT f.*, a.number, a.when_text, a.summary, a.line, a.ended_at, c.details, k.name AS campaign"
            " FROM follow_ups f JOIN attempts a ON a.id = f.attempt_id JOIN contacts c ON c.id = a.contact_id"
            " JOIN campaigns k ON k.id = a.campaign_id WHERE k.business_id = ?"
            " ORDER BY f.status = 'done', f.id DESC LIMIT 500", business_id)

    @app.post("/api/follow-ups/{follow_up_id}")
    def update_follow_up(follow_up_id: int, body: FollowUp):
        find("follow_ups", follow_up_id)
        if body.status == "claimed" and not body.owner:
            raise ValueError("Say who is taking this")
        # Two people cannot both take the same follow-up.
        guard_sql = " AND (status = 'open' OR owner = ?)" if body.status == "claimed" else ""
        args = [body.status, body.owner, follow_up_id] + ([body.owner] if guard_sql else [])
        if not store.run("UPDATE follow_ups SET status = ?, owner = ? WHERE id = ?" + guard_sql, *args):
            raise ValueError("Someone else has already taken this")
        return {"ok": True}

    # --- Consent and do not call --------------------------------------------

    @app.get("/api/do-not-call")
    def list_do_not_call():
        return {"count": store.value("SELECT count(*) FROM do_not_call WHERE practice = 0"),
                "entries": store.all("SELECT * FROM do_not_call ORDER BY added_at DESC, number LIMIT 500")}

    @app.post("/api/do-not-call", status_code=201)
    def add_do_not_call(body: Numbers):
        numbers, skipped = read_numbers(body.numbers)
        if not numbers:
            raise ValueError("No UK phone numbers found")
        return {"added": store.add_do_not_call(numbers, body.source), "found": len(numbers), "skipped": skipped}

    @app.delete("/api/do-not-call/{number}", status_code=204)
    def remove_do_not_call(number: str, practice: bool = False):
        number = normalise_uk_number(number)
        if store.run("DELETE FROM do_not_call WHERE number = ? AND practice = ?", number, int(practice)):
            store.log(f"{mask(number)} removed from the do-not-call list")

    @app.get("/api/businesses/{business_id}/consents")
    def list_consents(business_id: int):
        return {"count": store.value("SELECT count(*) FROM consents WHERE business_id = ?", business_id),
                "entries": store.all("SELECT * FROM consents WHERE business_id = ? ORDER BY added_at DESC, number LIMIT 500",
                                     business_id)}

    @app.post("/api/consents", status_code=201)
    def add_consents(body: Consent):
        find("businesses", body.business_id)
        numbers, skipped = read_numbers(body.numbers)
        if not numbers:
            raise ValueError("No UK phone numbers found")
        added = store.add_consents(body.business_id, {n: body.source for n in numbers})
        return {"added": added, "found": len(numbers), "skipped": skipped}

    @app.delete("/api/businesses/{business_id}/consents/{number}", status_code=204)
    def remove_consent(business_id: int, number: str):
        store.run("DELETE FROM consents WHERE business_id = ? AND number = ?", business_id, normalise_uk_number(number))

    return app


def _refuse(request: Request, password: str) -> Response | None:
    """Keep other websites and strangers out. Returns a refusal, or None to let the request through."""
    host = request.headers.get("host", "")
    if password:
        if not _password_ok(request.headers.get("authorization", ""), password):
            return JSONResponse({"detail": "Password needed"}, 401, {"WWW-Authenticate": 'Basic realm="AI call centre"'})
    elif urlsplit(f"//{host}").hostname not in LOCAL_NAMES:
        # Without a password only this computer may connect. This also stops a website
        # pointing its own name at 127.0.0.1 to read your leads.
        return JSONResponse({"detail": "Open this at http://localhost, or set CALLCENTRE_PASSWORD"}, 403)
    if request.method not in ("GET", "HEAD"):
        origin = request.headers.get("origin")
        if (origin and urlsplit(origin).netloc != host) or request.headers.get("sec-fetch-site") in ("cross-site", "same-site"):
            return JSONResponse({"detail": "That request came from another website"}, 403)
        length = request.headers.get("content-length", "0")
        if request.headers.get("transfer-encoding") or not length.isdigit() or int(length) > MAX_BODY:
            return JSONResponse({"detail": "That is too big. The limit is 8 MB"}, 413)
        if int(length) and not request.headers.get("content-type", "").startswith("application/json"):
            return JSONResponse({"detail": "Send JSON"}, 415)
    return None


def _password_ok(header: str, password: str) -> bool:
    try:
        given = base64.b64decode(header.removeprefix("Basic "), validate=True).decode().partition(":")[2]
    except (binascii.Error, UnicodeDecodeError):
        return False
    return hmac.compare_digest(given.encode(), password.encode())
