"""Saved enquiries in a local SQLite file, so a consultant can reopen a draft later.

Each row keeps the enquiry as JSON and the moment it was entered. On load the enquiry is validated again
with `today = created_at.date()`: an enquiry that was valid on the day it was entered stays loadable next
year, when its claim years would otherwise fall outside the four-year window.
"""

from __future__ import annotations

import builtins
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fzulg_draft.records.enquiry import Enquiry, validate_enquiry

_SCHEMA = """
CREATE TABLE IF NOT EXISTS enquiries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    enquiry_json TEXT NOT NULL
)
"""


@dataclass(frozen=True)
class StoredEnquiry:
    """An enquiry as saved: its id, when it was entered (UTC) and the validated enquiry."""

    id: int
    created_at: datetime
    enquiry: Enquiry


class EnquiryStore:
    """Enquiries in one SQLite file. Opens a fresh connection per call, so it is safe to share."""

    def __init__(self, path: Path) -> None:
        """Create the parent folder and the table if they do not exist yet."""
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as conn, conn:
            conn.execute(_SCHEMA)

    def add(self, enquiry: Enquiry, *, now: datetime) -> int:
        """Save an enquiry entered at `now` (time-zone aware) and return its new id."""
        if now.tzinfo is None:
            raise ValueError("now must carry a time zone, e.g. datetime.now(UTC)")
        created_at = now.astimezone(UTC).isoformat()
        with closing(self._connect()) as conn, conn:
            cursor = conn.execute(
                "INSERT INTO enquiries (created_at, enquiry_json) VALUES (?, ?)",
                (created_at, enquiry.model_dump_json()),
            )
        if cursor.lastrowid is None:  # pragma: no cover - sqlite always sets it after an INSERT
            raise RuntimeError("SQLite returned no id for the new enquiry")
        return cursor.lastrowid

    def get(self, enquiry_id: int) -> StoredEnquiry | None:
        """The enquiry with this id, or None if there is none."""
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT id, created_at, enquiry_json FROM enquiries WHERE id = ?", (enquiry_id,)
            ).fetchone()
        return None if row is None else _from_row(row)

    def list(self) -> builtins.list[StoredEnquiry]:
        """Every saved enquiry, newest first (ties broken by the higher id)."""
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT id, created_at, enquiry_json FROM enquiries ORDER BY created_at DESC, id DESC"
            ).fetchall()
        return [_from_row(row) for row in rows]

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self._path)


def _from_row(row: tuple[int, str, str]) -> StoredEnquiry:
    """Turn a database row back into a StoredEnquiry, validating against the day it was entered."""
    enquiry_id, created_at_iso, enquiry_json = row
    created_at = datetime.fromisoformat(created_at_iso)
    enquiry = validate_enquiry(json.loads(enquiry_json), today=created_at.date())
    return StoredEnquiry(id=enquiry_id, created_at=created_at, enquiry=enquiry)
