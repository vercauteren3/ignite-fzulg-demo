"""What the BSFZ application needs, checked against the intake record by fixed rules (Lucas, 8 Dec:
"more rule based and deterministic instead of LLM guessing")."""

from __future__ import annotations

from datetime import UTC, datetime

from fzulg_draft.records.extraction_result import ExtractionResult, ReviewStatus
from fzulg_draft.records.field_guide import FIELD_GUIDE
from fzulg_draft.records.intake import IntakeForm, extract_sample, record_from_form
from fzulg_draft.rules.requirements import Status, check_requirements, load_requirements
from fzulg_draft.samples import load_sample_text


def _claude_record():  # type: ignore[no-untyped-def]
    return extract_sample(load_sample_text("musterfeld"), created_at=datetime(2026, 12, 8, tzinfo=UTC))


def _status(results, status: Status) -> set[str]:  # type: ignore[no-untyped-def]
    return {r.requirement.id for r in results if r.status is status}


def test_every_field_named_in_the_rules_exists_in_the_record() -> None:
    known = set(FIELD_GUIDE)
    for requirement in load_requirements():
        assert set(requirement.fields) <= known, requirement.id
        assert requirement.source_text  # every rule says where it comes from


def test_the_sample_record_is_checked_field_by_field() -> None:
    results = check_requirements(_claude_record())
    assert {"taxable", "title", "period", "novelty", "equipment_only", "other_funding", "work_plan",
            "criteria", "linked_companies", "elster",
            "fa_records"} <= _status(results, Status.MISSING)  # fmt: skip
    assert _status(results, Status.CONFIRM) == {
        "own_rnd",
        "company_details",
        "research_field",
        "form_of_work",
    }
    assert {
        "goal",
        "work",
        "uncertainty",
        "financial_frame",
        "contractor_work",
        "start_after_2020",
    } <= _status(results, Status.COVERED)
    assert _status(results, Status.AT_FILING) == {"confirmations", "german", "advisor", "closing",
                                                  "fa_application"}  # fmt: skip
    assert not _status(results, Status.FAILS)
    assert "cooperation" not in {r.requirement.id for r in results}  # working alone, no partners
    finanzamt = {r.requirement.id for r in results if r.requirement.stage == "finanzamt"}
    assert finanzamt == {"fa_application", "fa_sme", "fa_records"}  # SME: the +10 points must be applied for


def _with(record, **values):  # type: ignore[no-untyped-def]
    fields = [f.model_copy(update={"value": values[f.field], "status": ReviewStatus.ENTERED})
              if f.field in values else f for f in record.fields]  # fmt: skip
    return record.model_copy(update={"fields": fields})


def test_a_record_can_break_a_rule_outright() -> None:
    record = _with(_claude_record(), **{"project.project_type": "contract_research_for_others",
                                        "project.project_start": "2019-06"})  # fmt: skip
    results = check_requirements(record)
    assert {"own_rnd", "start_after_2020", "equipment_only"} <= _status(results, Status.FAILS)


def test_partners_bring_the_cooperation_rule() -> None:
    record = _with(_claude_record(), **{"funding_scan.collaboration": "national_partner"})
    assert "cooperation" in {r.requirement.id for r in check_requirements(record)}


def test_a_confirmed_inference_counts_as_covered() -> None:
    claude = _claude_record()
    values = {f.field: "" if f.value is None else (", ".join(map(str, f.value)) if isinstance(f.value, list)
              else str(f.value)) for f in claude.fields}  # fmt: skip
    confirm = [f.field for f in claude.fields if f.status is ReviewStatus.INFERRED]
    form = IntakeForm(country="Germany", scheme="FZulG", values=values, confirmed=confirm, analyst="LV")
    record = record_from_form(form, previous=claude, created_at=datetime(2026, 12, 8, 1, tzinfo=UTC))
    assert not _status(check_requirements(record), Status.CONFIRM)


