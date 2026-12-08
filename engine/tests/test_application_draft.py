"""The draft builder: sections, ratings, the hold for routine work, and the no-invention guarantee."""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

from fzulg_draft.reports.application_draft import TEMPLATES, build_draft, make_title
from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.reports.export import to_markdown
from fzulg_draft.records.result_types import Draft, Section, Status
from fzulg_draft.rules.rules_loader import Settings

Make = Callable[..., Enquiry]
GOLDEN = Path(__file__).parent / "golden" / "musterfeld.md"


def _section(draft: Draft, key: str) -> Section:
    return next(section for section in draft.sections if section.key == key)


def test_title_from_client_words(musterfeld: Enquiry, make_enquiry: Make) -> None:
    assert make_title(musterfeld) == (
        "Development of a sensor that warns of bearing damage in a pump weeks before it fails",
        True,
    )
    assert make_title(make_enquiry(project_title="EarlyBearing")) == ("EarlyBearing", False)
    website = make_enquiry("website")
    assert (
        make_title(website)[0]
        == "Redesign our company website so it looks modern and works well on mobile phones"
    )


def test_sample_draft(musterfeld: Enquiry, settings: Settings, today: date) -> None:
    draft = build_draft(musterfeld, settings, today=today)
    assert not draft.held and not draft.overridden
    assert [s.key for s in draft.sections] == ["summary", "uncertainty", "activities", "costs"]
    uncertainty = _section(draft, "uncertainty")
    text = " ".join(uncertainty.paragraphs)  # the client's words, in application language (phrasing.py)
    assert "whether the early signal of damage can be told apart from normal pump noise" in text
    assert "testing three signal-processing methods on a test rig" in text
    assert any(g.startswith("[Consultant to add: the state of the art") for g in uncertainty.gaps)
    ratings = {s.key: s.confidence for s in draft.sections}
    assert ratings == {
        "summary": Status.NEEDS_REVIEW,  # working title generated from the client's words
        "uncertainty": Status.STRONG,
        "activities": Status.STRONG,
        "costs": Status.NEEDS_REVIEW,  # project-only use of the test rig is unconfirmed
    }
    assert "The uncertainty is not visible" in uncertainty.confidence_reason
    assert any("€117,250 per year for 2026" in p for p in _section(draft, "costs").paragraphs)


def test_questions_for_sample(musterfeld: Enquiry, settings: Settings, today: date) -> None:
    questions = build_draft(musterfeld, settings, today=today).questions
    assert questions == (settings.screen.questions["novelty"], settings.screen.questions["state_of_the_art"])


def test_routine_work_is_held(website: Enquiry, settings: Settings, today: date) -> None:
    draft = build_draft(website, settings, today=today)
    assert draft.held
    assert [s.key for s in draft.sections] == ["hold", "costs"]
    assert _section(draft, "hold").confidence is Status.WEAK
    assert "Too close to day-to-day business" in _section(draft, "hold").confidence_reason
    assert settings.screen.questions["routine"] in draft.questions
    assert settings.screen.questions["commercial"] in draft.questions
    assert any(p.startswith("Not estimated") for p in _section(draft, "costs").paragraphs)


def test_override_drafts_with_weak_ratings(website: Enquiry, settings: Settings, today: date) -> None:
    draft = build_draft(website, settings, today=today, override_hold=True)
    assert not draft.held and draft.overridden
    for key in ("summary", "uncertainty", "activities"):
        assert _section(draft, key).confidence is Status.WEAK
        assert _section(draft, key).confidence_reason.startswith("Overridden")


def test_overridden_draft_never_says_it_is_held(website: Enquiry, settings: Settings, today: date) -> None:
    markdown = to_markdown(build_draft(website, settings, today=today, override_hold=True))
    assert "is held" not in markdown


