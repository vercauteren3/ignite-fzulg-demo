"""The record store: every record and every report is added, never changed or deleted (Lucas, 8 Dec)."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from fzulg_draft.records.extraction_result import ExtractionResult, ReviewStatus
from fzulg_draft.records.intake import IntakeForm, extract_sample, record_from_form
from fzulg_draft.records.record_store import RecordStore, StoreConflictError, StoreError
from fzulg_draft.samples import load_sample_text

WHEN = datetime(2026, 12, 8, 18, 0, tzinfo=UTC)


def _raw(value: object) -> str:
    if value is None:
        return ""
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _claude() -> ExtractionResult:
    return extract_sample(load_sample_text("musterfeld"), created_at=WHEN)


def _version(
    claude: ExtractionResult, replaces: str, analyst: str, minutes: int, **changes: str
) -> ExtractionResult:
    values = {f.field: _raw(f.value) for f in claude.fields} | changes
    confirm = [f.field for f in claude.fields if f.status is ReviewStatus.INFERRED]
    form = IntakeForm(country="Germany", scheme="FZulG", values=values, confirmed=confirm, analyst=analyst)
    return record_from_form(
        form, previous=claude, replaces=replaces, created_at=WHEN + timedelta(minutes=minutes)
    )


@pytest.fixture
def store(tmp_path: Path) -> RecordStore:
    return RecordStore(tmp_path / "records.sqlite3")


# --- the record says who made it and which version it replaces -----------------------------------


def test_an_analyst_version_names_the_analyst_and_the_version_it_replaces() -> None:
    claude = _claude()
    first = _version(claude, claude.provenance.record_id, "LV", 5)
    second = _version(claude, first.provenance.record_id, "AG", 9, **{"company.employees": "86"})
    assert first.provenance.previous_record_id == claude.provenance.record_id
    assert second.provenance.previous_record_id == first.provenance.record_id
    assert (first.provenance.analyst, second.provenance.analyst) == ("LV", "AG")
    assert claude.provenance.analyst is None  # made by Claude and code, no analyst yet
    assert second.field("company.employees").claude_value == 85  # still compared with Claude's answer


# --- add, never overwrite -------------------------------------------------------------------------


def test_claude_then_two_analyst_versions_form_one_case_in_order(store: RecordStore) -> None:
    claude = _claude()
    case = store.add_record(claude).case_id
    first = _version(claude, claude.provenance.record_id, "LV", 5)
    second = _version(claude, first.provenance.record_id, "LV", 9, **{"company.employees": "86"})
    assert store.add_record(first).case_id == case
    assert store.add_record(second).case_id == case
    history = store.history(case)
    assert [h.record_id for h in history] == [r.provenance.record_id for r in (claude, first, second)]
    assert [h.made_by for h in history] == ["claude", "analyst", "analyst"]
    assert store.latest(case).record_id == second.provenance.record_id
    assert store.claude_record(case) == claude
    assert store.get_record(first.provenance.record_id) == first  # older versions stay, unchanged


def test_a_record_typed_by_hand_starts_its_own_case(store: RecordStore) -> None:
    form = IntakeForm(country="Germany", scheme="FZulG", values={"company.employees": "12"}, analyst="LV")
    stored = store.add_record(record_from_form(form, created_at=WHEN))
    assert store.history(stored.case_id)[0].made_by == "analyst"
    assert store.claude_record(stored.case_id) is None


def test_saving_the_same_record_twice_is_refused(store: RecordStore) -> None:
    claude = _claude()
    store.add_record(claude)
    with pytest.raises(StoreError, match="already saved"):
        store.add_record(claude)


def test_a_version_of_a_record_the_store_does_not_have_is_refused(store: RecordStore) -> None:
    claude = _claude()  # never saved
    with pytest.raises(StoreError, match="not saved"):
        store.add_record(_version(claude, claude.provenance.record_id, "LV", 5))


def test_replacing_an_older_version_is_a_conflict(store: RecordStore) -> None:
    claude = _claude()
    store.add_record(claude)
    store.add_record(_version(claude, claude.provenance.record_id, "LV", 5))
    late = _version(claude, claude.provenance.record_id, "AG", 6)  # AG still had Claude's version open
    with pytest.raises(StoreConflictError):
        store.add_record(late)


def test_the_database_itself_refuses_changes_and_deletes(store: RecordStore, tmp_path: Path) -> None:
    claude = _claude()
    case = store.add_record(claude).case_id
    store.add_report(
        claude.provenance.record_id,
        markdown="# r",
        html="<h1>r</h1>",
        amount_eur=None,
        analyst="LV",
        created_at=WHEN,
    )
    with sqlite3.connect(tmp_path / "records.sqlite3") as conn:
        for sql in (
            "UPDATE records SET analyst = 'x'",
            "DELETE FROM records",
            "UPDATE reports SET markdown = 'x'",
            "DELETE FROM reports",
        ):
            with pytest.raises(sqlite3.DatabaseError, match="never changed"):
                conn.execute(sql)
    assert store.latest(case).record_id == claude.provenance.record_id


def test_a_record_changed_in_the_file_is_detected_on_reading(store: RecordStore, tmp_path: Path) -> None:
    claude = _claude()
    store.add_record(claude)
    with sqlite3.connect(tmp_path / "records.sqlite3") as conn:
        conn.execute("DROP TRIGGER records_never_updated")  # someone goes round the rules
        conn.execute("UPDATE records SET json = replace(json, '\"value\":85', '\"value\":850')")
    with pytest.raises(StoreError, match="changed"):
        store.get_record(claude.provenance.record_id)


# --- reports ---------------------------------------------------------------------------------------


def test_every_report_is_kept_with_the_record_it_was_made_from(store: RecordStore) -> None:
    claude = _claude()
    store.add_record(claude)
    rid = claude.provenance.record_id
    one = store.add_report(
        rid, markdown="# one", html="<h1>one</h1>", amount_eur="117250", analyst="LV", created_at=WHEN
    )
    two = store.add_report(
        rid,
        markdown="# two",
        html="<h1>two</h1>",
        amount_eur="117250",
        analyst="LV",
        created_at=WHEN + timedelta(minutes=1),
    )
    assert [r.report_id for r in store.reports_for(rid)] == [one.report_id, two.report_id]
    assert store.get_report(one.report_id).markdown == "# one"
    assert one.case_id == store.history(one.case_id)[0].case_id


def test_a_report_for_an_unknown_record_is_refused(store: RecordStore) -> None:
    with pytest.raises(StoreError, match="not saved"):
        store.add_report("no-such-id", markdown="#", html="", amount_eur=None, analyst=None, created_at=WHEN)


def test_cases_lists_each_enquiry_once_with_its_latest_version(store: RecordStore) -> None:
    claude = _claude()
    store.add_record(claude)
    store.add_record(_version(claude, claude.provenance.record_id, "LV", 5))
    cases = store.cases()
    assert len(cases) == 1
    assert cases[0].company_name == "Musterfeld Sensorik GmbH"
    assert cases[0].versions == 2
    assert cases[0].latest_made_by == "analyst"
