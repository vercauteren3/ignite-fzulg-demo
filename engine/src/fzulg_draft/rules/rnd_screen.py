"""R&D screen: scores an enquiry on the three BSFZ criteria with transparent cue words, then gives a verdict.

Every finding carries the client sentence that triggered it, so a consultant can check each one.
The cue words and thresholds live in config/screen.toml; this module only applies them.
"""

from __future__ import annotations

from fzulg_draft.records.enquiry import Enquiry, YesNoUnknown
from fzulg_draft.records.result_types import CriterionResult, Evidence, Screen, Status, Verdict
from fzulg_draft.rules.rules_loader import ScreenRules
from fzulg_draft.reports.text_helpers import collect_evidence

UNCERTAINTY_FIELDS = ("uncertainty", "problem")
APPROACH_FIELDS = ("approach", "uncertainty")
ROUTINE_FIELDS = (
    "problem",
    "uncertainty",
    "novelty",
    "approach",
    "contractor_description",
    "equipment_description",
)


def distinct_cues(evidence: tuple[Evidence, ...]) -> int:
    """How many different cue words were found (the same cue in two fields counts once)."""
    return len({item.cue for item in evidence})


def _status_from_hits(hits: int, rules: ScreenRules) -> Status:
    """Enough distinct cues -> STRONG, one -> NEEDS_REVIEW, none -> WEAK."""
    if hits >= rules.strong_min_hits:
        return Status.STRONG
    return Status.NEEDS_REVIEW if hits else Status.WEAK


def _result(
    criterion: str, status: Status, evidence: tuple[Evidence, ...], reason: str, rules: ScreenRules
) -> CriterionResult:
    """Build a criterion result, adding the follow-up question when the criterion is not strong."""
    question = None if status is Status.STRONG else rules.questions[criterion]
    return CriterionResult(criterion, status, evidence, reason, question)


def _score_uncertainty(
    enquiry: Enquiry, rules: ScreenRules, commercial: tuple[Evidence, ...]
) -> CriterionResult:
    """Technical uncertainty, capped at NEEDS_REVIEW when the uncertainty answer reads as commercial."""
    evidence = collect_evidence(enquiry, UNCERTAINTY_FIELDS, rules.technical_uncertainty)
    status = _status_from_hits(distinct_cues(evidence), rules)
    if commercial and status is Status.STRONG:
        status = Status.NEEDS_REVIEW
    if commercial and status is Status.NEEDS_REVIEW:
        reason = "The uncertainty reads as commercial uncertainty (customers, market), not technical."
    elif status is Status.STRONG:
        reason = "The client clearly states what is technically unknown."
    elif status is Status.NEEDS_REVIEW:
        reason = "There is one sign of technical uncertainty; it needs to be stated more clearly."
    else:
        reason = "The client does not say what is technically unknown."
    return _result("uncertainty", status, evidence, reason, rules)


def _score_novelty(enquiry: Enquiry, rules: ScreenRules) -> CriterionResult:
    """Novelty is strong only when the client sets it against existing solutions."""
    if not enquiry.novelty:
        return _result("novelty", Status.WEAK, (), "The client does not say what is new.", rules)
    evidence = collect_evidence(enquiry, ("novelty",), rules.novelty_comparison)
    if evidence:
        reason = "The client says what is new and compares it with existing solutions."
        return _result("novelty", Status.STRONG, evidence, reason, rules)
    reason = "The client says what is new but does not compare it with existing solutions."
    return _result("novelty", Status.NEEDS_REVIEW, evidence, reason, rules)


def _score_approach(enquiry: Enquiry, rules: ScreenRules) -> CriterionResult:
    """Systematic approach: experiments, prototypes, comparisons, measurements."""
    evidence = collect_evidence(enquiry, APPROACH_FIELDS, rules.approach)
    status = _status_from_hits(distinct_cues(evidence), rules)
    reason = {
        Status.STRONG: "The client describes a planned, systematic way of testing the solution.",
        Status.NEEDS_REVIEW: "There is one sign of a systematic approach; the method needs more detail.",
        Status.WEAK: "The client does not describe how the solution is tested.",
    }[status]
    return _result("systematic_approach", status, evidence, reason, rules)


def _verdict(
    enquiry: Enquiry, criteria: tuple[CriterionResult, ...], routine_hits: int, rules: ScreenRules
) -> tuple[Verdict, tuple[str, ...]]:
    """Apply the verdict precedence and explain it in plain sentences."""
    uncertainty, novelty, approach = (c.status for c in criteria)
    if enquiry.taxable_in_germany is YesNoUnknown.NO:
        return Verdict.NOT_ELIGIBLE, (
            "The company is not taxable in Germany, so it cannot claim the German R&D tax credit.",
        )
    if routine_hits >= rules.routine_min_hits and uncertainty is not Status.STRONG:
        return Verdict.LIKELY_ROUTINE, (
            "The enquiry describes routine implementation or configuration work, "
            "and no clear technical uncertainty is stated.",
            "Before any R&D application, the client needs to explain which part goes beyond standard work.",
        )
    if uncertainty is Status.STRONG and Status.WEAK not in (novelty, approach):
        return Verdict.LIKELY_RND, (
            "Technical uncertainty is clearly stated and the client describes how it is being tested, "
            "so this looks like R&D.",
        )
    return Verdict.NEEDS_REVIEW, (
        "Some R&D criteria are weak or missing, so a consultant should review the enquiry "
        "and ask the client the follow-up questions.",
    )


def screen_enquiry(enquiry: Enquiry, rules: ScreenRules) -> Screen:
    """Score the three criteria, collect routine and commercial signs, and give a verdict."""
    commercial = collect_evidence(enquiry, ("uncertainty",), rules.commercial)
    routine = collect_evidence(enquiry, ROUTINE_FIELDS, rules.routine)
    criteria = (
        _score_uncertainty(enquiry, rules, commercial),
        _score_novelty(enquiry, rules),
        _score_approach(enquiry, rules),
    )
    verdict, reasons = _verdict(enquiry, criteria, distinct_cues(routine), rules)
    return Screen(
        criteria=criteria,
        routine_evidence=routine,
        commercial_evidence=commercial,
        verdict=verdict,
        reasons=reasons,
    )
