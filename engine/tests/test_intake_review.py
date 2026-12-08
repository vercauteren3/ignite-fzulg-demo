"""Findings of the intake code review (8 Dec): each test pins one fixed problem."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from fzulg_draft.ai.extraction import ExtractedEnquiry
from fzulg_draft.records.extraction_check import check_extraction, sanity_warnings
from fzulg_draft.records.extraction_result import ExtractionResult, ReviewStatus, build_result
from fzulg_draft.records.intake import IntakeError, IntakeForm, extract_sample, parse_value, record_from_form
from fzulg_draft.samples import load_claude_answer, load_sample_text

WHEN = datetime(2026, 12, 8, 16, 0, tzinfo=UTC)
TEXT = load_sample_text("musterfeld")


def _claude_record(change: dict[str, Any], text: str = TEXT) -> ExtractionResult:
    """Claude's record for the sample, with some of Claude's answers replaced, checked by code as usual."""
    answer = load_claude_answer("musterfeld")
    for name, value in change.items():
        section, key = name.split(".")
        answer[section][key] = value
    extracted = ExtractedEnquiry.model_validate(answer)
    return build_result(extracted, check_extraction(extracted, text), text, source="test", created_at=WHEN)


def _form(record: ExtractionResult, **changes: str) -> IntakeForm:
    values = {f.field: _raw(f.value) for f in record.fields} | changes
    return IntakeForm(country="Germany", scheme="FZulG", values=values)


def _raw(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


# --- numbers as analysts type them ---------------------------------------------------------------


@pytest.mark.parametrize("typed", ["1,5", "2,50", "12,5", "1,2345"])
def test_a_comma_that_is_not_a_thousands_separator_is_refused_not_misread(typed: str) -> None:
    with pytest.raises(ValueError, match="dot"):
        parse_value("number", typed)


@pytest.mark.parametrize(
    ("typed", "number"),
    [("280,000", 280000), ("14,000,000", 14000000), ("1.5", 1.5), ("280000", 280000), ("1,234.5", 1234.5)],
)
def test_thousands_commas_and_decimal_dots_still_work(typed: str, number: float) -> None:
    assert parse_value("number", typed) == number


# --- Claude's answer in an unexpected shape is flagged, never a crash ----------------------------


def test_a_month_not_written_as_yyyy_mm_is_a_check_not_a_crash() -> None:
    start = {"quote": "The project started in March 2025.", "basis": "stated", "value": "March 2025"}
    record = _claude_record({"project.project_start": start})
    assert record.field("project.project_start").status is ReviewStatus.CHECK


def test_cross_field_rules_skip_a_malformed_month() -> None:
    values = {"project.project_start": "March 2025", "claim.claim_years": [2026]}
    assert sanity_warnings(values) == ()
    values |= {"funding_scan.project_stage": "idea_planning"}
    assert sanity_warnings(values) == ()


def test_a_wrong_large_number_is_shown_in_full_not_in_e_notation() -> None:
    revenue = {"quote": "annual revenue about EUR 14 million", "basis": "stated", "value": 15000000}
    field = _claude_record({"company.annual_revenue_eur": revenue}).field("company.annual_revenue_eur")
    assert field.status is ReviewStatus.CHECK
    assert "15000000" in field.message
    assert "e+" not in field.message


# --- the form the page sends ---------------------------------------------------------------------


def test_a_field_name_the_form_does_not_have_is_refused_not_dropped() -> None:
    form = IntakeForm(country="Germany", scheme="FZulG", values={"company.employes": "85"})
    with pytest.raises(IntakeError) as error:
        record_from_form(form, created_at=WHEN)
    assert "company.employes" in error.value.errors


def test_years_in_another_order_are_not_an_edit() -> None:
    text = TEXT + "\nWe are claiming for 2026 and 2025."
    claim = {"quote": "claiming for 2026 and 2025", "basis": "stated", "value": [2026, 2025]}
    claude = _claude_record({"claim.claim_years": claim}, text)
    record = record_from_form(_form(claude), previous=claude, created_at=WHEN)
    assert record.field("claim.claim_years").status is ReviewStatus.OK


# --- Claude's record comes back from the page: it must be the one the checks made -----------------


def test_claudes_record_sent_back_unchanged_is_accepted() -> None:
    claude = extract_sample(TEXT, created_at=WHEN)
    record = record_from_form(_form(claude), previous=claude, created_at=WHEN)
    assert record.provenance.previous_record_id == claude.provenance.record_id


def test_a_status_changed_in_the_page_is_refused() -> None:
    claude = extract_sample(TEXT, created_at=WHEN)
    fields = [
        f.model_copy(update={"status": ReviewStatus.OK}) if f.status is ReviewStatus.INFERRED else f
        for f in claude.fields
    ]
    tampered = claude.model_copy(update={"fields": fields, "ready_for_report": True})
    with pytest.raises(IntakeError) as error:
        record_from_form(_form(claude), previous=tampered, created_at=WHEN)
    assert "previous" in error.value.errors


def test_a_value_changed_in_the_page_is_refused() -> None:
    claude = extract_sample(TEXT, created_at=WHEN)
    fields = [
        f.model_copy(update={"value": 850}) if f.field == "company.employees" else f for f in claude.fields
    ]
    with pytest.raises(IntakeError) as error:
        record_from_form(
            _form(claude), previous=claude.model_copy(update={"fields": fields}), created_at=WHEN
        )
    assert "previous" in error.value.errors


def test_a_record_typed_by_hand_cannot_stand_in_for_claudes() -> None:
    manual = record_from_form(
        IntakeForm(country="Germany", scheme="FZulG", values={"company.employees": "85"}), created_at=WHEN
    )
    with pytest.raises(IntakeError) as error:
        record_from_form(_form(manual), previous=manual, created_at=WHEN)
    assert "previous" in error.value.errors
