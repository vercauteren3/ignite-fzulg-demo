"""'Other' on every choice field: the analyst types an answer that is not one of the options.

The record flags it as typed in by the analyst, and the report still uses it.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fzulg_draft.records.extraction_result import ExtractionResult, ReviewStatus
from fzulg_draft.records.intake import (
    OTHER,
    IntakeError,
    IntakeForm,
    extract_sample,
    intake_fields,
    record_from_form,
)
from fzulg_draft.samples import load_sample_text

WHEN = datetime(2026, 12, 8, 17, 0, tzinfo=UTC)


def _manual(values: dict[str, str], other: dict[str, str]) -> ExtractionResult:
    form = IntakeForm(country="Germany", scheme="FZulG", values=values, other=other)
    return record_from_form(form, created_at=WHEN)


def _raw(value: object) -> str:
    if value is None:
        return ""
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def test_every_choice_field_offers_other_and_no_other_field_does() -> None:
    for field in intake_fields():
        assert field["other_allowed"] is (field["kind"] == "choice"), field["field"]


def test_other_text_is_the_value_and_is_flagged_as_typed_by_the_analyst() -> None:
    record = _manual({}, {"funding_scan.applicant_type": "Foundation (Stiftung)"})
    field = record.field("funding_scan.applicant_type")
    assert field.value == "Foundation (Stiftung)"
    assert field.choice_other is True
    assert (field.basis, field.status) == ("entered", ReviewStatus.ENTERED)
    assert "Other" in field.message
    assert record.other_choices == ["funding_scan.applicant_type"]


def test_listed_options_are_not_flagged() -> None:
    record = _manual({"funding_scan.applicant_type": "company"}, {})
    assert record.field("funding_scan.applicant_type").choice_other is False
    assert record.other_choices == []


def test_other_may_come_with_the_value_other_or_an_empty_value() -> None:
    record = _manual({"project.project_type": OTHER}, {"project.project_type": "Joint venture, 50/50"})
    assert record.field("project.project_type").value == "Joint venture, 50/50"


def test_the_project_theme_option_other_with_text_uses_the_text() -> None:
    record = _manual({"funding_scan.project_theme": "other"}, {"funding_scan.project_theme": "Food safety"})
    assert record.field("funding_scan.project_theme").value == "Food safety"
    assert record.field("funding_scan.project_theme").choice_other is True


@pytest.mark.parametrize(
    ("values", "other", "field", "says"),
    [
        ({}, {"company.employees": "about 80"}, "company.employees", "choice"),
        ({}, {"funding_scan.collaboration": "   "}, "funding_scan.collaboration", "Type"),
        (
            {"funding_scan.collaboration": "alone"},
            {"funding_scan.collaboration": "x"},
            "funding_scan.collaboration",
            "not both",
        ),
        ({}, {"company.nonsense": "x"}, "company.nonsense", "choice"),
    ],
)
def test_other_is_refused_where_it_makes_no_sense(
    values: dict[str, str], other: dict[str, str], field: str, says: str
) -> None:
    with pytest.raises(IntakeError) as error:
        _manual(values, other)
    assert says in error.value.errors[field]


def test_other_over_claudes_answer_is_an_edit_that_keeps_claudes_value() -> None:
    claude = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    values = {f.field: _raw(f.value) for f in claude.fields} | {"project.project_type": ""}
    form = IntakeForm(
        country="Germany",
        scheme="FZulG",
        values=values,
        other={"project.project_type": "Pilot for a customer"},
    )
    field = record_from_form(form, previous=claude, created_at=WHEN).field("project.project_type")
    assert (field.value, field.status, field.choice_other) == (
        "Pilot for a customer",
        ReviewStatus.EDITED,
        True,
    )
    assert field.claude_value == "own_project"


def test_other_text_is_kept_as_typed_but_trimmed_and_limited() -> None:
    record = _manual({}, {"costs.equipment_project_only": "  Mostly, about 80% of the time  "})
    assert record.field("costs.equipment_project_only").value == "Mostly, about 80% of the time"
    with pytest.raises(IntakeError):
        _manual({}, {"costs.equipment_project_only": "x" * 301})


def test_every_option_has_a_readable_label_sent_with_its_field() -> None:
    for field in intake_fields():
        assert set(field["option_labels"]) == set(field["options"]), field["field"]
        assert all(label and "_" not in label for label in field["option_labels"].values())
