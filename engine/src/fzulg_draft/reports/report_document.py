"""The report as one document: the application text first, the consultant's notes on the last page.

This HTML is what the reports page shows and the consultant edits, and what the PDF, Word and Markdown
downloads are made from. It uses only h1, h2, h3, p, strong, em, ul, li and table, plus a few `doc-*` classes,
so a rich-text editor keeps its structure and `pdf_export.py` can lay it out the same way every time.

The application part speaks as the applicant, for the BSFZ: no client quotes, no ratings, no prompts.
It holds only what the brief asks for: title and summary, the technical uncertainty, the qualifying
activities, eligible costs with the indicative credit, and a notes page on what to verify (which starts on
a new page and is removed before submitting). Confidence ratings, the client's own sentences and the full
record stay in the record and the Markdown export.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from html import escape as _escape

from fzulg_draft.records.extraction_check import unused_euro_amounts
from fzulg_draft.records.extraction_result import ExtractionResult
from fzulg_draft.records.result_types import Activity, Draft, Section
from fzulg_draft.reports.application_draft import GAPS
from fzulg_draft.reports.phrasing import (
    approach_object,
    business_clause,
    company_voice,
    competing_requirements,
    contractor_sentence,
    objective,
    open_question,
)
from fzulg_draft.reports.text_helpers import (
    count_word,
    format_pct,
    month_year,
    person_months,
    plain_number,
    team_noun,
    year_list,
)
from fzulg_draft.rules.requirements import RequirementResult, check_requirements, load_requirements
from fzulg_draft.rules.requirements import Status as RStatus
from fzulg_draft.rules.rules_loader import load_settings
from fzulg_draft.rules.tax_credit import format_eur


def escape(text: str) -> str:
    """Escape <, > and & for element text (no attribute values are written from client text)."""
    return _escape(text, quote=False)


KICKER = "Application for BSFZ certification · FZulG · first draft"
NOTES_TITLE = "Notes for the consultant"
SECTION_NUMBERS = {"summary": 1, "uncertainty": 2, "activities": 3, "costs": 4, "hold": 1}
DOC_TITLES = {
    "summary": "Project summary",
    "uncertainty": "Technical uncertainty",
    "activities": "Qualifying R&D activities",
    "costs": "Eligible costs and estimated tax credit",
    "hold": "Draft held: this does not look like R&D as described",
}


def document_html(
    draft: Draft, record: ExtractionResult | None = None, record_notes: Sequence[str] = ()
) -> str:
    """The whole report as HTML: the four parts of the application, then one page of notes.

    Only what the brief asks for: title and summary, technical uncertainty, R&D activities, eligible costs
    with the indicative credit, and notes on what to verify.
    """
    parts = [*_cover(draft, record)]
    for section in draft.sections:
        parts.extend(_section(draft, section, record))
    parts.extend(_notes(draft, record, record_notes))
    return "".join(parts)


# --- application ------------------------------------------------------------------------------------


def _cover(draft: Draft, record: ExtractionResult | None) -> list[str]:
    """Label, title, the facts line and four figure tiles."""
    enquiry, costs = draft.enquiry, draft.costs
    city = record.field("company.city").value if record else None
    facts = [enquiry.company_name, *([str(city)] if city else [])]
    facts += [f"project start {month_year(enquiry.project_start)}", f"claim year(s) {year_list(costs.years)}"]
    parts = [
        f'<p class="doc-kicker">{escape(KICKER)}</p>',
        f"<h1>{escape(draft.title)}</h1>",
        f'<p class="doc-sub">{escape(" · ".join(facts))}</p>',
    ]
    if not draft.held:
        fte = plain_number(enquiry.team_size * enquiry.time_share_pct / 100)
        credit = costs.credit_per_year_eur if len(costs.years) == 1 else costs.credit_total_eur
        tiles = [
            (month_year(enquiry.project_start), "Project start"),
            (f"{fte} FTE", "R&D team"),
            (format_eur(costs.capped_eligible_eur), "Eligible costs per year"),
            (format_eur(credit), f"Estimated credit {year_list(costs.years)}"),
        ]
        cells = "".join(f"<td><strong>{escape(v)}</strong><br>{escape(label)}</td>" for v, label in tiles)
        parts.append(f'<table class="doc-kpis"><tr>{cells}</tr></table>')
    return parts


def _heading(key: str) -> str:
    return f"<h2>{SECTION_NUMBERS[key]} {escape(DOC_TITLES[key])}</h2>"


def _section(draft: Draft, section: Section, record: ExtractionResult | None) -> list[str]:
    parts = [_heading(section.key)]
    if section.key == "summary":
        parts.append(f"<p>{escape(_summary(draft, section, record))}</p>")
    elif section.key == "activities":
        parts += _work_packages(draft)
    elif section.key == "costs":
        parts += _costs(draft, section, record)
    elif (
        section.key == "uncertainty" and section.paragraphs
    ):  # the open question stands out: the BSFZ judges it
        first, *rest = section.paragraphs
        parts.append(f'<p class="doc-key">{escape(first)}</p>')
        parts += [f"<p>{escape(text)}</p>" for text in rest]
    else:  # hold
        parts += [f"<p>{escape(text)}</p>" for text in section.paragraphs]
    return parts


def _summary(draft: Draft, section: Section, record: ExtractionResult | None) -> str:
    """One paragraph: who applies, the aim, what is new (if given), how, with whom, since when and who."""
    e = draft.enquiry
    city = record.field("company.city").value if record else None
    about = ", ".join([*([str(city)] if city else []), f"{e.employees} employees"])
    business = business_clause(e.business_description.strip().rstrip("."))
    sentences = [
        f"{e.company_name} ({about}) {business}" if business[:1].islower() else f"{e.company_name} ({about})",
    ]
    if not business[:1].islower():
        sentences.append(business)
    goal = objective(e.problem).strip().rstrip(".")
    sentences.append(f"The aim of the project is {goal[:1].lower()}{goal[1:]}")
    if e.novelty and e.novelty.strip() != e.beyond_routine.strip():  # else section 2 already says it
        sentences.append(f"What is new: {e.novelty.strip().rstrip('.')}")
    if e.approach:
        sentences.append(company_voice(e.approach).strip().rstrip("."))
    partner = contractor_sentence(e.contractor_description) if e.contractor_costs_eur else None
    if partner:
        sentences.append(partner.rstrip("."))
    team = [p for p in section.paragraphs if p.startswith("The project started")]
    text = ". ".join(sentences) + "."
    return f"{text} {team[0]}" if team else text


# Activity rows in the order work is done. 'feasibility' is the open question itself (section 2), so it gets
# a row only when the enquiry states no uncertainty; 'evaluation' merges into the comparison if there is one.
ROW_ORDER = (
    "requirements",
    "algorithm-development",
    "experimental-testing",
    "compare-methods",
    "contract-research",
    "evaluation-documentation",
    "feasibility",
)


def _work_packages(draft: Draft) -> list[str]:
    """Each activity described for this project from the record, with what it is based on."""
    e = draft.enquiry
    found = {a.id: a for a in draft.activities}
    question = open_question(e.uncertainty) if e.uncertainty else None
    conflict = competing_requirements(question[0]) if question else None
    limit = conflict[1] if conflict else None
    thing = approach_object(e.approach) if e.approach else None
    the_thing = _definite(thing) if thing else None
    equipment = (
        e.equipment_description.strip().rstrip(".") if 0 < len(e.equipment_description.split()) <= 5 else ""
    )
    skip = {"feasibility"} if e.uncertainty else set()
    if "compare-methods" in found and found["compare-methods"].supported:
        skip.add("evaluation-documentation")
    rows = ["<tr><th>No.</th><th>Activity</th><th>Description</th><th>Based on</th></tr>"]
    number = 0
    for key in ROW_ORDER:
        activity = found.get(key)
        if activity is None or key in skip:
            continue
        description, basis = _row(key, activity, thing, the_thing, limit, equipment, e.contractor_description)
        number += 1
        rows.append(
            f"<tr><td>{number}</td><td>{escape(activity.title)}</td><td>{escape(description)}</td>"
            f"<td>{escape(basis)}</td></tr>"
        )
    effort = (
        f"Total effort: about {person_months(e.team_size, e.time_share_pct)} person-months a year "
        f"({count_word(e.team_size).lower()} {team_noun(e.team_roles)} at about "
        f"{plain_number(e.time_share_pct)}% of their time)."
    )
    return [
        '<table class="doc-wp">' + "".join(rows) + "</table>",
        f'<p class="doc-basis">{escape(effort)}</p>',
    ]


def _row(  # noqa: PLR0917 - one description per activity type
    key: str,
    activity: Activity,
    thing: str | None,
    the_thing: str | None,
    limit: str | None,
    equipment: str,
    contractor: str,
) -> tuple[str, str]:
    """(description, based on) for one activity; the template text when the record gives nothing specific."""
    suggested = "Standard R&D step"
    if key == "requirements" and the_thing:
        extra = f", given that they must work with {limit}" if limit else ""
        return (
            f"Fix measurable targets and success criteria for {the_thing} before testing starts{extra}.",
            ("Uncertainty" if limit else suggested),
        )
    if key == "algorithm-development" and thing:
        extra = f" that work with {limit}" if limit else ""
        return f"Develop {thing}{extra}.", "Approach" + (", uncertainty" if limit else "")
    if key == "experimental-testing" and the_thing:
        where = f"the {equipment}" if equipment else "a test set-up"
        basis = "Approach, equipment" if equipment else "Approach"
        return f"Test {the_thing} on {where} to confirm or reject the working hypotheses.", basis
    if key == "compare-methods" and the_thing:
        return (
            f"Compare {the_thing} against the success criteria, select the most suitable and record the "
            "ones discarded, with the reasons.",
            "Approach",
        )
    if key == "contract-research":
        sentence = contractor_sentence(contractor)
        return (sentence or activity.description), "Contract research costs"
    return activity.description, ("Project description" if activity.supported else suggested)


def _definite(thing: str) -> str:
    """'three signal-processing methods' -> 'the three …'; 'a sensor' -> 'the sensor'."""
    first, _, rest = thing.partition(" ")
    if first.lower() in {"a", "an", "the"}:
        return f"the {rest}"
    return f"the {thing}"


def _costs(draft: Draft, section: Section, record: ExtractionResult | None = None) -> list[str]:
    if draft.held:
        return [f"<p>{escape(text)}</p>" for text in section.paragraphs]
    costs, enquiry, rules = draft.costs, draft.enquiry, draft.rules
    rows = ["<tr><th>Cost type</th><th>Annual amount</th><th>Share counted</th><th>Eligible</th></tr>"]
    rows += [
        f"<tr><td>{escape(line.label)}</td><td>{format_eur(line.input_eur)}</td>"
        f"<td>{format_pct(line.share)}</td><td>{format_eur(line.eligible_eur)}</td></tr>"
        for line in costs.lines
    ]
    rows.append(
        f'<tr class="doc-total"><td>Eligible costs per year</td><td></td><td></td>'
        f"<td>{format_eur(costs.eligible_eur)}</td></tr>"
    )
    if costs.cap_applied:
        rows.append(
            f"<tr><td>After the annual cap</td><td></td><td></td>"
            f"<td>{format_eur(costs.capped_eligible_eur)}</td></tr>"
        )
    size = "SME" if costs.sme else "not an SME"
    rows.append(
        f'<tr class="doc-rate"><td>Tax credit rate: {size}<br><em>{escape(_size_reason(draft))}</em></td>'
        f"<td></td><td>{format_pct(costs.rate)}</td><td></td></tr>"
    )
    years = year_list(costs.years)
    rows.append(
        f'<tr class="doc-credit"><td>Estimated tax credit per year ({years})</td><td></td><td></td>'
        f"<td>{format_eur(costs.credit_per_year_eur)}</td></tr>"
    )
    if len(costs.years) > 1:
        rows.append(
            f'<tr class="doc-credit"><td>Estimated tax credit, {len(costs.years)} years</td><td></td>'
            f"<td></td><td>{format_eur(costs.credit_total_eur)}</td></tr>"
        )
    shares = [line.share for line in costs.lines if line.key == "contract_research"]
    contract_share = format_pct(shares[0]) if shares else "70%"
    cap = ""
    if rules and not costs.cap_applied:
        cap = f"Below the {format_eur(rules.eligible_cap_eur)} annual cap. "
    same = "The same annual figures are used for each claim year. " if len(costs.years) > 1 else ""
    basis = (
        f"Personnel costs count in full, contract research at {contract_share}, and depreciation of "
        f"equipment used only for this project. {cap}{same}This is an indicative estimate: the BSFZ "
        "certifies the project, and the tax office sets the credit."
    )
    del enquiry
    parts = [
        '<table class="doc-costs">' + "".join(rows) + "</table>",
        f'<p class="doc-basis">{escape(basis)}</p>',
    ]
    missed = unused_amount_note(record, len(costs.years)) if record else None
    if missed:
        parts.append(f'<p class="doc-key">{escape(missed)}</p>')
    return parts


def unused_amount_note(record: ExtractionResult, claim_years: int) -> str | None:
    """A euro amount in the enquiry that no cost field took (e.g. a second year's personnel costs): the
    estimate uses one annual figure, so the total may be wrong until each year's costs are entered."""
    amounts = unused_euro_amounts(record.unused_numbers)
    if not amounts:
        return None
    named = " and ".join(dict.fromkeys(amounts))
    which = "possibly costs for another claim year" if claim_years > 1 else "possibly a cost"
    return (
        f"The enquiry also names {named} ({which}). It is not in this estimate: check it with the client and "
        "enter each year's costs before quoting a total."
    )


# An answer that says there is no group ("None", "No", "n/a", "Not part of a group ...").
_NO_GROUP = re.compile(r"^(?:none|no|n/?a|-+|not (?:part of |in )?(?:a |any )?group)(?!\w)", re.IGNORECASE)


def group_note(record: ExtractionResult, *, sme: bool) -> str | None:
    """The client says it belongs to a group: the SME test then counts the group's figures."""
    stated = record.field_or_missing("company.linked_companies").value
    if not stated or _NO_GROUP.match(str(stated).strip()):
        return None
    rate = " The 35% SME rate may not apply." if sme else ""
    return (
        f"The client belongs to a group (“{_sentence(str(stated)).rstrip('.')}”): the full SME test with the "
        f"group's staff, revenue and balance sheet decides the rate.{rate}"
    )


def _size_reason(draft: Draft) -> str:
    """Why the rate is 25% or 35%, from the brief's SME test: headcount and revenue."""
    e, rules = draft.enquiry, draft.rules
    if rules is None:
        return "SME" if draft.costs.sme else "not an SME"
    staff, revenue = rules.sme_employee_limit, format_eur(rules.sme_revenue_limit_eur)
    if draft.costs.sme:
        return (
            f"{e.employees} employees (fewer than {staff}) and revenue of {format_eur(e.annual_revenue_eur)} "
            f"(up to {revenue})"
        )
    return (
        f"{e.employees} employees and revenue of {format_eur(e.annual_revenue_eur)}: not both under the "
        f"limits of {staff} employees and {revenue}"
    )


# --- consultant notes ----------------------------------------------------------------------------------


def _notes(draft: Draft, record: ExtractionResult | None, record_notes: Sequence[str]) -> list[str]:
    """What is still to do before filing, as a plain to-do list: the item and how, no sources.

    - Ask / Confirm / Ignite / tax office: config/requirements_fzulg.toml checked against the record's field
      statuses (requirements.py); each row is the rule's plain `ask` line.
    - Strengthen the draft: the draft's own gaps and the screen's questions (config/screen.toml) that no
      row above already asks.
    - Check the estimate: config/rules_2026.toml [notes] (checklist.py): where the brief's simplified
      estimate rests on an assumption or differs from the law.
    The sources stay in the rule files and docs/RULES.md.
    """
    results = check_requirements(record) if record else _without_record(draft)
    bsfz = [r for r in results if r.requirement.stage == "bsfz"]
    fails = [r for r in results if r.status is RStatus.FAILS]
    ask = [r for r in bsfz if r.status is RStatus.MISSING]
    confirm = [r for r in bsfz if r.status is RStatus.CONFIRM]
    asked = {r.requirement.id for r in ask + confirm}
    covered_gaps = {GAPS[k] for k in ("title", "novelty", "criteria", "state_of_the_art", "why_not_routine")}
    strengthen = [
        escape(_sentence(g.removeprefix("[Consultant to add: ").removesuffix("]")))
        for s in draft.sections
        for g in s.gaps
        if g not in covered_gaps
    ] + [escape(q) for q in _new_questions(draft.questions, asked)]
    in_group = bool(record and group_note(record, sme=draft.costs.sme))
    estimate = [
        escape(c.text)
        for c in draft.checklist
        if c.group != "info"
        and not c.text.startswith(("Confirm that the company is liable", "As entered"))
        and not (in_group and c.key == "sme_full_test")  # the firm group note replaces the general check
    ]
    estimate = list(dict.fromkeys(estimate + [escape(n) for n in record_notes]))

    parts = [f'<h2 class="doc-notes">{escape(NOTES_TITLE)}</h2>']
    todo = [f"{len(ask)} to ask the client"]
    if confirm:
        todo.append(f"{len(confirm)} to confirm")
    todo.append(f"{len(estimate)} points in the estimate to check")
    summary = "Before filing: " + ", ".join(todo) + "."
    if record:
        client = [r for r in results if r.requirement.kind == "client"]
        covered = sum(r.status is RStatus.COVERED for r in client)
        summary += f" {covered} of {len(client)} items from the client are in."
    parts.append(f'<p class="doc-key">{escape(summary)}</p>')
    asking = ("Item", "What to ask")
    parts += _todo_table(
        "Does not meet a rule", ("Item", "What to do"), [_todo(r, _broken(r)) for r in fails]
    )
    parts += _todo_table("Ask the client", asking, _grouped(ask))
    parts += _todo_table("Confirm with the client", asking, [_todo(r, _read_as(r)) for r in confirm])
    parts += _todo_table("Strengthen the draft", ("What to add",), [(s,) for s in strengthen])
    intro = (
        "The estimate follows the brief's simplified rules and the client's own figures. Check these points "
        "before you quote an amount."
    )
    parts += _todo_table("Check the estimate", ("Point to check",), [(e,) for e in estimate], intro=intro)
    doing = ("Item", "What to do")
    filing = [_todo(r) for r in bsfz if r.status is RStatus.AT_FILING]
    parts += _todo_table("Ignite does when filing", doing, filing)
    later = [
        _todo(r) for r in results if r.requirement.stage == "finanzamt" and r.status is not RStatus.FAILS
    ]
    parts += _todo_table("After the certificate: claim at the tax office", doing, later)
    if record:
        parts.append(f'<p class="doc-basis">{escape(_origin(record))}</p>')
    return parts


Row = tuple[str, ...]  # escaped HTML cells of a to-do row; a 1-tuple ("<group>",) under a GROUP marker


def _grouped(results: Sequence[RequirementResult]) -> list[Row | str]:
    """The rows in short blocks, one per part of the application (Eligibility, Company, ...)."""
    rows: list[Row | str] = []
    for group in dict.fromkeys(r.requirement.group for r in results):
        rows.append(group)  # a plain string: a group label row
        rows += [_todo(r, _missing_detail(r)) for r in results if r.requirement.group == group]
    return rows


def _todo_table(title: str, header: Row, rows: Sequence[Row | str], *, intro: str = "") -> list[str]:
    """A to-do table in the report's own table style: a tick-box column, then the header's columns.
    A plain string in `rows` is a group label across the whole row (like the cost table's total row)."""
    if not rows:
        return []
    columns = len(header) + 1
    html = ["<tr><th></th>" + "".join(f"<th>{escape(h)}</th>" for h in header) + "</tr>"]
    for row in rows:
        if isinstance(row, str):
            html.append(f'<tr class="doc-group"><td colspan="{columns}">{escape(row)}</td></tr>')
        else:
            html.append("<tr><td></td>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>")
    lead = [f'<p class="doc-intro">{escape(intro)}</p>'] if intro else []
    return [f"<h3>{escape(title)}</h3>", *lead, '<table class="doc-todo">' + "".join(html) + "</table>"]


# Which rule each screen question belongs to: a question whose rule is already a row is not asked twice.
_QUESTION_RULE = {
    "uncertainty": "uncertainty",
    "novelty": "novelty",
    "systematic_approach": "criteria",
    "state_of_the_art": "not_routine",
    "routine": "not_routine",
    "commercial": "uncertainty",
}


def _new_questions(questions: Sequence[str], asked: set[str]) -> list[str]:
    by_text = {text: key for key, text in load_settings().screen.questions.items()}
    return [q for q in questions if _QUESTION_RULE.get(by_text.get(q, ""), "") not in asked]


def _todo(result: RequirementResult, detail: str = "") -> Row:
    """('<strong>Project period</strong> (project end missing)', 'The start and end month of ...')."""
    r = result.requirement
    label = re.sub(r" \((?:§[^)]*|question [a-e])\)", "", r.label)  # no legal or form references here
    if detail.strip(" ()").removesuffix(" missing").lower() == label.lower():
        detail = ""  # 'Equipment details (equipment details missing)' says nothing new
    return f"<strong>{escape(label)}</strong>{escape(detail)}", escape(r.ask)


def _broken(result: RequirementResult) -> str:
    return " (" + "; ".join(f"{f.label}: {_value(f.value)}" for f in result.open_fields) + ")"


def _read_as(result: RequirementResult) -> str:
    values = "; ".join(f"{f.label}: {_value(f.value)}" for f in result.open_fields)
    return f" (read from the enquiry, not stated: {values})"


def _missing_detail(result: RequirementResult) -> str:
    """' (project end missing)' when only some of a requirement's fields are missing."""
    requirement = result.requirement
    partial = len(requirement.fields) > 1 and len(result.open_fields) < len(requirement.fields)
    return " (" + ", ".join(f.label.lower() for f in result.open_fields) + " missing)" if partial else ""


def _value(value: object) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value).replace("_", " ")


