"""The draft builder: screen, costs and activities in, a first BSFZ draft out.

Every paragraph is one of the TEMPLATES below with its placeholders filled from the enquiry or the rules, or
one of the screen's fixed reasons. Every gap is a marked "[Consultant to add: ...]" prompt. Nothing else can
reach the draft, so it never states a technical fact the client did not give
(tests/test_application_draft.py checks this). Routine work and companies outside Germany are held:
no application text, only the reasons and the questions, unless the consultant chooses to draft anyway.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.records.result_types import (
    SECTION_TITLES,
    VERDICT_LABELS,
    Activity,
    CostEstimate,
    Draft,
    Evidence,
    Screen,
    Section,
    Status,
    Verdict,
)
from fzulg_draft.reports.phrasing import (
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
    split_sentences,
    team_noun,
    year_list,
)
from fzulg_draft.rules.checklist import build_checklist
from fzulg_draft.rules.rnd_screen import screen_enquiry
from fzulg_draft.rules.rules_loader import Settings
from fzulg_draft.rules.tax_credit import estimate_costs, format_eur
from fzulg_draft.rules.work_packages import map_activities

LOWER_OK = {"The", "A", "An", "Two", "Three", "Several"}
TEMPLATES: dict[str, str] = {
    "applicant": "Applicant: {company}. {business}",
    "applicant_does": "Applicant: {company}, which {business}",
    "goal": "Objective: {problem}",
    "novelty": "What is new: {novelty}",
    "approach": "Approach: {approach}",
    "team": (
        "The project started in {start}. {team} {roles} work on it, each for about {pct}% of their "
        "working time ({fte} full-time equivalents, about {pm} person-months a year)."
    ),
    "uncertainty_open": "At the start of the project it was not known {question}.",
    "uncertainty_open_more": "At the start of the project it was not known {question}. {more}",
    "uncertainty": "The open technical question: {uncertainty}",
    "uncertainty_conflict": (
        "Two requirements pull against each other: {target}, and this must work with {limit}. A method "
        "reliable enough for the first may need more than the second allows, and a method that fits the "
        "second may not be reliable enough. Whether any method meets both has to be found out by experiment."
    ),
    "no_uncertainty": "The enquiry does not yet state a technical uncertainty.",
    "investigation": "To answer this question systematically, {approach}",
    "investigation_plain": "The question is investigated systematically: {approach}",
    "criteria": "The result is judged by measurable criteria: {criteria}",
    "beyond_routine": "Existing knowledge and routine development do not settle the question: {routine}",
    "activities_intro": (
        "The work packages below follow from the enquiry. Supported ones are based on the client's own "
        "words; suggested ones need the client's confirmation."
    ),
    "cost_rule": (
        "Eligible costs = personnel costs + {share} of contract-research fees + depreciation on equipment "
        "used only for this project."
    ),
    "sme": (
        "{company} has {employees} employees and annual revenue of {revenue}, so it counts as an SME under "
        "the brief's test (fewer than {limit_employees} employees and revenue of at most {limit_revenue}): "
        "rate {rate}."
    ),
    "not_sme": (
        "{company} has {employees} employees and annual revenue of {revenue}, so it does not count as an SME "
        "under the brief's test (fewer than {limit_employees} employees and revenue of at most "
        "{limit_revenue}): rate {rate}."
    ),
    "cap": "Eligible costs of {eligible} exceed the annual cap, so {cap} is used.",
    "credit": "Indicative tax credit: {credit} per year for {years}.",
    "credit_total": "Indicative tax credit: {credit} per year, {total} in total for {years}.",
    "without_equipment": (
        "If the equipment ({equipment}) is not used only for this project, the credit is {amount} per year."
    ),
    "not_estimated": (
        "Not estimated: the screen found no R&D character as described, so no credit is shown."
    ),
    "hypothetical": (
        "For reference only: if a consultant establishes R&D, the indicative credit would be "
        "{credit} per year."
    ),
    "held": (
        "No application text is drafted, so nothing is presented as R&D that the client has not described. "
        "If the client describes a technical uncertainty, update the answers under Review information and "
        "make the draft again."
    ),
}

GAPS: dict[str, str] = {
    "title": (
        "[Consultant to add: a final project title. The working title is taken from the client's "
        "first sentence.]"
    ),
    "novelty": "[Consultant to add: what is new compared with existing solutions.]",
    "approach": "[Consultant to add: how the work is carried out: experiments, prototypes, methods.]",
    "uncertainty": "[Consultant to add: which technical question was open at the start and what could fail.]",
    "state_of_the_art": (
        "[Consultant to add: the state of the art: which existing solutions or methods were considered and "
        "why they do not solve this.]"
    ),
    "why_not_routine": (
        "[Consultant to add: why existing knowledge or routine engineering cannot settle the question.]"
    ),
    "investigation": (
        "[Consultant to add: the planned investigation: hypotheses, experiments and success criteria.]"
    ),
    "failure": (
        "[Consultant to add: where the approach could fail, and why: the concrete technical reason, not "
        "only that the goal might not be reached.]"
    ),
    "criteria": (
        "[Consultant to add: the measurable criteria that decide whether an approach works, for example "
        "accuracy, speed, cost or energy use.]"
    ),
    "work_packages": (
        "[Consultant to add: the work packages and which technical uncertainty each one addresses.]"
    ),
}

TITLE_PREFIXES = (
    "they want to ", "we want to ", "they want ", "we want ", "we are developing ", "we develop ",
    "wir wollen ", "wir möchten ", "wir entwickeln ",
)  # fmt: skip
TITLE_MAX_WORDS = 16
EXPERIMENTAL_ACTIVITIES = frozenset({"experimental-testing", "compare-methods"})
HOLD_VERDICTS = frozenset({Verdict.LIKELY_ROUTINE, Verdict.NOT_ELIGIBLE})


def make_title(enquiry: Enquiry) -> tuple[str, bool]:
    """(title, generated?). The client's title if given, else a working title from their first sentence."""
    if enquiry.project_title:
        return enquiry.project_title, False
    text = split_sentences(enquiry.problem)[0].rstrip(".!?")
    for prefix in TITLE_PREFIXES:
        if text.lower().startswith(prefix):
            text = text[len(prefix) :]
            break
    words = text.split(",")[0].split()[:TITLE_MAX_WORDS]
    title = " ".join(words)
    if title.lower().startswith(("a ", "an ")):  # a thing to build: 'Development of a sensor that …'
        return f"Development of {title[0].lower()}{title[1:]}", True
    return title[:1].upper() + title[1:], True


