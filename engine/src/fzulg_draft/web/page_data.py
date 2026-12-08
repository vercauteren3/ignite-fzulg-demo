"""What each page shows, without the web framework: the form's questions, the sample values, the queue
rows and the review page's data.

The local web app (`web/app.py`) and the browser version (`artifact/`) both use this module, so they show
the same questions, labels and figures.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from fzulg_draft.records.database import StoredEnquiry
from fzulg_draft.records.enquiry import MAX_YEARS_BACK, TEXT_FIELDS, validate_enquiry
from fzulg_draft.reports.export import Table, activity_line, cost_table, unique_evidence
from fzulg_draft.records.result_types import VERDICT_LABELS, Draft, Evidence, Section, Status, Verdict
from fzulg_draft.rules.rules_loader import CostRules
from fzulg_draft.samples import load_sample
from fzulg_draft.rules.tax_credit import format_eur
from fzulg_draft.reports.text_helpers import MONTHS, format_pct, year_list
from fzulg_draft.web.form_input import enquiry_to_form

# Colour tone per rating and verdict. Each chip also shows its text label: colour is never the only signal.
STATUS_TONES: dict[Status, str] = {Status.STRONG: "good", Status.NEEDS_REVIEW: "warn", Status.WEAK: "bad"}
VERDICT_TONES: dict[Verdict, str] = {
    Verdict.LIKELY_RND: "good",
    Verdict.NEEDS_REVIEW: "warn",
    Verdict.LIKELY_ROUTINE: "bad",
    Verdict.NOT_ELIGIBLE: "bad",
}
# The four sections rated in the queue, with their column headings.
QUEUE_SECTIONS: dict[str, str] = {
    "summary": "Summary",
    "uncertainty": "Uncertainty",
    "activities": "Activities",
    "costs": "Costs",
}
SAMPLE_NOTES: dict[str, str] = {
    "musterfeld": "the sample enquiry from the challenge brief (fictional)",
    "website": "a routine example, a website redesign (fictional)",
}
# What "Client said" shows for a section without quotes.
EMPTY_QUOTE_NOTES: dict[str, str] = {
    "summary": "This section repeats the client's own answers from the form.",
    "activities": "Each work package on the left quotes the client sentence it is based on.",
    "costs": "The figures come from the amounts entered in the form.",
}
NO_QUOTES = "No client sentence is quoted for this section."
YES_NO_UNKNOWN = (("yes", "Yes"), ("no", "No"), ("unknown", "Not known"))
_GERMAN_LETTERS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


@dataclass(frozen=True)
class FormField:
    """One question on the enquiry form. `name` is the Enquiry field it fills."""

    name: str
    label: str
    hint: str
    kind: str = "text"  # "text" | "textarea" | "select" | "month"
    inputmode: str = ""
    rows: int = 0
    options: tuple[tuple[str, str], ...] = ()
    default: str = ""


@dataclass(frozen=True)
class FormGroup:
    title: str
    fields: tuple[FormField, ...]


@dataclass(frozen=True)
class SectionView:
    """A draft section with what the review page shows beside it."""

    section: Section
    quotes: tuple[Evidence, ...]
    activities: tuple[str, ...]
    table: Table | None
    empty_note: str


@dataclass(frozen=True)
class QueueRow:
    id: int
    company: str
    entered: str
    verdict: Verdict
    credit: str
    ratings: tuple[Status | None, ...]  # one per QUEUE_SECTIONS key; None = not drafted (held)


def form_groups(rules: CostRules) -> tuple[FormGroup, ...]:
    """The enquiry form, question by question, with a one-line hint under each."""
    amount = "numeric"
    return (
        FormGroup(
            "Company",
            (
                FormField("company_name", "Company name", "The legal name, including GmbH, AG or similar."),
                FormField(
                    "business_description",
                    "What does the company do?",
                    "Where it is based and what it makes or sells.",
                    kind="textarea",
                    rows=2,
                ),
                FormField(
                    "taxable_in_germany",
                    "Taxable in Germany?",
                    "Only companies that pay tax in Germany can claim the Forschungszulage.",
                    kind="select",
                    options=(("", "Choose…"), *YES_NO_UNKNOWN),
                ),
                FormField(
                    "employees",
                    "Employees",
                    f"Headcount. Used for the SME test (fewer than {rules.sme_employee_limit}).",
                    inputmode=amount,
                ),
                FormField(
                    "annual_revenue_eur",
                    "Annual revenue (€)",
                    f"Used for the SME test (at most {format_eur(rules.sme_revenue_limit_eur)}). "
                    "Type it any way, e.g. 14.000.000 €.",
                    inputmode=amount,
                ),
            ),
        ),
        FormGroup(
            "Project",
            (
                FormField(
                    "project_title",
                    "Working title (optional)",
                    "Leave it empty and a working title is taken from the problem below.",
                ),
                _text_field("problem", "The goal, in the client's own words."),
                _text_field("uncertainty", "What could fail technically? What is not known yet?"),
                _text_field(
                    "novelty", "New compared with existing products or methods, not only new to the company."
                ),
                _text_field("approach", "Experiments, prototypes, test rigs, methods being compared."),
                _text_field(
                    "success_criteria", "Measurable targets, e.g. accuracy, speed, cost, energy use."
                ),
                _text_field(
                    "beyond_routine", "Why existing knowledge or routine engineering cannot solve it."
                ),
                FormField(
                    "project_start", "Project start", "Month and year the project began.", kind="month"
                ),
            ),
        ),
        FormGroup(
            "Team",
            (
                FormField(
                    "team_size", "People on the project", "How many people work on it.", inputmode=amount
                ),
                FormField(
                    "time_share_pct",
                    "Share of their time (%)",
                    "Average share of their working time spent on the project, e.g. 60.",
                    inputmode="decimal",
                ),
                FormField("team_roles", "Their roles (optional)", "For example: engineers."),
            ),
        ),
        FormGroup(
            "Costs per year",
            (
                FormField(
                    "personnel_costs_eur",
                    "Personnel costs (€ per year)",
                    "Salary costs of the people on the project, e.g. 280.000 €.",
                    inputmode=amount,
                ),
                FormField(
                    "contractor_costs_eur",
                    "Contract research (€ per year)",
                    f"Fees for research done on the client's behalf. "
                    f"{format_pct(rules.contractor_share)} of it counts.",
                    inputmode=amount,
                ),
                _text_field("contractor_description", "Who they are and which research they do.", rows=2),
                FormField(
                    "equipment_depreciation_eur",
                    "Equipment depreciation (€ per year)",
                    "Yearly depreciation on equipment used in the project.",
                    inputmode=amount,
                ),
                _text_field("equipment_description", "What the equipment is, e.g. a test rig.", rows=2),
                FormField(
                    "equipment_exclusive",
                    "Equipment used only for this project?",
                    "Depreciation counts only for equipment used solely for this project.",
                    kind="select",
                    options=YES_NO_UNKNOWN,
                    default="unknown",
                ),
            ),
        ),
    )


def _text_field(name: str, hint: str, *, rows: int = 4) -> FormField:
    """A free-text question, labelled as in the draft's "Client said" quotes."""
    return FormField(name, TEXT_FIELDS[name], hint, kind="textarea", rows=rows)