def test_contractor_and_equipment_rules_apply_only_with_those_costs() -> None:
    record = _claude_record()
    fields = [f.model_copy(update={"value": 0}) if f.field in ("costs.contractor_costs_eur",
              "costs.equipment_depreciation_eur") else f for f in record.fields]  # fmt: skip
    ids = {r.requirement.id for r in check_requirements(record.model_copy(update={"fields": fields}))}
    assert not ids & {"contractor_work", "contractor_details", "equipment_only", "equipment_details"}


# --- the record's JSON holds the whole application (Lucas, 8 Dec: "everything in the json format needs to
# give answer to all things necessary for application and flag if its not in yet"). Every client fact is a
# record field; Ignite's own filing tasks are a checklist, never a gap. -----------------------------------


def test_the_record_lists_every_requirement_of_the_rule_file_once_in_order() -> None:
    record = _claude_record()
    assert [i.requirement for i in record.application] == [r.id for r in load_requirements()]
    for item in record.application:
        assert item.source and item.how and item.message, item.requirement
        assert set(item.values) == set(item.fields)
    cooperation = next(i for i in record.application if i.requirement == "cooperation")
    assert (cooperation.applies, cooperation.status) == (False, "not_applicable")  # working alone


def test_every_client_rule_has_fields_and_filing_rules_have_none() -> None:
    for r in load_requirements():
        assert bool(r.fields) == (r.kind == "client"), r.id


def test_every_field_serves_a_rule_the_estimate_or_the_draft() -> None:
    named = {f for r in load_requirements() for f in r.fields}
    other_uses = {  # the website form and scan, the cost estimate, the draft's facts
        "company.company_name", "company.city", "company.business_description", "company.employees",
        "company.annual_revenue_eur", "team.team_roles", "costs.contractor_costs_eur",
        "costs.equipment_depreciation_eur", "claim.claim_years",
    }  # fmt: skip
    for name in FIELD_GUIDE:
        if name.startswith(("contact.", "funding_scan.")):
            continue
        assert name in named | other_uses, name


def test_the_record_flags_what_is_missing() -> None:
    record = _claude_record()
    by_id = {i.requirement: i for i in record.application}
    assert by_id["title"].status == "missing" and by_id["title"].open_fields == ["project.project_title"]
    assert by_id["work_plan"].status == "missing" and by_id["work_plan"].open_fields == ["project.work_plan"]
    assert by_id["goal"].status == "covered" and by_id["goal"].values["project.problem"]
    assert not record.application_complete
    assert set(record.application_open) == {
        i.requirement for i in record.application if i.stage == "bsfz" and i.applies and i.status not in
        ("covered", "at_filing")
    }  # fmt: skip


def test_filing_tasks_are_never_open() -> None:
    record = _claude_record()
    filing = [i for i in record.application if i.requirement in ("german", "advisor", "fa_application")]
    assert {i.status for i in filing} == {"at_filing"}
    assert not {i.requirement for i in filing} & set(record.application_open)


def test_a_stated_no_covers_the_rule() -> None:
    record = _with(_claude_record(), **{"company.linked_companies": "none"})
    assert "linked_companies" in _status(check_requirements(record), Status.COVERED)


def test_partners_bring_the_cooperation_rule_and_read_project_partners() -> None:
    record = _with(_claude_record(), **{"funding_scan.collaboration": "national_partner"})
    cooperation = next(r for r in check_requirements(record) if r.requirement.id == "cooperation")
    assert cooperation.requirement.fields == ("project.partners",)
    assert cooperation.status is Status.MISSING


def test_the_application_is_complete_when_every_requirement_that_applies_is_covered() -> None:
    claude = _claude_record()
    filled = {name: "x" for r in load_requirements() for name in r.fields
              if FIELD_GUIDE[name][2] in ("text", "textarea")}  # fmt: skip
    filled |= {"company.taxable_in_germany": "yes", "company.elster_certificate": "yes",
               "team.time_records": "yes", "costs.equipment_project_only": "yes",
               "project.project_type": "own_project", "funding_scan.collaboration": "alone",
               "project.project_start": "2025-03", "project.project_end": "2027-12",
               "costs.cost_year": "2026", "team.team_size": "4", "team.time_share_pct": "60",
               "costs.personnel_costs_eur": "280000", "costs.other_public_funding": "none"}  # fmt: skip
    confirm = [f.field for f in claude.fields if f.status.needs_confirmation]
    form = _form(claude, values=filled, confirmed=confirm)
    record = record_from_form(form, previous=claude, created_at=datetime(2026, 12, 8, 1, tzinfo=UTC))
    assert record.application_open == []
    assert record.application_complete


