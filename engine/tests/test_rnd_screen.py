"""R&D screen: criterion statuses, evidence, verdict precedence (plan Task 3, Review Focus 2 and 3)."""

from __future__ import annotations

from collections.abc import Callable

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.records.result_types import Status, Verdict
from fzulg_draft.rules.rnd_screen import screen_enquiry
from fzulg_draft.rules.rules_loader import Settings

GERMAN_UNCERTAINTY = (
    "Niemand weiß bisher, ob das frühe Schadenssignal mit so wenig Rechenleistung auf dem Chip "
    "vom normalen Pumpengeräusch unterschieden werden kann."
)
GERMAN_APPROACH = "Wir testen drei Signalverarbeitungsverfahren auf einem Prüfstand."
NEGATED = "There is no technical uncertainty, we know how to build it."


def test_criteria_are_named_in_order(musterfeld: Enquiry, settings: Settings) -> None:
    screen = screen_enquiry(musterfeld, settings.screen)
    assert [c.criterion for c in screen.criteria] == ["uncertainty", "novelty", "systematic_approach"]


def test_sample_reads_as_likely_rnd(musterfeld: Enquiry, settings: Settings) -> None:
    screen = screen_enquiry(musterfeld, settings.screen)

    uncertainty = screen.criterion("uncertainty")
    assert uncertainty.status is Status.STRONG
    assert any(e.sentence.startswith("Nobody knows yet whether") for e in uncertainty.evidence)
    assert uncertainty.question is None
    assert screen.criterion("novelty").status is Status.NEEDS_REVIEW
    assert screen.criterion("novelty").question == settings.screen.questions["novelty"]
    assert screen.criterion("systematic_approach").status is Status.STRONG
    assert screen.commercial_evidence == ()
    assert screen.verdict is Verdict.LIKELY_RND
    assert screen.reasons


def test_website_reads_as_routine(website: Enquiry, settings: Settings) -> None:
    screen = screen_enquiry(website, settings.screen)

    uncertainty = screen.criterion("uncertainty")
    assert uncertainty.status is Status.NEEDS_REVIEW
    assert "commercial" in uncertainty.reason
    assert screen.commercial_evidence
    assert all(e.field == "uncertainty" for e in screen.commercial_evidence)
    assert len({e.cue for e in screen.routine_evidence}) >= 2
    assert screen.verdict is Verdict.LIKELY_ROUTINE


def test_german_text_scores_strong(make_enquiry: Callable[..., Enquiry], settings: Settings) -> None:
    enquiry = make_enquiry(uncertainty=GERMAN_UNCERTAINTY, approach=GERMAN_APPROACH)
    screen = screen_enquiry(enquiry, settings.screen)

    assert screen.criterion("uncertainty").status is Status.STRONG
    assert screen.criterion("systematic_approach").status is Status.STRONG


def test_negated_uncertainty_is_routine(make_enquiry: Callable[..., Enquiry], settings: Settings) -> None:
    screen = screen_enquiry(make_enquiry(uncertainty=NEGATED), settings.screen)

    assert screen.criterion("uncertainty").status is not Status.STRONG
    assert screen.verdict is Verdict.LIKELY_ROUTINE


def test_empty_uncertainty_is_weak_and_asks(make_enquiry: Callable[..., Enquiry], settings: Settings) -> None:
    screen = screen_enquiry(make_enquiry(uncertainty=""), settings.screen)

    uncertainty = screen.criterion("uncertainty")
    assert uncertainty.status is Status.WEAK
    assert uncertainty.evidence == ()
    assert uncertainty.question == settings.screen.questions["uncertainty"]
    assert screen.verdict is Verdict.NEEDS_REVIEW


def test_empty_novelty_is_weak(make_enquiry: Callable[..., Enquiry], settings: Settings) -> None:
    screen = screen_enquiry(make_enquiry(novelty=""), settings.screen)

    assert screen.criterion("novelty").status is Status.WEAK
    assert screen.verdict is Verdict.NEEDS_REVIEW


def test_novelty_with_comparison_is_strong(make_enquiry: Callable[..., Enquiry], settings: Settings) -> None:
    enquiry = make_enquiry(novelty="Unlike existing sensors, it warns weeks earlier.")
    novelty = screen_enquiry(enquiry, settings.screen).criterion("novelty")

    assert novelty.status is Status.STRONG
    assert novelty.evidence
    assert novelty.question is None


def test_not_taxable_is_not_eligible(make_enquiry: Callable[..., Enquiry], settings: Settings) -> None:
    screen = screen_enquiry(make_enquiry(taxable_in_germany="no"), settings.screen)

    assert screen.verdict is Verdict.NOT_ELIGIBLE


def test_evidence_sentences_come_from_the_enquiry(
    musterfeld: Enquiry, website: Enquiry, settings: Settings
) -> None:
    for enquiry in (musterfeld, website):
        screen = screen_enquiry(enquiry, settings.screen)
        evidence = [e for c in screen.criteria for e in c.evidence]
        evidence += [*screen.routine_evidence, *screen.commercial_evidence]
        assert evidence
        for item in evidence:
            assert item.sentence in str(getattr(enquiry, item.field))


def test_same_input_same_output(musterfeld: Enquiry, settings: Settings) -> None:
    assert screen_enquiry(musterfeld, settings.screen) == screen_enquiry(musterfeld, settings.screen)
