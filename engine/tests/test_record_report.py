"""Step 5: the report is made from the final record only, by the same engine as every other draft."""

from __future__ import annotations

from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from fzulg_draft.records.enquiry import YesNoUnknown, validate_enquiry
from fzulg_draft.records.extraction_result import ExtractionResult, ReviewStatus
from fzulg_draft.records.intake import IntakeForm, extract_sample, record_from_form
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.record_report import (
    ReportError,
    enquiry_from_record,
    report_from_record,
    report_view,
)
from fzulg_draft.rules.rules_loader import load_settings
from fzulg_draft.samples import load_sample, load_sample_text

WHEN = datetime(2026, 12, 8, 17, 0, tzinfo=UTC)
TODAY = date(2026, 12, 8)
SETTINGS = load_settings()


def _raw(value: object) -> str:
    if value is None:
        return ""
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _reviewed(other: dict[str, str] | None = None, **changes: str) -> ExtractionResult:
    """Claude's sample record after the analyst confirmed every inferred value."""
    claude = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    values = {f.field: _raw(f.value) for f in claude.fields} | changes
    confirm = [f.field for f in claude.fields if f.status is ReviewStatus.INFERRED]
    form = IntakeForm(country="Germany", scheme="FZulG", values=values, confirmed=confirm, other=other or {})
    return record_from_form(form, previous=claude, created_at=WHEN)


def _manual(**values: str) -> ExtractionResult:
    base = {
        "company.company_name": "Musterfeld Sensorik GmbH",
        "company.business_description": "Makes vibration sensors for industrial pumps.",
        "company.employees": "85",
        "company.annual_revenue_eur": "14000000",
        "project.problem": "A sensor that warns of bearing damage weeks before a pump fails.",
        "project.project_start": "2025-03",
        "team.team_size": "4",
        "team.time_share_pct": "60",
        "costs.personnel_costs_eur": "280000",
        "claim.claim_years": "2026",
    }
    form = IntakeForm(country="Germany", scheme="FZulG", values=base | values)
    return record_from_form(form, created_at=WHEN)


def test_the_sample_record_gives_the_same_draft_as_the_sample_enquiry() -> None:
    from_record = report_from_record(_reviewed(), SETTINGS, today=TODAY).draft
    # The hand-made sample restates the brief as 'what is new'; the enquiry itself does not say it, so the
    # record has it missing. Compared without it, the engine reaches the same result from both.
    sample = load_sample("musterfeld") | {"novelty": ""}
    direct = build_draft(validate_enquiry(sample, today=TODAY), SETTINGS, today=TODAY)
    assert from_record.costs.credit_total_eur == direct.costs.credit_total_eur == Decimal(117250)
    assert from_record.screen.verdict == direct.screen.verdict


def test_the_record_maps_onto_the_engines_enquiry() -> None:
    enquiry, _ = enquiry_from_record(_reviewed(), today=TODAY)
    assert enquiry.company_name == "Musterfeld Sensorik GmbH"
    assert enquiry.project_start == date(2025, 3, 1)
    assert enquiry.claim_years == (2026,)
    assert enquiry.contractor_costs_eur == Decimal(50000)
    assert enquiry.equipment_description == "test rig"
    assert enquiry.taxable_in_germany is YesNoUnknown.UNKNOWN  # missing in the enquiry


def test_a_record_with_unconfirmed_values_makes_no_report() -> None:
    claude = extract_sample(load_sample_text("musterfeld"), created_at=WHEN)
    with pytest.raises(ReportError) as error:
        report_from_record(claude, SETTINGS, today=TODAY)
    assert "record" in error.value.errors


def test_wbso_is_not_drafted_by_this_engine() -> None:
    record = _manual().model_copy(update={"country": "Netherlands", "scheme": "WBSO"})
    with pytest.raises(ReportError) as error:
        report_from_record(record, SETTINGS, today=TODAY)
    assert "scheme" in error.value.errors


def test_a_missing_fact_the_draft_needs_is_named_by_its_record_field() -> None:
    with pytest.raises(ReportError) as error:
        report_from_record(_manual(**{"company.employees": ""}), SETTINGS, today=TODAY)
    assert "company.employees" in error.value.errors


def test_a_rule_the_engine_refuses_is_named_by_its_record_field() -> None:
    with pytest.raises(ReportError) as error:
        report_from_record(_manual(**{"claim.claim_years": "2019"}), SETTINGS, today=TODAY)
    assert "claim.claim_years" in error.value.errors


def test_costs_not_given_count_as_zero_and_say_so() -> None:
    report = report_from_record(_manual(), SETTINGS, today=TODAY)
    assert report.draft.enquiry.contractor_costs_eur == 0
    assert any("Contract research per year" in note and "0" in note for note in report.notes)