def _form(claude, **extra):  # type: ignore[no-untyped-def]
    values = {f.field: "" if f.value is None else (", ".join(map(str, f.value)) if isinstance(f.value, list)
              else str(f.value)) for f in claude.fields}  # fmt: skip
    return IntakeForm(country="Germany", scheme="FZulG", values=values | extra.pop("values", {}), **extra)


def test_docs_rules_md_is_written_from_the_rule_files() -> None:
    """docs/RULES.md lists every rule with its source; regenerate with `python -m fzulg_draft.rules.rules_doc`."""
    from pathlib import Path  # noqa: PLC0415

    from fzulg_draft.rules.rules_doc import render  # noqa: PLC0415

    doc = Path(__file__).parents[1] / "docs" / "RULES.md"
    assert doc.read_text(encoding="utf-8") == render()
    for r in load_requirements():
        assert f"(`{r.id}`)" in doc.read_text(encoding="utf-8")


NEW_FIELDS = (
    "company.elster_certificate", "company.linked_companies", "company.figures_3_years",
    "project.earlier_bsfz_decision", "project.success_criteria", "project.beyond_routine",
    "project.work_plan", "project.horizon_keywords", "project.partners", "team.time_records",
    "costs.contractor_details", "costs.equipment_details",
)  # fmt: skip


def test_the_schema_has_every_field_the_rules_need() -> None:
    assert set(NEW_FIELDS) <= set(FIELD_GUIDE)
    assert "project.alternatives_tested" not in FIELD_GUIDE
    assert "company.federal_state" not in FIELD_GUIDE


# --- final review fixes ----------------------------------------------------------------------------------


def _old_record(fmt: str) -> dict:  # type: ignore[type-arg]
    """The confirmed sample as an older format saved it: no new fields; format 7 had typed answers."""
    claude = _claude_record()
    confirm = [f.field for f in claude.fields if f.status.needs_confirmation]
    record = record_from_form(_form(claude, confirmed=confirm), previous=claude,
                              created_at=datetime(2026, 12, 8, 1, tzinfo=UTC))  # fmt: skip
    data = record.model_dump(mode="json")
    data["fields"] = [f for f in data["fields"] if f["field"] not in NEW_FIELDS]
    data["provenance"]["format_version"] = f"intake-record/{fmt}"
    if fmt == "6":
        for key in ("application", "application_open", "application_complete"):
            del data[key]
    else:  # format 7: items without kind, with an answer, and the old not_in_yet status
        for item in data["application"]:
            del item["kind"]
            item["answer"] = None
            if item["status"] == "at_filing":
                item["status"] = "not_in_yet"
        data["application_answers"] = {"work_plan": "WP1"}
    return data


def test_a_report_is_built_from_a_format_6_record() -> None:
    from fzulg_draft.reports.record_report import report_view  # noqa: PLC0415

    old = ExtractionResult.model_validate(_old_record("6"))
    view = report_view(old, today="2026-12-08", override_hold=False)
    assert view["html"]
    assert "work_plan" in old.application_open  # worked out again on load


def test_a_format_7_record_loads_and_its_application_is_worked_out_again() -> None:
    old = ExtractionResult.model_validate(_old_record("7"))
    by_id = {i.requirement: i for i in old.application}
    assert by_id["german"].status == "at_filing"
    assert by_id["work_plan"].status == "missing"  # typed answers are not record fields


def test_no_elster_certificate_is_still_open() -> None:
    record = _with(_claude_record(), **{"company.elster_certificate": "no"})
    assert "elster" in _status(check_requirements(record), Status.MISSING)


def test_no_time_records_breaks_the_rule() -> None:
    record = _with(_claude_record(), **{"team.time_records": "no"})
    assert "fa_records" in _status(check_requirements(record), Status.FAILS)
