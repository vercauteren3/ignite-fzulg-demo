"""Funding scan choices and compatibility with earlier saved intake records."""

from datetime import UTC, datetime

import pytest

from fzulg_draft.records.extraction_check import sanity_warnings
from fzulg_draft.records.extraction_result import ReviewStatus
from fzulg_draft.records.intake import (
    IntakeError,
    IntakeForm,
    extract_sample,
    intake_fields,
    record_from_form,
)
from fzulg_draft.samples import load_sample_text

WHEN = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
SCAN = {
    "funding_scan.applicant_type": "company",
    "funding_scan.project_theme": "research_development",
    "funding_scan.collaboration": "alone",
    "funding_scan.project_stage": "ongoing",
    "funding_scan.project_volume": "100k_500k",
}


def test_scan_fields_are_main_choices_and_described() -> None:
    fields = {item["field"]: item for item in intake_fields()}
    assert list(fields)[:5] == list(SCAN)
    for name, value in SCAN.items():
        field = fields[name]
        assert field["group"] == "main" and field["kind"] == "choice"
        assert value in field["options"] and field["description"]


def test_manual_choices_are_preserved_in_final_record() -> None:
    record = record_from_form(IntakeForm(country="Germany", scheme="FZulG", values=SCAN), created_at=WHEN)
    for name, value in SCAN.items():
        assert record.field(name).value == value
        assert record.field(name).status is ReviewStatus.ENTERED


def test_invalid_choice_reports_the_field() -> None:
    with pytest.raises(IntakeError) as error:
        record_from_form(
            IntakeForm(country="Germany", scheme="FZulG", values={"funding_scan.project_stage": "unknown"}),
            created_at=WHEN,
        )
    assert "funding_scan.project_stage" in error.value.errors


def test_claudes_record_from_before_the_scan_must_be_extracted_again() -> None:
    previous = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    old = previous.model_copy(
        update={"fields": [f for f in previous.fields if not f.field.startswith("funding_scan.")]}
    )
    form = IntakeForm(country="Germany", scheme="FZulG", values=SCAN)
    with pytest.raises(IntakeError) as error:
        record_from_form(form, created_at=WHEN, previous=old)
    assert "extract the enquiry again" in error.value.errors["previous"]


def test_contradictory_scan_fields_raise_warnings() -> None:
    warnings = sanity_warnings(
        {
            "funding_scan.collaboration": "alone",
            "project.project_type": "cooperation",
            "funding_scan.project_stage": "idea_planning",
            "project.project_start": "2025-03",
            "claim.claim_years": [2026],
            "funding_scan.project_volume": "under_100k",
            "costs.personnel_costs_eur": 280000,
        }
    )
    assert any("collaborat" in w.lower() or "partner" in w.lower() for w in warnings)
    assert any("stage" in w.lower() or "planning" in w.lower() for w in warnings)
    assert any("volume" in w.lower() for w in warnings)


def test_scan_does_not_add_contact_details() -> None:
    names = {item["field"] for item in intake_fields()}
    assert not any(
        name.startswith("funding_scan.") and any(term in name for term in ("email", "phone", "contact"))
        for name in names
    )


def test_website_scan_is_source_and_conflict_requires_confirmation() -> None:
    previous = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    choices = {"funding_scan.project_stage": "completed", "funding_scan.applicant_type": "company"}
    record = record_from_form(
        IntakeForm(country="Germany", scheme="FZulG", values={}, website_scan=choices),
        previous=previous,
        created_at=WHEN,
    )
    assert record.field("funding_scan.applicant_type").basis == "website_form"
    assert record.field("funding_scan.project_stage").status is ReviewStatus.CHECK
    assert record.ready_for_report is False


def test_scan_choice_fills_a_field_the_page_sent_empty_and_agreement_stays_green() -> None:
    previous = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    values = {f.field: "" for f in previous.fields}  # the page sends every field, empty ones as ""
    record = record_from_form(
        IntakeForm(
            country="Germany",
            scheme="FZulG",
            values=values,
            website_scan={"funding_scan.project_stage": "ongoing"},
        ),
        previous=previous,
        created_at=WHEN,
    )
    stage = record.field("funding_scan.project_stage")
    assert (stage.value, stage.basis, stage.status) == ("ongoing", "website_form", ReviewStatus.OK)
    assert stage.website_value == "ongoing"


def test_conflict_message_names_both_answers() -> None:
    previous = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    record = record_from_form(
        IntakeForm(
            country="Germany",
            scheme="FZulG",
            values={},
            website_scan={"funding_scan.project_stage": "completed"},
        ),
        previous=previous,
        created_at=WHEN,
    )
    stage = record.field("funding_scan.project_stage")
    assert "completed" in stage.message and "ongoing" in stage.message
    assert stage.claude_value == "ongoing"