def company_slug(name: str) -> str:
    """A file-name-safe form of a company name: 'Müller & Söhne GmbH' -> 'mueller-soehne-gmbh'."""
    plain = unicodedata.normalize("NFKD", name.translate(_GERMAN_LETTERS)).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:60].strip("-")
    return slug or "enquiry"


def sample_form_values(name: str, today: date) -> dict[str, str | list[str]]:
    """Form values for a demo enquiry. Claim years no longer claimable today become the current year."""
    data = load_sample(name)
    first = today.year - MAX_YEARS_BACK
    years = [year for year in data["claim_years"] if first <= year <= today.year] or [today.year]
    return enquiry_to_form(validate_enquiry({**data, "claim_years": years}, today=today))


def entered_label(moment: datetime, *, short: bool = False) -> str:
    """'8 December 2026, 10:00 UTC' ('8 Dec 2026, 10:00 UTC' if short), whatever the machine's locale."""
    utc = moment.astimezone(UTC)
    month = MONTHS[utc.month - 1]
    return f"{utc.day} {month[:3] if short else month} {utc.year}, {utc:%H:%M} UTC"


def queue_row(stored: StoredEnquiry, draft: Draft) -> QueueRow:
    ratings = {section.key: section.confidence for section in draft.sections}
    return QueueRow(
        id=stored.id,
        company=stored.enquiry.company_name,
        entered=entered_label(stored.created_at, short=True),
        verdict=draft.screen.verdict,
        credit="Held" if draft.held else format_eur(draft.costs.credit_per_year_eur),
        ratings=tuple(None if draft.held and key != "costs" else ratings.get(key) for key in QUEUE_SECTIONS),
    )


def review_data(draft: Draft, created_at: datetime) -> dict[str, Any]:
    """What the review page shows for a draft, besides the draft itself: banner, credit and sections."""
    verdict = VERDICT_LABELS[draft.screen.verdict]
    if draft.held:
        banner = f"Draft held. Screen result: {verdict}."
    elif draft.overridden:
        banner = f"Overridden by consultant: drafted although the screen says {verdict}."
    else:
        banner = f"Screen result: {verdict}."
    costs = draft.costs
    total = ""
    if len(costs.years) > 1:
        total = f"{format_eur(costs.credit_total_eur)} in total for {len(costs.years)} years."
    sections = tuple(
        SectionView(
            section=section,
            quotes=unique_evidence(section.evidence),
            activities=(
                tuple(activity_line(a) for a in draft.activities) if section.key == "activities" else ()
            ),
            table=cost_table(costs) if section.key == "costs" and not draft.held else None,
            empty_note=EMPTY_QUOTE_NOTES.get(section.key, NO_QUOTES),
        )
        for section in draft.sections
    )
    return {
        "draft": draft,
        "entered": entered_label(created_at),
        "years": year_list(costs.years),
        "banner": banner,
        "credit": format_eur(costs.credit_per_year_eur),
        "credit_total": total,
        "sections": sections,
    }
