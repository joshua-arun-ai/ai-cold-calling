"""Everything the call centre remembers, in one SQLite file.

The file holds phone numbers and transcripts, so it lives in data/, which git
ignores. Set CALLCENTRE_DB to keep it somewhere else.
"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "callcentre.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS businesses (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS flows (
  id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id),
  name TEXT NOT NULL, spec TEXT NOT NULL, updated_at TEXT NOT NULL);
-- Consent is given to one business, so it does not carry over to another.
CREATE TABLE IF NOT EXISTS consents (
  business_id INTEGER NOT NULL REFERENCES businesses(id), number TEXT NOT NULL,
  evidence TEXT NOT NULL, added_at TEXT NOT NULL, PRIMARY KEY (business_id, number));
-- One list for every business and campaign. Practice opt-outs never block a real call.
CREATE TABLE IF NOT EXISTS do_not_call (
  number TEXT NOT NULL, practice INTEGER NOT NULL DEFAULT 0, source TEXT NOT NULL,
  note TEXT NOT NULL DEFAULT '', added_at TEXT NOT NULL, PRIMARY KEY (number, practice));
CREATE TABLE IF NOT EXISTS campaigns (
  id INTEGER PRIMARY KEY, business_id INTEGER NOT NULL REFERENCES businesses(id), name TEXT NOT NULL,
  line TEXT NOT NULL CHECK (line IN ('practice', 'vapi')),
  status TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'running', 'paused', 'finished')),
  pause_reason TEXT, versions TEXT NOT NULL, settings TEXT NOT NULL,
  created_at TEXT NOT NULL, resumed_at TEXT);
CREATE TABLE IF NOT EXISTS contacts (
  id INTEGER PRIMARY KEY, campaign_id INTEGER NOT NULL REFERENCES campaigns(id), number TEXT NOT NULL,
  details TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 0,
  state TEXT NOT NULL DEFAULT 'waiting'
    CHECK (state IN ('waiting', 'calling', 'check', 'done', 'exhausted', 'do_not_call', 'blocked')),
  reason TEXT, attempts INTEGER NOT NULL DEFAULT 0, line_retries INTEGER NOT NULL DEFAULT 0,
  next_at TEXT NOT NULL, UNIQUE (campaign_id, number));
CREATE INDEX IF NOT EXISTS contacts_due ON contacts (campaign_id, state, next_at);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY, campaign_id INTEGER NOT NULL REFERENCES campaigns(id),
  contact_id INTEGER NOT NULL REFERENCES contacts(id), number TEXT NOT NULL, line TEXT NOT NULL,
  version INTEGER NOT NULL,
  -- placing: about to ask the line. unconfirmed: asked, but we never heard if it dialled.
  status TEXT NOT NULL CHECK (status IN ('placing', 'unconfirmed', 'live', 'finished', 'not_placed')),
  call_id TEXT, started_at TEXT NOT NULL, ended_at TEXT, outcome TEXT, result TEXT, ai_failed INTEGER NOT NULL DEFAULT 0,
  ended_reason TEXT, transcript TEXT NOT NULL DEFAULT '[]', summary TEXT, interest TEXT, when_text TEXT,
  cost_usd REAL, recording_url TEXT);
CREATE INDEX IF NOT EXISTS attempts_open ON attempts (status);
CREATE INDEX IF NOT EXISTS attempts_number ON attempts (number, started_at);
CREATE INDEX IF NOT EXISTS attempts_campaign ON attempts (campaign_id, started_at);
CREATE TABLE IF NOT EXISTS follow_ups (
  id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL UNIQUE REFERENCES attempts(id), kind TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'claimed', 'done')),
  owner TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS log (
  id INTEGER PRIMARY KEY, campaign_id INTEGER, at TEXT NOT NULL, message TEXT NOT NULL);
"""


def stamp(moment: datetime | None = None) -> str:
    """UTC text that sorts in time order."""
    return (moment or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="milliseconds")


def _row(row: sqlite3.Row) -> dict:
    out = dict(row)
    for key in ("spec", "versions", "settings", "details", "transcript"):
        if key in out:
            out[key] = json.loads(out[key])
    return out


class Store:
    def __init__(self, path: Path | str):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            # Made before SQLite opens it, so its side files get the same private permissions.
            Path(path).touch(mode=0o600)
            os.chmod(path, 0o600)
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)

    @classmethod
    def open(cls) -> "Store":
        return cls(os.getenv("CALLCENTRE_DB") or DEFAULT_DB)

    def close(self) -> None:
        self._db.close()

    @contextmanager
    def together(self):
        """Run several changes as one: all of them happen, or none do."""
        with self._lock:
            if self._db.in_transaction:
                yield
                return
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")

    def all(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [_row(r) for r in self._db.execute(sql, args).fetchall()]

    def one(self, sql: str, *args) -> dict | None:
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
            return _row(row) if row else None

    def value(self, sql: str, *args):
        with self._lock:
            row = self._db.execute(sql, args).fetchone()
            return row[0] if row else None

    def run(self, sql: str, *args) -> int:
        """Make a change. Returns how many rows it touched."""
        with self._lock:
            return self._db.execute(sql, args).rowcount

    def add(self, table: str, **values) -> int:
        marks = ", ".join("?" * len(values))
        values = {k: json.dumps(v) if isinstance(v, (dict, list)) else v for k, v in values.items()}
        with self._lock:
            return self._db.execute(
                f"INSERT INTO {table} ({', '.join(values)}) VALUES ({marks})", tuple(values.values())
            ).lastrowid

    def log(self, message: str, campaign_id: int | None = None, now: datetime | None = None) -> None:
        self.add("log", campaign_id=campaign_id, at=stamp(now), message=message)

    # --- Who may and may not be called -------------------------------------

    def do_not_call(self, number: str, practice: bool = False) -> dict | None:
        """The do-not-call entry for a number. Real calls look only at the real list."""
        return self.one("SELECT * FROM do_not_call WHERE number = ? AND practice <= ? ORDER BY practice",
                        number, int(practice))

    def add_do_not_call(self, numbers: list[str], source: str, note: str = "", practice: bool = False,
                        now: datetime | None = None) -> int:
        with self.together():
            return sum(
                self.run("INSERT OR IGNORE INTO do_not_call VALUES (?, ?, ?, ?, ?)",
                         n, int(practice), source, note, stamp(now))
                for n in numbers
            )

    def consent(self, business_id: int, number: str) -> dict | None:
        return self.one("SELECT * FROM consents WHERE business_id = ? AND number = ?", business_id, number)

    def add_consents(self, business_id: int, evidence: dict[str, str], now: datetime | None = None) -> int:
        with self.together():
            return sum(
                self.run("INSERT OR IGNORE INTO consents VALUES (?, ?, ?, ?)", business_id, n, text, stamp(now))
                for n, text in evidence.items()
            )
