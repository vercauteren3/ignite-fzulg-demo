"""Step 5: the report, made from the final intake record only.

The record (extraction_result.py) is turned into the engine's `Enquiry`, and the same engine that drafts
every application (screen, tax credit, activities, checklist) writes the draft. Nothing is read from
anywhere else, so the report can always be traced back to one record.

- Only a record that is ready (every inferred or check value confirmed or changed) makes a report.
- A fact the draft cannot do without (company, size, goal, start, team, claim years) must be filled in;
  the error names the record field, so the page can point at it.
- A cost not given counts as €0, and the report says so.
- An answer typed under 'Other' is used as written and flagged as typed by the analyst. Where a rule needs
  one of the listed options (taxable in Germany, equipment used only for the project), it counts as unknown,
  so the rules ask for it instead of guessing.
- Below the draft: where the facts come from (record id, code, Claude or the analyst), the funding-scan
  answers, what is still to ask the client, and the intake warnings.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import cache
from typing import Any

from pydantic import ValidationError

from fzulg_draft.records.enquiry import Enquiry, YesNoUnknown, validate_enquiry
from fzulg_draft.records.extraction_result import ExtractionResult, ReviewField
from fzulg_draft.records.field_guide import show_choice
from fzulg_draft.records.result_types import VERDICT_LABELS, Draft
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.export import Block, Bullets, Heading, Paragraph, blocks_markdown, draft_blocks
from fzulg_draft.reports.report_document import document_html, group_note, unused_amount_note
from fzulg_draft.rules.rules_loader import Settings, load_settings
from fzulg_draft.rules.tax_credit import format_eur

# Enquiry field -> record field. Every fact the engine reads comes from exactly one record field.
SOURCE: dict[str, str] = {
    "company_name": "company.company_name",
    "business_description": "company.business_description",
    "taxable_in_germany": "company.taxable_in_germany",
    "employees": "company.employees",
    "annual_revenue_eur": "company.annual_revenue_eur",
    "project_title": "project.project_title",
    "problem": "project.problem",
    "uncertainty": "project.uncertainty",
    "novelty": "project.novelty",
    "approach": "project.approach",
    "success_criteria": "project.success_criteria",
    "beyond_routine": "project.beyond_routine",
    "project_start": "project.project_start",
    "team_size": "team.team_size",
    "time_share_pct": "team.time_share_pct",
    "team_roles": "team.team_roles",
    "personnel_costs_eur": "costs.personnel_costs_eur",
    "contractor_costs_eur": "costs.contractor_costs_eur",
    "contractor_description": "costs.contractor",
    "equipment_depreciation_eur": "costs.equipment_depreciation_eur",
    "equipment_description": "costs.equipment",
    "equipment_exclusive": "costs.equipment_project_only",
    "claim_years": "claim.claim_years",
}
REQUIRED = (
    "company_name",
    "business_description",
    "employees",
    "annual_revenue_eur",
    "problem",
    "project_start",
    "team_size",
    "time_share_pct",
    "claim_years",
)
COSTS = ("personnel_costs_eur", "contractor_costs_eur", "equipment_depreciation_eur")
YES_NO = ("taxable_in_germany", "equipment_exclusive")


class ReportError(ValueError):
    """Why no report can be made yet, per record field ('section.field'), or 'record' / 'scheme'."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


@dataclass(frozen=True)
class RecordReport:
    record: ExtractionResult
    draft: Draft
    notes: tuple[str, ...]  # what the reader must know about the facts used (Other answers, costs at €0)
    blocks: tuple[Block, ...]

    @property
    def markdown(self) -> str:
        return blocks_markdown(self.blocks)

    @property
    def html(self) -> str:
        """The document the reports page edits: application pages, then the consultant notes page."""
        return document_html(self.draft, self.record, self.notes)


def enquiry_from_record(record: ExtractionResult, *, today: date) -> tuple[Enquiry, tuple[str, ...]]:
    """The engine's enquiry from the record, and notes on how facts were read. Raises ReportError."""
    errors: dict[str, str] = {}
    if not record.ready_for_report:
        errors["record"] = "Confirm or change the answers marked for checking first."
    if record.scheme != "FZulG":
        errors["scheme"] = f"This engine drafts FZulG (Germany) applications only, not {record.scheme}."
    fields = {name: record.field_or_missing(source) for name, source in SOURCE.items()}
    for name in REQUIRED:
        if fields[name].value is None:
            errors[SOURCE[name]] = f"{fields[name].label} is needed for the report: fill it in."
    if errors:
        raise ReportError(errors)

    notes: list[str] = []
    data: dict[str, Any] = {}
    for name, field in fields.items():
        if name in YES_NO:
            data[name] = _yes_no(field, notes)
        elif name in COSTS and field.value is None:
            data[name] = 0
            notes.append(f"{field.label} not given: counted as €0. Ask the client.")
        elif name == "project_start":
            data[name] = f"{field.value}-01"
        else:
            data[name] = field.value if field.value is not None else ""
    try:
        enquiry = validate_enquiry(data, today=today)
    except ValidationError as exc:
        raise ReportError(
            {SOURCE.get(str(e["loc"][0]), "record") if e["loc"] else "record": e["msg"] for e in exc.errors()}
        ) from exc
    return enquiry, tuple(notes)


