"""Intake: the analyst's form (typed by hand, or prefilled by Claude) becomes one final record."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fzulg_draft.ai.extraction import ExtractedEnquiry
from fzulg_draft.records.extraction_result import ExtractionResult, ReviewStatus, to_extracted
from fzulg_draft.records.intake import (
    IntakeError,
    IntakeForm,
    extract_sample,
    intake_fields,
    parse_value,
    record_from_form,
)
from fzulg_draft.samples import load_claude_answer, load_sample_text

WHEN = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
TEXT = load_sample_text("musterfeld")

MAIN = {
    "company.company_name": "Musterfeld Sensorik GmbH",
    "company.employees": "85",
    "company.annual_revenue_eur": "14,000,000",
    "project.problem": "A sensor that warns of bearing damage weeks before a pump fails.",
    "project.uncertainty": "Whether damage can be told apart from pump noise on a tiny chip.",
    "project.approach": "Testing three signal-processing methods on a test rig.",
    "team.team_size": "4",
    "team.time_share_pct": "60",
    "claim.claim_years": "2026",
    "costs.personnel_costs_eur": "280000",
    "costs.contractor_costs_eur": "50000",
    "costs.equipment_depreciation_eur": "20000",
}


def _manual(values: dict[str, str] | None = None) -> ExtractionResult:
    form = IntakeForm(country="Germany", scheme="FZulG", values=values or MAIN)
    return record_from_form(form, created_at=WHEN)


# --- the field list the page shows ---------------------------------------------------------------


SCAN_FIELDS = {
    "funding_scan.applicant_type",
    "funding_scan.project_theme",
    "funding_scan.collaboration",
    "funding_scan.project_stage",
    "funding_scan.project_volume",
}


def test_field_list_covers_every_schema_field_once_with_label_group_and_description() -> None:
    fields = intake_fields()
    names = [f["field"] for f in fields]
    assert len(names) == len(set(names)) == 52
    assert all(f["label"] and f["description"] and f["group"] in ("main", "more") for f in fields)
    contact = {"contact.first_name", "contact.last_name", "contact.email", "contact.phone"}
    assert {f["field"] for f in fields if f["group"] == "main"} == set(MAIN) | SCAN_FIELDS | contact


def test_field_list_says_how_to_enter_each_value() -> None:
    kinds = {f["field"]: f for f in intake_fields()}
    assert kinds["company.employees"]["kind"] == "number"
    assert kinds["project.uncertainty"]["kind"] == "textarea"
    assert kinds["project.project_start"]["kind"] == "month"
    assert kinds["claim.claim_years"]["kind"] == "years"
    assert kinds["costs.equipment_project_only"]["options"] == ["yes", "no"]
    assert kinds["project.project_type"]["options"] == [
        "own_project",
        "contract_research_for_others",
        "cooperation",
    ]


# --- reading what the analyst typed ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "raw", "value"),
    [
        ("number", "280000", 280000),
        ("number", "14,000,000", 14000000),
        ("number", "12.5", 12.5),
        ("number", " ", None),
        ("years", "2025, 2026", [2025, 2026]),
        ("month", "2025-03", "2025-03"),
        ("text", "  Augsburg ", "Augsburg"),
    ],
)
def test_reads_typed_values(kind: str, raw: str, value: object) -> None:
    assert parse_value(kind, raw) == value


@pytest.mark.parametrize(
    ("kind", "raw"),
    [("number", "280.000"), ("number", "abc"), ("number", "-5"), ("years", "26"), ("month", "March")],
)
def test_rejects_values_it_cannot_read_safely(kind: str, raw: str) -> None:
    with pytest.raises(ValueError, match=r"\w"):
        parse_value(kind, raw)


# --- manual entry ----------------------------------------------------------------------------------


def test_manual_entry_marks_typed_fields_entered_and_empty_ones_missing() -> None:
    record = _manual()
    assert record.field("company.employees").value == 85
    assert record.field("company.employees").status is ReviewStatus.ENTERED
    assert record.field("company.employees").basis == "entered"
    assert record.field("company.employees").quote is None
    assert record.field("company.city").status is ReviewStatus.MISSING
    assert record.summary["entered"] == 12
    assert record.summary["missing"] == 40
    assert record.run.source == "entered by analyst"
    assert record.understanding is None
    assert record.country == "Germany"


def test_missing_fields_become_questions_for_the_client() -> None:
    questions = _manual().questions_for_client
    assert "City" in questions
    assert "Company name" not in questions


def test_manual_entry_is_ready_for_the_report() -> None:
    assert _manual().ready_for_report is True


def test_sanity_rules_also_check_what_the_analyst_typed() -> None:
    record = _manual({**MAIN, "team.team_size": "120"})
    assert any("more people on the project than the company employs" in w for w in record.warnings)


def test_unreadable_values_are_reported_per_field() -> None:
    with pytest.raises(IntakeError) as error:
        _manual({**MAIN, "company.employees": "eighty", "team.time_share_pct": "150"})
    assert set(error.value.errors) == {"company.employees", "team.time_share_pct"}


def test_country_and_scheme_must_match() -> None:
    with pytest.raises(IntakeError) as error:
        record_from_form(IntakeForm(country="Netherlands", scheme="FZulG", values=MAIN), created_at=WHEN)
    assert "scheme" in error.value.errors


# --- extraction, then the analyst's review ------------------------------------------------------


def _extracted() -> ExtractionResult:
    return extract_sample(TEXT, created_at=WHEN)


def _form_from(record: ExtractionResult, **changes: str) -> dict[str, str]:
    values = {f.field: _raw(f.value) for f in record.fields}
    return values | changes


def _raw(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, list):
        return ", ".join(str(v) for v in value)
    return str(value)


def test_the_sample_enquiry_loads_the_saved_claude_answer_and_checks_it() -> None:
    record = _extracted()
    assert record.run.source.startswith("saved Claude answer")
    assert record.enquiry_text == TEXT
    assert record.summary["ok"] == 21
    assert record.summary["inferred"] == 7
    assert record.field("funding_scan.project_stage").value == "ongoing"
    assert record.field("company.employees").value == 85  # a count, not 85.0


def test_only_the_sample_works_without_an_api_key() -> None:
    with pytest.raises(IntakeError) as error:
        extract_sample("Some other company GmbH …", created_at=WHEN)
    assert "sample" in error.value.errors["enquiry"]


def test_claude_guesses_block_the_report_until_the_analyst_confirms_them() -> None:
    extracted = _extracted()
    assert extracted.ready_for_report is False  # 5 inferred values are unconfirmed
    form = IntakeForm(country="Germany", scheme="FZulG", values=_form_from(extracted))
    assert record_from_form(form, previous=extracted, created_at=WHEN).ready_for_report is False
    inferred = [f.field for f in extracted.fields if f.status is ReviewStatus.INFERRED]
    confirmed = form.model_copy(update={"confirmed": inferred})
    record = record_from_form(confirmed, previous=extracted, created_at=WHEN)
    assert record.ready_for_report is True
    assert record.field("company.legal_form").confirmed is True
    assert record.field("company.legal_form").status is ReviewStatus.INFERRED  # still Claude's, now checked


def test_unchanged_claude_values_keep_their_quote_and_check() -> None:
    extracted = _extracted()
    form = IntakeForm(country="Germany", scheme="FZulG", values=_form_from(extracted))
    record = record_from_form(form, previous=extracted, created_at=WHEN)
    assert record.field("company.employees") == extracted.field("company.employees")
    assert record.understanding == extracted.understanding


def test_a_changed_value_is_marked_edited_and_keeps_claudes_original() -> None:
    extracted = _extracted()
    form = IntakeForm(
        country="Germany",
        scheme="FZulG",
        values=_form_from(extracted, **{"costs.personnel_costs_eur": "290000", "company.city": "Munich"}),
    )
    record = record_from_form(form, previous=extracted, created_at=WHEN)
    personnel = record.field("costs.personnel_costs_eur")
    assert (personnel.value, personnel.status, personnel.claude_value) == (
        290000,
        ReviewStatus.EDITED,
        280000,
    )
    assert personnel.basis == "entered" and personnel.quote is None


def test_filling_in_a_missing_value_counts_as_entered() -> None:
    extracted = _extracted()
    form = IntakeForm(
        country="Germany", scheme="FZulG", values=_form_from(extracted, **{"project.project_end": "2027-06"})
    )
    end = record_from_form(form, previous=extracted, created_at=WHEN).field("project.project_end")
    assert (end.value, end.status, end.claude_value) == ("2027-06", ReviewStatus.ENTERED, None)


def test_a_claude_record_still_rebuilds_claudes_answer() -> None:
    assert to_extracted(_extracted()) == ExtractedEnquiry.model_validate(load_claude_answer("musterfeld"))