def test_override_is_ignored_when_nothing_is_held(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    draft = build_draft(musterfeld, settings, today=today, override_hold=True)
    assert not draft.overridden


def test_not_taxable_is_held(make_enquiry: Make, settings: Settings, today: date) -> None:
    draft = build_draft(make_enquiry(taxable_in_germany="no"), settings, today=today)
    assert draft.held
    assert "Not liable to tax in Germany" in _section(draft, "hold").confidence_reason


def test_missing_answers_become_gaps(make_enquiry: Make, settings: Settings, today: date) -> None:
    draft = build_draft(make_enquiry(uncertainty="", novelty="", approach=""), settings, today=today)
    summary, uncertainty = _section(draft, "summary"), _section(draft, "uncertainty")
    assert uncertainty.confidence is Status.WEAK
    assert any("what is new" in g for g in summary.gaps)
    assert any("technical question was open" in g for g in uncertainty.gaps)


def _template_patterns() -> list[re.Pattern[str]]:
    patterns = []
    for template in TEMPLATES.values():
        parts = re.split(r"\{[a-z_]+\}", template)
        patterns.append(re.compile("^" + "(.+)".join(map(re.escape, parts)) + "$", re.DOTALL))
    return patterns


def test_no_invented_text(musterfeld: Enquiry, website: Enquiry, settings: Settings, today: date) -> None:
    """Every paragraph is a fixed template (placeholders filled from the enquiry or the rules) or a screen
    reason; every gap is a marked consultant prompt. Nothing else can reach the draft."""
    patterns = _template_patterns()
    for draft in (
        build_draft(musterfeld, settings, today=today),
        build_draft(website, settings, today=today),
        build_draft(website, settings, today=today, override_hold=True),
    ):
        for section in draft.sections:
            for paragraph in section.paragraphs:
                fixed = paragraph in draft.screen.reasons
                assert fixed or any(p.match(paragraph) for p in patterns), paragraph
            assert all(g.startswith("[Consultant to add: ") and g.endswith("]") for g in section.gaps)


def test_deterministic(musterfeld: Enquiry, settings: Settings, today: date) -> None:
    assert build_draft(musterfeld, settings, today=today) == build_draft(musterfeld, settings, today=today)


def test_golden_sample_draft(musterfeld: Enquiry, settings: Settings, today: date) -> None:
    """The full sample draft, read once and approved. After a deliberate change: UPDATE_GOLDEN=1."""
    markdown = to_markdown(build_draft(musterfeld, settings, today=today))
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(markdown, encoding="utf-8")
    assert markdown == GOLDEN.read_text(encoding="utf-8")


# --- application language: the client's words, rephrased only by fixed rules (8 Dec, Lucas) -------------


def test_uncertainty_reads_as_an_application_not_a_quote(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    text = " ".join(_section(build_draft(musterfeld, settings, today=today), "uncertainty").paragraphs)
    assert (
        "At the start of the project it was not known whether the early signal of damage can be told apart "
        "from normal pump noise with so little computing power on the chip." in text
    )
    # The BSFZ rejects a general 'the goal may not be reached'; it wants where the approach could fail.
    assert "abandoned" not in text and "could not be reached" not in text
    assert (
        "Two requirements pull against each other: the early signal of damage must be told apart from normal "
        "pump noise, and this must work with little computing power on the chip." in text
    )
    assert "the company is testing three signal-processing methods on a test rig." in text
    assert "A university lab runs part of the signal-processing research under contract." in text
    assert "“" not in text and "client's words" not in text


def test_uncertainty_asks_for_the_criteria_that_decide(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    gaps = _section(build_draft(musterfeld, settings, today=today), "uncertainty").gaps
    assert any("criteria" in g for g in gaps)


def test_uncertainty_in_other_words_is_kept_as_written(
    make_enquiry: Make, settings: Settings, today: date
) -> None:
    own = "The signal may drown in pump noise."
    text = " ".join(
        _section(build_draft(make_enquiry(uncertainty=own), settings, today=today), "uncertainty").paragraphs
    )
    assert own in text


def test_more_sentences_after_the_open_question_are_kept(
    make_enquiry: Make, settings: Settings, today: date
) -> None:
    own = "It is unclear whether the chip is fast enough. Earlier attempts failed at 1 kHz."
    text = " ".join(
        _section(build_draft(make_enquiry(uncertainty=own), settings, today=today), "uncertainty").paragraphs
    )
    assert "it was not known whether the chip is fast enough. Earlier attempts failed at 1 kHz." in text


def test_summary_speaks_about_the_company(
    musterfeld: Enquiry, make_enquiry: Make, settings: Settings, today: date
) -> None:
    summary = _section(build_draft(musterfeld, settings, today=today), "summary").paragraphs
    assert "Objective: a sensor that warns of bearing damage in a pump weeks before it fails" in summary[1]
    assert summary[3] == "Approach: The company is testing three signal-processing methods on a test rig."
    lower = make_enquiry(business_description="makes vibration sensors for industrial pumps")
    first = _section(build_draft(lower, settings, today=today), "summary").paragraphs[0]
    assert first == "Applicant: Musterfeld Sensorik GmbH, which makes vibration sensors for industrial pumps."


def test_without_a_limit_the_failure_point_is_left_to_the_consultant(
    make_enquiry,
    settings: Settings,
    today: date,  # type: ignore[no-untyped-def]
) -> None:
    open_question = "Nobody knows yet whether the coating survives ten years of salt water."
    enquiry = make_enquiry(uncertainty=open_question)
    section = _section(build_draft(enquiry, settings, today=today), "uncertainty")
    assert "pull against each other" not in " ".join(section.paragraphs)
    assert any("where the approach could fail" in gap for gap in section.gaps)


def test_stated_criteria_and_routine_limit_replace_the_gaps(
    make_enquiry: Make, settings: Settings, today: date
) -> None:
    from fzulg_draft.reports.application_draft import GAPS  # noqa: PLC0415

    enquiry = make_enquiry(
        success_criteria="The chip must detect damage 4 weeks ahead with under 1% false alarms.",
        beyond_routine="Standard vibration analysis needs a PC; no known method runs on such a small chip.",
    )
    uncertainty = next(
        s for s in build_draft(enquiry, settings, today=today).sections if s.key == "uncertainty"
    )
    text = " ".join(uncertainty.paragraphs)
    assert "4 weeks ahead with under 1% false alarms" in text
    assert "no known method runs on such a small chip" in text
    assert GAPS["criteria"] not in uncertainty.gaps
    assert GAPS["why_not_routine"] not in uncertainty.gaps