def _without_record(draft: Draft) -> tuple[RequirementResult, ...]:
    """Without an intake record only Ignite's filing tasks and the tax-office steps can be listed."""
    e = draft.enquiry
    has = {
        "": True,
        "contractor": e.contractor_costs_eur > 0,
        "equipment": e.equipment_depreciation_eur > 0,
        "cooperation": False,  # not known without a record
        "sme": draft.costs.sme,
    }
    return tuple(
        RequirementResult(r, RStatus.AT_FILING)
        for r in load_requirements()
        if (r.kind == "filing" or r.stage == "finanzamt") and has[r.when]
    )


def _html_list(title: str, items: Sequence[str]) -> list[str]:
    """A titled list of items that are already escaped HTML (strong/em only)."""
    items = [item for item in items if item]
    if not items:
        return []
    heading = f"<h3>{escape(title)}</h3>" if title else ""
    return [heading + "<ul>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"]


def _short_source(source: str) -> str:
    if source.startswith("http"):
        page = source.rstrip("/").split("/")[-1]
        return {"bsfz": "Ignite BSFZ page", "forschungszulagengesetz": "Ignite FZulG page"}.get(page, page)
    return source


def _list(title: str, items: Iterable[str]) -> list[str]:
    items = [item for item in items if item]
    if not items:
        return []
    return [f"<h3>{escape(title)}</h3><ul>" + "".join(f"<li>{escape(i)}</li>" for i in items) + "</ul>"]


def _sentence(text: str) -> str:
    return text[:1].upper() + text[1:]


def _origin(record: ExtractionResult) -> str:
    p = record.provenance
    who = f", reviewed by {p.analyst}" if p.analyst else ""
    return f"Drafted from intake record {str(p.record_id)[:8]}{who}, {p.created_at:%d %B %Y}."