def build_draft(enquiry: Enquiry, settings: Settings, *, today: date, override_hold: bool = False) -> Draft:
    """The full draft for one enquiry. The same enquiry, settings and date always give the same draft."""
    screen = screen_enquiry(enquiry, settings.screen)
    costs = estimate_costs(enquiry, settings.rules)
    activities = map_activities(enquiry, settings.activities)
    title, generated = make_title(enquiry)
    holdable = screen.verdict in HOLD_VERDICTS
    held = holdable and not override_hold

    if held:
        sections: tuple[Section, ...] = (
            _hold(screen, settings),
            _costs(enquiry, costs, settings, today, held),
        )
    else:
        technical: tuple[Section, ...] = (
            _summary(enquiry, generated),
            _uncertainty(enquiry, screen, settings),
            _activities(activities, settings),
        )
        if holdable:  # the consultant overrode the hold: draft, but rate every technical section weak
            technical = tuple(_overridden(section, screen.verdict) for section in technical)
        sections = (*technical, _costs(enquiry, costs, settings, today, held))

    return Draft(
        enquiry=enquiry,
        title=title,
        title_generated=generated,
        screen=screen,
        costs=costs,
        activities=activities,
        sections=sections,
        checklist=build_checklist(enquiry, costs, settings),
        questions=_questions(screen, settings),
        held=held,
        overridden=holdable and override_hold,
        rules_label=settings.rules.label,
        rules=settings.rules,
    )


def _section(
    key: str,
    paragraphs: list[str],
    confidence: Status,
    reason: str,
    *,
    evidence: tuple[Evidence, ...] = (),
    gaps: list[str] | None = None,
) -> Section:
    return Section(
        key=key,
        title=SECTION_TITLES[key],
        paragraphs=tuple(paragraphs),
        evidence=evidence,
        confidence=confidence,
        confidence_reason=reason,
        gaps=tuple(gaps or ()),
    )


