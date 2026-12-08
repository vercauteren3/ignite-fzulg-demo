"""Every intake record and every report, kept in one local SQLite file: added, never changed or deleted.

One enquiry is one case. Its first record is Claude's (or the analyst's, when typed by hand); every save
by an analyst adds a new version that names the version it replaces, so the whole history can be read
back: what Claude read, what each analyst changed and when, and which report was made from which version.

How the rule "add, never overwrite" is kept:
- the database refuses it: triggers abort every UPDATE and DELETE on both tables;
- each row keeps a SHA-256 of its JSON, checked on every read, so an edit made around the triggers
  (another tool, a copied file) is detected;
- a new version must replace the case's latest version; replacing an older one is a conflict (two people
  editing the same enquiry), never a silent overwrite;
- the version chain is checked on saving: the version it replaces must already be in the store.

This is the prototype's store (Lucas, 8 Dec: no server, local SQLite). What a shared server would change
is in docs/STORAGE.md.
"""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fzulg_draft.records.extraction_result import ExtractionResult, engine_commit

MadeBy = Literal["claude", "analyst"]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    seq                INTEGER PRIMARY KEY AUTOINCREMENT,  -- order of saving
    record_id          TEXT NOT NULL UNIQUE,
    case_id            TEXT NOT NULL,                      -- one enquiry, all its versions
    previous_record_id TEXT REFERENCES records(record_id), -- the version this one replaces
    made_by            TEXT NOT NULL CHECK (made_by IN ('claude', 'analyst')),
    analyst            TEXT,
    created_at         TEXT NOT NULL,
    format_version     TEXT NOT NULL,
    company_name       TEXT,
    ready_for_report   INTEGER NOT NULL,
    json               TEXT NOT NULL,                      -- the whole record, as the engine wrote it
    sha256             TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS records_by_case ON records (case_id, seq);

