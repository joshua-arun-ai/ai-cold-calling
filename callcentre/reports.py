"""Numbers and exports for a campaign."""
from __future__ import annotations

import csv
import io

from callcentre.flows import RESULTS
from callcentre.rules import OUTCOMES
from callcentre.store import Store
from engine.costs import campaign_cost

MINUTES_PER_CALL = 2


def counts(store: Store, campaign_id: int) -> dict[str, int]:
    return {r["state"]: r["n"] for r in store.all(
        "SELECT state, count(*) AS n FROM contacts WHERE campaign_id = ? GROUP BY state", campaign_id)}


def outcomes(store: Store, campaign_id: int) -> list[dict]:
    """How calls ended, with conversations split by result. Most common first."""
    rows = store.all(
        "SELECT outcome, result, count(*) AS n FROM attempts WHERE campaign_id = ? AND status = 'finished'"
        " GROUP BY outcome, CASE WHEN outcome = 'answered' THEN result END ORDER BY n DESC", campaign_id)
    return [{"label": label(r["outcome"], r["result"]), "result": r["result"] if r["outcome"] == "answered" else None,
             "count": r["n"]} for r in rows]


def label(outcome: str | None, result: str | None) -> str:
    if outcome == "answered":
        return RESULTS.get(result or "", "Unclear")
    return OUTCOMES.get(outcome or "", "")


def versions(store: Store, campaign: dict) -> list[dict]:
    """How each version of the flow is doing. The rate is out of people who picked up."""
    out = []
    for i, version in enumerate(campaign["versions"]):
        row = store.one(
            "SELECT count(*) AS calls, count(DISTINCT contact_id) AS people,"
            " count(DISTINCT CASE WHEN outcome = 'answered' THEN contact_id END) AS answered,"
            " count(DISTINCT CASE WHEN result = 'booked' THEN contact_id END) AS booked,"
            " count(DISTINCT CASE WHEN result = 'opted_out' THEN contact_id END) AS opted_out,"
            " coalesce(sum(cost_usd), 0) AS cost_usd"
            " FROM attempts WHERE campaign_id = ? AND version = ? AND status = 'finished'", campaign["id"], i)
        out.append({"name": version["spec"]["name"], "share": version["share"], **row,
                    "booked_rate": round(100 * row["booked"] / row["answered"]) if row["answered"] else None})
    return out


def before_you_start(store: Store, campaign: dict) -> dict:
    """What starting would do: who would be called, who would not and why, and the rough cost."""
    practice = int(campaign["line"] == "practice")
    who = store.one(
        "SELECT count(*) AS leads,"
        " coalesce(sum(d.number IS NOT NULL), 0) AS do_not_call,"
        " coalesce(sum(d.number IS NULL AND k.number IS NULL), 0) AS no_consent"
        " FROM contacts c LEFT JOIN (SELECT DISTINCT number FROM do_not_call WHERE practice <= ?) d ON d.number = c.number"
        " LEFT JOIN consents k ON k.number = c.number AND k.business_id = ?"
        " WHERE c.campaign_id = ? AND c.state IN ('waiting', 'blocked')",
        practice, campaign["business_id"], campaign["id"])
    who["to_call"] = who["leads"] - who["do_not_call"] - who["no_consent"]
    who["cost_usd"] = 0 if practice else campaign_cost("vapi", who["to_call"], MINUTES_PER_CALL)
    who["minutes_per_call"] = MINUTES_PER_CALL
    return who


def _safe(value) -> str:
    """Stop spreadsheets running a cell that starts like a formula. Phone numbers are left alone."""
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@", "\t", "\r")) and not text.lstrip("+-").isdigit():
        return "'" + text
    return text


def export(store: Store, campaign_id: int) -> str:
    contacts = store.all("SELECT * FROM contacts WHERE campaign_id = ? ORDER BY id", campaign_id)
    last = {a["contact_id"]: a for a in store.all(
        "SELECT * FROM attempts WHERE campaign_id = ? AND status = 'finished' ORDER BY id", campaign_id)}
    columns = list(dict.fromkeys(k for c in contacts for k in c["details"]))
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["number", *map(_safe, columns), "state", "why", "calls", "last_outcome", "when", "summary",
                     "last_call", "recording"])
    for c in contacts:
        a = last.get(c["id"], {})
        writer.writerow(map(_safe, [
            c["number"], *(c["details"].get(k, "") for k in columns), c["state"], c["reason"], c["attempts"],
            label(a.get("outcome"), a.get("result")), a.get("when_text"), a.get("summary"), a.get("started_at"),
            a.get("recording_url")]))
    return out.getvalue()