def _summary(enquiry: Enquiry, title_generated: bool) -> Section:
    t = TEMPLATES
    business = enquiry.business_description.rstrip(".") + "."
    applicant = "applicant_does" if business[:1].islower() else "applicant"  # 'makes sensors' or 'Augsburg.'
    paragraphs = [
        t[applicant].format(company=enquiry.company_name, business=business),
        t["goal"].format(problem=objective(enquiry.problem)),
    ]
    gaps, issues = [], []
    if title_generated:
        gaps.append(GAPS["title"])
        issues.append("The working title is generated from the client's first sentence; confirm it.")
    if enquiry.novelty:
        paragraphs.append(t["novelty"].format(novelty=enquiry.novelty))
    else:
        gaps.append(GAPS["novelty"])
        issues.append("The client does not say what is new.")
    if enquiry.approach:
        paragraphs.append(t["approach"].format(approach=company_voice(enquiry.approach)))
    else:
        gaps.append(GAPS["approach"])
        issues.append("The client does not describe the approach.")
    paragraphs.append(
        t["team"].format(
            start=month_year(enquiry.project_start),
            team=count_word(enquiry.team_size),
            roles=team_noun(enquiry.team_roles),
            pm=person_months(enquiry.team_size, enquiry.time_share_pct),
            pct=plain_number(enquiry.time_share_pct),
            fte=plain_number(enquiry.team_size * enquiry.time_share_pct / 100),
        )
    )
    if issues:
        return _section("summary", paragraphs, Status.NEEDS_REVIEW, " ".join(issues), gaps=gaps)
    reason = "The goal, what is new and the approach all come from the client's own words."
    return _section("summary", paragraphs, Status.STRONG, reason, gaps=gaps)


def _uncertainty(enquiry: Enquiry, screen: Screen, settings: Settings) -> Section:  # noqa: PLR0912 - one branch per stated fact or its gap
    criterion = screen.criterion("uncertainty")
    t = TEMPLATES
    gaps: list[str] = []
    question = open_question(enquiry.uncertainty) if enquiry.uncertainty else None
    if question:  # 'whether our sensor …' -> 'whether the company's sensor …'
        question = (company_voice(question[0]), company_voice(question[1]))
    if question and question[1]:
        paragraphs = [t["uncertainty_open_more"].format(question=question[0], more=question[1])]
    elif question:
        paragraphs = [t["uncertainty_open"].format(question=question[0])]
    elif enquiry.uncertainty:
        paragraphs = [t["uncertainty"].format(uncertainty=company_voice(enquiry.uncertainty))]
    else:
        paragraphs, gaps = [t["no_uncertainty"]], [GAPS["uncertainty"]]
    # The BSFZ asks where the approach could fail and rejects a general "the goal may not be reached".
    conflict = competing_requirements(question[0]) if question else None
    if conflict:
        paragraphs.append(t["uncertainty_conflict"].format(target=conflict[0], limit=conflict[1]))
    elif enquiry.uncertainty:
        gaps.append(GAPS["failure"])
    if enquiry.approach:
        approach = company_voice(enquiry.approach)
        if approach.split(" ", 1)[0] in {
            "The",
            "A",
            "An",
            "Three",
            "Two",
            "Several",
        }:  # not a name: safe to lower
            approach = approach[:1].lower() + approach[1:]
            paragraphs.append(t["investigation"].format(approach=approach))
        else:
            paragraphs.append(t["investigation_plain"].format(approach=approach))
    partner = contractor_sentence(enquiry.contractor_description) if enquiry.contractor_costs_eur else None
    if partner:
        paragraphs[-1] += " " + partner
    if enquiry.success_criteria:
        paragraphs.append(t["criteria"].format(criteria=company_voice(enquiry.success_criteria)))
    else:
        gaps.append(GAPS["criteria"])
    if screen.criterion("novelty").status is not Status.STRONG:
        gaps.append(GAPS["state_of_the_art"])
    if enquiry.beyond_routine:
        paragraphs.append(t["beyond_routine"].format(routine=enquiry.beyond_routine))
    else:
        gaps.append(GAPS["why_not_routine"])
    if screen.criterion("systematic_approach").status is Status.WEAK:
        gaps.append(GAPS["investigation"])
    warning = settings.failure_reasons["uncertainty_not_visible"].title
    reason = f"{criterion.reason} Ignite's BSFZ checklist warns: “{warning}”."
    return _section(
        "uncertainty", paragraphs, criterion.status, reason, evidence=criterion.evidence, gaps=gaps
    )