def test_an_other_answer_is_used_in_the_report_and_flagged_as_typed_by_the_analyst() -> None:
    record = _reviewed(
        other={"company.taxable_in_germany": "Only the German branch is taxable"},
        **{"company.taxable_in_germany": ""},
    )
    report = report_from_record(record, SETTINGS, today=TODAY)
    assert report.draft.enquiry.taxable_in_germany is YesNoUnknown.UNKNOWN  # the tax rules cannot read it
    markdown = report.markdown
    assert "Only the German branch is taxable" in markdown
    assert "typed by the analyst" in markdown


def test_the_report_names_its_record_and_what_is_still_missing() -> None:
    record = _reviewed()
    markdown = report_from_record(record, SETTINGS, today=TODAY).markdown
    assert record.provenance.record_id in markdown
    assert "Project end" in markdown  # a question for the client
    assert "No AI was used" not in markdown  # Claude read the facts
    assert "claude-opus" in markdown


def test_a_record_typed_by_hand_still_says_no_ai_was_used() -> None:
    assert "No AI was used" in report_from_record(_manual(), SETTINGS, today=TODAY).markdown


def test_the_page_gets_html_markdown_and_the_amount() -> None:
    view = report_view(_reviewed().model_dump(mode="json"), today=TODAY.isoformat())
    assert view["amount"] == float(
        report_from_record(_reviewed(), SETTINGS, today=TODAY).draft.costs.credit_total_eur
    )
    assert view["html"].startswith('<p class="doc-kicker">')
    assert "Notes for the consultant" in view["html"]
    assert view["markdown"].startswith("# ")


def test_html_escapes_what_the_client_wrote() -> None:
    record = _manual(**{"company.company_name": "<script>alert(1)</script> GmbH"})
    html = report_view(record.model_dump(mode="json"), today=TODAY.isoformat())["html"]
    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_the_same_record_always_gives_the_same_report() -> None:
    record = _reviewed()
    first = report_from_record(record, SETTINGS, today=TODAY).markdown
    assert report_from_record(record, SETTINGS, today=TODAY).markdown == first


def test_scan_answers_in_the_report_read_as_words_not_codes() -> None:
    markdown = report_from_record(_reviewed(), SETTINGS, today=TODAY).markdown
    assert "What is the project about?: Research and development (from the enquiry)" in markdown
    assert "Project stage: In progress" in markdown
    assert "research_development" not in markdown


def test_an_unused_euro_amount_is_named_in_the_costs_and_the_notes() -> None:
    # Ostsee: "€190,000 in 2025, and we expect €210,000 in 2026" - the record holds one annual figure.
    record = _manual(**{"claim.claim_years": "2025, 2026"}).model_copy(
        update={"unused_numbers": ["€210,000", "30 minutes", "4"]}
    )
    report = report_from_record(record, SETTINGS, today=TODAY)
    line = next(n for n in report.notes if "€210,000" in n)
    assert "not in this estimate" in line
    assert "each year's costs" in line
    assert "30 minutes" not in line  # only euro amounts
    costs = report.html.split("doc-costs", 1)[1].split("<h2", 1)[0]
    assert "€210,000" in costs


def test_no_unused_amount_note_without_one() -> None:
    report = report_from_record(_manual(), SETTINGS, today=TODAY)
    assert not any("not in this estimate" in n for n in report.notes)


def test_a_stated_group_gives_a_firm_sme_note_instead_of_the_soft_one() -> None:
    record = _manual(**{"company.linked_companies": "We belong to a Danish packaging group."})
    report = report_from_record(record, SETTINGS, today=TODAY)
    assert any(n.startswith("The client belongs to a group") for n in report.notes)
    notes_page = report.html.split("doc-notes", 1)[1]
    assert "The client belongs to a group" in notes_page
    assert "SME status here uses headcount and revenue only" not in notes_page


def test_without_a_group_the_general_sme_check_stays() -> None:
    report = report_from_record(_manual(), SETTINGS, today=TODAY)
    assert not any(n.startswith("The client belongs to a group") for n in report.notes)
    assert "SME status here uses headcount and revenue only" in report.html


@pytest.mark.parametrize(
    "answer",
    ["None", "none", "No", "n/a", "Not part of a group", "not part of a group, family owns it directly", "-"],
)
def test_a_no_group_answer_gives_no_group_note(answer: str) -> None:
    report = report_from_record(_manual(**{"company.linked_companies": answer}), SETTINGS, today=TODAY)
    assert not any(n.startswith("The client belongs to a group") for n in report.notes)
    assert "SME status here uses headcount and revenue only" in report.html
