"""Result types shared by every step: screen, costs, activities, draft. Plain frozen dataclasses, no logic."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.rules.rules_loader import CostRules


class Status(StrEnum):
    """Confidence for a criterion or a draft section."""

    STRONG = "strong"
    NEEDS_REVIEW = "needs_review"
    WEAK = "weak"


class Verdict(StrEnum):
    """Overall reading of the enquiry."""

    LIKELY_RND = "likely_rnd"
    NEEDS_REVIEW = "needs_review"
    LIKELY_ROUTINE = "likely_routine"
    NOT_ELIGIBLE = "not_eligible"


STATUS_LABELS: dict[Status, str] = {
    Status.STRONG: "Strong",
    Status.NEEDS_REVIEW: "Needs review",
    Status.WEAK: "Weak",
}
VERDICT_LABELS: dict[Verdict, str] = {
    Verdict.LIKELY_RND: "Likely R&D",
    Verdict.NEEDS_REVIEW: "Needs review",
    Verdict.LIKELY_ROUTINE: "Likely routine work",
    Verdict.NOT_ELIGIBLE: "Not eligible as entered",
}
SECTION_TITLES: dict[str, str] = {
    "summary": "Project title and summary",
    "uncertainty": "Statement of technical uncertainty",
    "activities": "Qualifying R&D activities",
    "costs": "Estimated eligible costs and indicative tax credit",
    "hold": "Draft held: this does not look like R&D as described",
}


@dataclass(frozen=True)
class Evidence:
    """A client sentence that triggered a finding: `field` is the Enquiry field, `label` its form label."""

    field: str
    label: str
    sentence: str
    cue: str


@dataclass(frozen=True)
class CriterionResult:
    criterion: str  # "uncertainty" | "novelty" | "systematic_approach"
    status: Status
    evidence: tuple[Evidence, ...]
    reason: str
    question: str | None


@dataclass(frozen=True)
class Screen:
    criteria: tuple[CriterionResult, ...]
    routine_evidence: tuple[Evidence, ...]
    commercial_evidence: tuple[Evidence, ...]
    verdict: Verdict
    reasons: tuple[str, ...]

    def criterion(self, name: str) -> CriterionResult:
        """The result for one criterion. Raises KeyError for an unknown name."""
        for result in self.criteria:
            if result.criterion == name:
                return result
        raise KeyError(name)


@dataclass(frozen=True)
class CostLine:
    key: str  # "personnel" | "contract_research" | "equipment"
    label: str
    input_eur: Decimal
    share: Decimal
    eligible_eur: Decimal
    note: str


@dataclass(frozen=True)
class CostEstimate:
    lines: tuple[CostLine, ...]
    eligible_eur: Decimal  # sum of the lines, before the cap
    capped_eligible_eur: Decimal
    cap_applied: bool
    sme: bool
    rate: Decimal
    credit_per_year_eur: Decimal
    years: tuple[int, ...]
    credit_total_eur: Decimal
    credit_without_equipment_per_year_eur: Decimal | None  # set only when project-only use is unconfirmed
    fte: Decimal
    personnel_per_fte_eur: Decimal | None


@dataclass(frozen=True)
class Activity:
    id: str
    title: str
    description: str
    supported: bool
    evidence: tuple[Evidence, ...]


@dataclass(frozen=True)
class Section:
    key: str  # a SECTION_TITLES key
    title: str
    paragraphs: tuple[str, ...]
    evidence: tuple[Evidence, ...]
    confidence: Status
    confidence_reason: str
    gaps: tuple[str, ...]


@dataclass(frozen=True)
class ChecklistItem:
    text: str
    source: str  # display text from [sources] in rules_2026.toml, e.g. the Ignite FZulG page URL
    group: str = "numbers"  # must: needed before submitting; numbers: check the figures; info: not a check
    key: str = ""  # the note's key in [notes] of rules_2026.toml


@dataclass(frozen=True)
class Draft:
    enquiry: Enquiry
    title: str
    title_generated: bool
    screen: Screen
    costs: CostEstimate
    activities: tuple[Activity, ...]
    sections: tuple[Section, ...]
    checklist: tuple[ChecklistItem, ...]
    questions: tuple[str, ...]
    held: bool
    overridden: bool
    rules_label: str
    rules: CostRules | None = None  # the cost rules used, so the report can show the SME limits and the cap