def _yes_no(field: ReviewField, notes: list[str]) -> YesNoUnknown:
    if field.choice_other:
        notes.append(
            f"{field.label}: “{field.value}” (typed by the analyst under Other); "
            "the rules treat it as unknown until it is yes or no."
        )
        return YesNoUnknown.UNKNOWN
    return YesNoUnknown(field.value) if field.value in ("yes", "no") else YesNoUnknown.UNKNOWN


def report_from_record(
    record: ExtractionResult, settings: Settings, *, today: date, override_hold: bool = False
) -> RecordReport:
    """The draft for one record, with where its facts come from. Raises ReportError if it cannot be made."""
    enquiry, notes = enquiry_from_record(record, today=today)
    draft = build_draft(enquiry, settings, today=today, override_hold=override_hold)
    for field in record.fields:  # Other answers the rules do not read: still shown, still flagged
        if field.choice_other and field.field not in (SOURCE[n] for n in YES_NO):
            notes += (f"{field.label}: “{field.value}” (typed by the analyst under Other).",)
    for note in (group_note(record, sme=draft.costs.sme), unused_amount_note(record, len(draft.costs.years))):
        if note:
            notes += (note,)
    blocks = draft_blocks(draft, more=_origin(record, notes), footer=_footer(record, settings))
    return RecordReport(record, draft, notes, blocks)


def _origin(record: ExtractionResult, notes: tuple[str, ...]) -> list[Block]:
    p, run = record.provenance, record.run
    code = f"fzulg-draft {p.engine_version}" + (f" ({p.engine_commit})" if p.engine_commit else "")
    read = (
        f"Facts read from the enquiry by Claude ({run.model}), every quote and number checked by code, "
        "then reviewed by the analyst."
        if run.model
        else "Facts typed in by the analyst."
    )
    blocks: list[Block] = [
        Heading("Where the facts come from", 2),
        Paragraph(
            f"Intake record {p.record_id} ({p.format_version}), made {p.created_at:%Y-%m-%d %H:%M} UTC "
            f"by {code}. {read}"
        ),
    ]
    if notes:
        blocks += [Paragraph("Notes on the facts used:"), Bullets(notes)]
    scan = [f for f in record.fields if f.section == "funding_scan" and f.value is not None]
    if scan:
        blocks += [Paragraph("Funding scan:"), Bullets(tuple(_scan_line(f) for f in scan))]
    if record.questions_for_client:
        blocks += [Paragraph("Not known yet (ask the client):"), Bullets(tuple(record.questions_for_client))]
    if record.warnings:
        blocks += [Paragraph("Warnings from the intake:"), Bullets(tuple(record.warnings))]
    return blocks


def _scan_line(field: ReviewField) -> str:
    source = {"website_form": "client, on the website", "entered": "analyst"}.get(
        field.basis, "from the enquiry"
    )
    if field.choice_other:
        source = "typed by the analyst under Other"
    return f"{field.label.rstrip(':')}: {show_choice(field.value)} ({source})"


def _footer(record: ExtractionResult, settings: Settings) -> str | None:
    if not record.run.model:
        return None  # the engine's own line: no AI was used
    return (
        f"{settings.rules.label}. The draft text is written by rules and templates; "
        f"Claude ({record.run.model}) only read the facts from the enquiry."
    )


@cache
def _settings() -> Settings:
    return load_settings()


def report_view(
    record: ExtractionResult | dict[str, Any], *, today: str, override_hold: bool = False
) -> dict[str, Any]:
    """What the reports page shows: the draft as HTML and Markdown, the amount, and the notes."""
    report = report_from_record(
        ExtractionResult.model_validate(record),
        _settings(),
        today=date.fromisoformat(today),
        override_hold=override_hold,
    )
    costs = report.draft.costs
    return {
        "record_id": report.record.provenance.record_id,
        "title": report.draft.title,
        "verdict": VERDICT_LABELS[report.draft.screen.verdict],
        "held": report.draft.held,
        "amount": float(costs.credit_total_eur),
        "amount_eur": str(costs.credit_total_eur),  # exact, for storing
        "amount_per_year": float(costs.credit_per_year_eur),
        "amount_text": format_eur(costs.credit_total_eur),
        "notes": list(report.notes),
        "html": report.html,
        "markdown": report.markdown,
    }