CREATE TABLE IF NOT EXISTS reports (
    seq           INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id     TEXT NOT NULL UNIQUE,
    record_id     TEXT NOT NULL REFERENCES records(record_id),  -- the version the report was made from
    case_id       TEXT NOT NULL,
    analyst       TEXT,
    created_at    TEXT NOT NULL,
    engine_commit TEXT,                                          -- the code that wrote the report
    amount_eur    TEXT,
    markdown      TEXT NOT NULL,
    html          TEXT NOT NULL,
    sha256        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS reports_by_record ON reports (record_id, seq);

CREATE TRIGGER IF NOT EXISTS records_never_updated BEFORE UPDATE ON records
BEGIN SELECT RAISE(ABORT, 'a saved record is never changed or deleted: save a new version'); END;
CREATE TRIGGER IF NOT EXISTS records_never_deleted BEFORE DELETE ON records
BEGIN SELECT RAISE(ABORT, 'a saved record is never changed or deleted: save a new version'); END;
CREATE TRIGGER IF NOT EXISTS reports_never_updated BEFORE UPDATE ON reports
BEGIN SELECT RAISE(ABORT, 'a saved report is never changed or deleted: make a new report'); END;
CREATE TRIGGER IF NOT EXISTS reports_never_deleted BEFORE DELETE ON reports
BEGIN SELECT RAISE(ABORT, 'a saved report is never changed or deleted: make a new report'); END;
"""


class StoreError(ValueError):
    """The store cannot do this (unknown id, saved twice, record changed in the file)."""


class StoreConflictError(StoreError):
    """Someone saved a newer version of this enquiry first: reload it and make the change again."""


@dataclass(frozen=True)
class StoredRecord:
    record_id: str
    case_id: str
    previous_record_id: str | None
    made_by: MadeBy
    analyst: str | None
    created_at: datetime
    company_name: str | None
    ready_for_report: bool


@dataclass(frozen=True)
class StoredReport:
    report_id: str
    record_id: str
    case_id: str
    analyst: str | None
    created_at: datetime
    engine_commit: str | None
    amount_eur: str | None
    markdown: str
    html: str


@dataclass(frozen=True)
class Case:
    case_id: str
    company_name: str | None
    versions: int
    reports: int
    latest_record_id: str
    latest_made_by: MadeBy
    latest_at: datetime


_RECORD_COLUMNS = (
    "record_id, case_id, previous_record_id, made_by, analyst, created_at, company_name, ready_for_report"
)
_REPORT_COLUMNS = (
    "report_id, record_id, case_id, analyst, created_at, engine_commit, amount_eur, markdown, html"
)


class RecordStore:
    """Records and reports in one SQLite file. A fresh connection per call, so it is safe to share."""

    def __init__(self, path: Path) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn:
            conn.executescript(_SCHEMA)

    # --- records ----------------------------------------------------------------------------------

    def add_record(self, record: ExtractionResult) -> StoredRecord:
        """Save a record as a new version. StoreConflictError if it replaces an older version."""
        p = record.provenance
        made_by: MadeBy = "claude" if p.previous_record_id is None and record.run.model else "analyst"
        text = record.model_dump_json()
        with closing(self._connect()) as conn:
            conn.execute("BEGIN IMMEDIATE")  # check and insert as one step: no one saves in between
            try:
                if conn.execute("SELECT 1 FROM records WHERE record_id = ?", (p.record_id,)).fetchone():
                    raise StoreError(f"Record {p.record_id} is already saved: a new version needs a new id.")
                case_id = self._case_for(conn, p.previous_record_id)
                conn.execute(
                    f"INSERT INTO records ({_RECORD_COLUMNS}, format_version, json, sha256) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        p.record_id,
                        case_id,
                        p.previous_record_id,
                        made_by,
                        p.analyst,
                        p.created_at.isoformat(),
                        _company(record),
                        int(record.ready_for_report),
                        p.format_version,
                        text,
                        _sha256(text),
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return self.info(p.record_id)

    def _case_for(self, conn: sqlite3.Connection, previous_record_id: str | None) -> str:
        if previous_record_id is None:
            return str(uuid.uuid4())  # the first record of a new enquiry
        row = conn.execute(
            "SELECT case_id FROM records WHERE record_id = ?", (previous_record_id,)
        ).fetchone()
        if row is None:
            raise StoreError(f"The version it replaces ({previous_record_id}) is not saved.")
        latest = conn.execute(
            "SELECT record_id FROM records WHERE case_id = ? ORDER BY seq DESC LIMIT 1", (row[0],)
        ).fetchone()[0]
        if latest != previous_record_id:
            raise StoreConflictError(
                "A newer version of this enquiry was saved in the meantime: "
                "reload it and make the change again."
            )
        return str(row[0])

    def get_record(self, record_id: str) -> ExtractionResult:
        """The record exactly as saved. Raises StoreError if unknown or changed in the file."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT json, sha256 FROM records WHERE record_id = ?", (record_id,)
            ).fetchone()
        if row is None:
            raise StoreError(f"Record {record_id} is not saved.")
        return ExtractionResult.model_validate_json(_checked(row[0], row[1], f"record {record_id}"))

    def info(self, record_id: str) -> StoredRecord:
        with closing(self._connect()) as conn:
            row = conn.execute(
                f"SELECT {_RECORD_COLUMNS} FROM records WHERE record_id = ?", (record_id,)
            ).fetchone()
        if row is None:
            raise StoreError(f"Record {record_id} is not saved.")
        return _stored_record(row)

    def history(self, case_id: str) -> list[StoredRecord]:
        """Every version of one enquiry, oldest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT {_RECORD_COLUMNS} FROM records WHERE case_id = ? ORDER BY seq", (case_id,)
            ).fetchall()
        return [_stored_record(row) for row in rows]

    def latest(self, case_id: str) -> StoredRecord:
        history = self.history(case_id)
        if not history:
            raise StoreError(f"Case {case_id} is not saved.")
        return history[-1]

    def claude_record(self, case_id: str) -> ExtractionResult | None:
        """Claude's checked record for the enquiry, which every analyst version is compared with."""
        first = next((r for r in self.history(case_id) if r.made_by == "claude"), None)
        return self.get_record(first.record_id) if first else None

    def cases(self) -> list[Case]:
        """Every enquiry once, with its latest version; most recently changed first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT r.case_id, r.company_name, c.versions,
                       (SELECT COUNT(*) FROM reports WHERE reports.case_id = r.case_id),
                       r.record_id, r.made_by, r.created_at
                FROM records r
                JOIN (SELECT case_id, MAX(seq) AS last, COUNT(*) AS versions FROM records GROUP BY case_id) c
                  ON r.seq = c.last
                ORDER BY r.seq DESC
                """
            ).fetchall()
        return [
            Case(row[0], row[1], row[2], row[3], row[4], row[5], datetime.fromisoformat(row[6]))
            for row in rows
        ]

    # --- reports ----------------------------------------------------------------------------------

    def add_report(
        self,
        record_id: str,
        *,
        markdown: str,
        html: str,
        amount_eur: str | None,
        analyst: str | None,
        created_at: datetime,
    ) -> StoredReport:
        """Keep a report with the record version it was made from; every report is a new row."""
        stored = self.info(record_id)  # raises StoreError if the record is not saved
        report_id = str(uuid.uuid4())
        with closing(self._connect()) as conn, conn:
            conn.execute(
                f"INSERT INTO reports ({_REPORT_COLUMNS}, sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    report_id,
                    record_id,
                    stored.case_id,
                    analyst,
                    created_at.astimezone(UTC).isoformat(),
                    engine_commit(),
                    amount_eur,
                    markdown,
                    html,
                    _sha256(markdown + html),
                ),
            )
        return self.get_report(report_id)

    def get_report(self, report_id: str) -> StoredReport:
        with closing(self._connect()) as conn:
            row = conn.execute(
                f"SELECT {_REPORT_COLUMNS}, sha256 FROM reports WHERE report_id = ?", (report_id,)
            ).fetchone()
        if row is None:
            raise StoreError(f"Report {report_id} is not saved.")
        _checked(row[7] + row[8], row[9], f"report {report_id}")
        return _stored_report(row[:9])

    def reports_for(self, record_id: str) -> list[StoredReport]:
        """Every report made from one record version, oldest first."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                f"SELECT {_REPORT_COLUMNS} FROM reports WHERE record_id = ? ORDER BY seq", (record_id,)
            ).fetchall()
        return [_stored_report(row) for row in rows]

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path, isolation_level=None)  # transactions are opened explicitly
        conn.execute("PRAGMA foreign_keys = ON")
        return conn


def _company(record: ExtractionResult) -> str | None:
    value = record.field("company.company_name").value
    return str(value) if value is not None else None


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _checked(text: str, sha256: str, what: str) -> str:
    if _sha256(text) != sha256:
        raise StoreError(
            f"The saved {what} was changed outside the app: it no longer matches its fingerprint."
        )
    return text


def _stored_record(row: tuple[object, ...]) -> StoredRecord:
    record_id, case_id, previous, made_by, analyst, created_at, company, ready = row
    return StoredRecord(
        str(record_id),
        str(case_id),
        None if previous is None else str(previous),
        "claude" if made_by == "claude" else "analyst",
        None if analyst is None else str(analyst),
        datetime.fromisoformat(str(created_at)),
        None if company is None else str(company),
        bool(ready),
    )


def _stored_report(row: tuple[object, ...]) -> StoredReport:
    report_id, record_id, case_id, analyst, created_at, commit, amount, markdown, html = row
    return StoredReport(
        str(report_id),
        str(record_id),
        str(case_id),
        None if analyst is None else str(analyst),
        datetime.fromisoformat(str(created_at)),
        None if commit is None else str(commit),
        None if amount is None else str(amount),
        str(markdown),
        str(html),
    )


__all__ = ["Case", "RecordStore", "StoreConflictError", "StoreError", "StoredRecord", "StoredReport"]
