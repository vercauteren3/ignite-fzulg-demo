"""The final record: Claude's answer (step 2) and the code checks (step 3) joined, one entry per field."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from fzulg_draft.ai.extraction import MODEL, ExtractedEnquiry, load_prompt
from fzulg_draft.records.extraction_check import check_extraction
from fzulg_draft.records.extraction_result import ExtractionResult, build_result, to_extracted
from fzulg_draft.samples import load_sample_text

FIXTURE = Path(__file__).parent / "fixtures" / "musterfeld_extracted.json"
TEXT = load_sample_text("musterfeld")
WHEN = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)


def _result(extracted: ExtractedEnquiry | None = None) -> ExtractionResult:
    answer = extracted or ExtractedEnquiry.model_validate_json(FIXTURE.read_text(encoding="utf-8"))
    report = check_extraction(answer, TEXT)
    return build_result(answer, report, TEXT, source="saved answer: fixture", created_at=WHEN)


def test_each_field_holds_its_value_source_meaning_and_check_together() -> None:
    employees = _result().field("company.employees")
    assert employees.section == "company"
    assert employees.value == 85
    assert employees.quote == "85\nemployees"
    assert employees.basis == "stated"
    assert employees.status == "ok"
    assert employees.message == "From “85 employees”."
    assert employees.description.startswith("Headcount of the applicant company itself.")


def test_every_schema_field_appears_once_in_schema_order() -> None:
    names = [f.field for f in _result().fields]
    assert len(names) == len(set(names)) == 52
    assert names[0] == "funding_scan.applicant_type"
    assert names[-1] == "claim.claim_years"


def test_sections_keep_claude_rating_final_rating_and_reason() -> None:
    company = next(s for s in _result().sections if s.section == "company")
    assert (company.confidence_claude, company.confidence_final) == ("medium", "medium")
    assert company.reason_claude
    assert company.lowered_because is None


def test_a_failed_check_blocks_the_form_and_lowers_the_section() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["costs"]["personnel_costs_eur"]["value"] = 290000  # the quote says 280,000
    result = _result(ExtractedEnquiry.model_validate(data))
    assert result.field("costs.personnel_costs_eur").status == "check"
    assert result.summary["check"] == 1
    assert result.ready_for_report is False
    assert next(s for s in result.sections if s.section == "costs").confidence_final == "low"


def test_claude_guesses_wait_for_the_analyst_and_missing_values_become_questions() -> None:
    result = _result()
    assert result.summary == {"ok": 20, "inferred": 8, "check": 0, "missing": 24, "entered": 0, "edited": 0}
    assert result.ready_for_report is False  # 9 inferred values to confirm
    assert "Taxable in Germany" in result.questions_for_client


def test_the_record_says_where_it_came_from() -> None:
    run = _result().run
    assert run.source == "saved answer: fixture"
    assert run.extracted_at == WHEN
    assert run.prompt_sha256 == hashlib.sha256(load_prompt().encode("utf-8")).hexdigest()
    assert run.model == MODEL


def test_nothing_is_lost_claude_answer_can_be_rebuilt_exactly() -> None:
    original = ExtractedEnquiry.model_validate_json(FIXTURE.read_text(encoding="utf-8"))
    assert to_extracted(_result(original)) == original


def test_the_record_round_trips_through_json() -> None:
    result = _result()
    assert ExtractionResult.model_validate_json(result.model_dump_json()) == result


def test_every_field_of_the_record_is_described() -> None:
    schema = ExtractionResult.model_json_schema()
    models = {"ExtractionResult": schema, **schema["$defs"]}
    undescribed = [
        f"{model}.{name}"
        for model, body in models.items()
        for name, prop in body.get("properties", {}).items()
        if not prop.get("description")
    ]
    assert undescribed == []


def test_nothing_is_lost_when_the_code_lowered_a_section() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["costs"]["personnel_costs_eur"]["value"] = 290000
    original = ExtractedEnquiry.model_validate(data)
    result = _result(original)
    costs = next(s for s in result.sections if s.section == "costs")
    assert costs.reason_claude == original.costs.confidence_reason
    assert costs.lowered_because == "a check failed"
    assert to_extracted(result) == original