def _activities(activities: tuple[Activity, ...], settings: Settings) -> Section:
    supported = [a for a in activities if a.supported]
    warning = settings.failure_reasons["work_packages_mismatch"].title
    if len(supported) >= 2 and any(a.id in EXPERIMENTAL_ACTIVITIES for a in supported):
        status = Status.STRONG
        found = (
            f"{len(supported)} work packages are based on the client's words, including experimental work."
        )
    elif supported:
        status = Status.NEEDS_REVIEW
        found = (
            f"Only {len(supported)} work package(s) are based on the client's words, or none is experimental."
        )
    else:
        status = Status.WEAK
        found = "No work package is based on the client's words."
    gaps = [] if supported else [GAPS["work_packages"]]
    reason = f"{found} Ignite's BSFZ checklist warns: “{warning}”."
    return _section("activities", [TEMPLATES["activities_intro"]], status, reason, gaps=gaps)


def _costs(enquiry: Enquiry, costs: CostEstimate, settings: Settings, today: date, held: bool) -> Section:
    t, rules = TEMPLATES, settings.rules
    if held:
        paragraphs = [
            t["not_estimated"],
            t["hypothetical"].format(credit=format_eur(costs.credit_per_year_eur)),
        ]
        return _section("costs", paragraphs, Status.WEAK, "Not estimated, because the draft is held.")
    paragraphs = [
        t["cost_rule"].format(share=format_pct(rules.contractor_share)),
        t["sme" if costs.sme else "not_sme"].format(
            company=enquiry.company_name,
            employees=enquiry.employees,
            revenue=format_eur(enquiry.annual_revenue_eur),
            limit_employees=rules.sme_employee_limit,
            limit_revenue=format_eur(rules.sme_revenue_limit_eur),
            rate=format_pct(costs.rate),
        ),
    ]
    if costs.cap_applied:
        paragraphs.append(
            t["cap"].format(
                eligible=format_eur(costs.eligible_eur), cap=format_eur(costs.capped_eligible_eur)
            )
        )
    credit, years = format_eur(costs.credit_per_year_eur), year_list(costs.years)
    if len(costs.years) > 1:
        paragraphs.append(
            t["credit_total"].format(credit=credit, total=format_eur(costs.credit_total_eur), years=years)
        )
    else:
        paragraphs.append(t["credit"].format(credit=credit, years=years))
    if costs.credit_without_equipment_per_year_eur is not None:
        amount = format_eur(costs.credit_without_equipment_per_year_eur)
        equipment = enquiry.equipment_description or "not described"
        paragraphs.append(t["without_equipment"].format(equipment=equipment, amount=amount))

    issues = []
    if costs.credit_without_equipment_per_year_eur is not None:
        issues.append("It assumes the equipment is used only for this project, which is not confirmed.")
    if costs.years != (today.year,):
        issues.append("It covers years other than the current one; recompute those with their own rules.")
    per_fte = costs.personnel_per_fte_eur
    if per_fte is not None and not rules.per_fte_low_eur <= per_fte <= rules.per_fte_high_eur:
        issues.append("Personnel cost per full-time equivalent is outside the usual range.")
    if issues:
        return _section("costs", paragraphs, Status.NEEDS_REVIEW, " ".join(issues))
    return _section(
        "costs", paragraphs, Status.STRONG, "The figures follow the brief's rules from the amounts entered."
    )


def _hold(screen: Screen, settings: Settings) -> Section:
    if screen.verdict is Verdict.NOT_ELIGIBLE:
        reason = "Not liable to tax in Germany, as entered."
    else:
        reason = f"Ignite's BSFZ checklist warns: “{settings.failure_reasons['too_close_to_routine'].title}”."
    evidence = screen.routine_evidence + screen.commercial_evidence
    return _section("hold", [*screen.reasons, TEMPLATES["held"]], Status.WEAK, reason, evidence=evidence)


def _overridden(section: Section, verdict: Verdict) -> Section:
    prefix = f"Overridden: the screen says “{VERDICT_LABELS[verdict]}”."
    return replace(section, confidence=Status.WEAK, confidence_reason=f"{prefix} {section.confidence_reason}")


def _questions(screen: Screen, settings: Settings) -> tuple[str, ...]:
    """Follow-up questions for the client, most important first, each once."""
    asks = settings.screen.questions
    questions = [c.question for c in screen.criteria if c.question]
    if screen.criterion("novelty").status is not Status.STRONG:
        questions.append(asks["state_of_the_art"])
    if screen.routine_evidence:
        questions.append(asks["routine"])
    if screen.commercial_evidence:
        questions.append(asks["commercial"])
    return tuple(dict.fromkeys(questions))
