"""Markdown and Word output share one layout; these tests build a Draft by hand from the real pieces."""

from __future__ import annotations

from io import BytesIO

import docx

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.reports.export import to_docx, to_markdown
from fzulg_draft.records.result_types import SECTION_TITLES, ChecklistItem, Draft, Evidence, Section, Status
from fzulg_draft.rules.rnd_screen import screen_enquiry
from fzulg_draft.rules.rules_loader import Settings
from fzulg_draft.rules.tax_credit import estimate_costs
from fzulg_draft.rules.work_packages import map_activities


def _section(key: str, paragraphs: tuple[str, ...], evidence: tuple[Evidence, ...] = ()) -> Section:
    return Section(
        key=key,
        title=SECTION_TITLES[key],
        paragraphs=paragraphs,
        evidence=evidence,
        confidence=Status.NEEDS_REVIEW,
        confidence_reason="Reason for the rating.",
        gaps=("[Consultant to add: the state of the art.]",),
    )


def _draft(enquiry: Enquiry, settings: Settings, *, held: bool = False) -> Draft:
    screen = screen_enquiry(enquiry, settings.screen)
    uncertainty_evidence = screen.criterion("uncertainty").evidence
    if held:
        sections: tuple[Section, ...] = (
            _section("hold", ("The enquiry describes routine work.",), screen.routine_evidence),
            _section("costs", ("Not estimated.",)),
        )
    else:
        sections = (
            _section("summary", ("Summary paragraph.",)),
            _section("uncertainty", ("At the start it was not known whether:",), uncertainty_evidence),
            _section("activities", ("These activities follow from the enquiry:",)),
            _section("costs", ("Eligible costs are personnel plus 70% of contract research.",)),
        )
    return Draft(
        enquiry=enquiry,
        title="A sensor that warns of bearing damage",
        title_generated=True,
        screen=screen,
        costs=estimate_costs(enquiry, settings.rules),
        activities=map_activities(enquiry, settings.activities),
        sections=sections,
        checklist=(ChecklistItem("Check the full SME test.", "Challenge brief"),),
        questions=("Which existing solutions did you look at?",),
        held=held,
        overridden=False,
        rules_label=settings.rules.label,
    )


def test_markdown_has_every_part(musterfeld: Enquiry, settings: Settings) -> None:
    md = to_markdown(_draft(musterfeld, settings))
    for text in (
        "# A sensor that warns of bearing damage",
        "FIRST DRAFT: for consultant review",
        "Likely R&D",
        "## Statement of technical uncertainty",
        "Confidence: Needs review",
        "Client said:",
        musterfeld.uncertainty,
        "[Consultant to add: the state of the art.]",
        "Comparative investigation of alternative technical approaches",
        "| Personnel | €280,000 | 100% | €280,000 |",
        "| Contract research | €50,000 | 70% | €35,000 |",
        "€335,000",
        "€117,250",
        "€110,250",
        "Questions for the client",
        "Check before submitting",
        "Check the full SME test. (Source: Challenge brief)",
        musterfeld.company_name,
    ):
        assert text in md, text


def test_markdown_is_deterministic(musterfeld: Enquiry, settings: Settings) -> None:
    assert to_markdown(_draft(musterfeld, settings)) == to_markdown(_draft(musterfeld, settings))


def test_client_quotes_are_not_repeated(musterfeld: Enquiry, settings: Settings) -> None:
    md = to_markdown(_draft(musterfeld, settings))
    assert md.count(f"> “{musterfeld.uncertainty}”") == 1


def test_held_draft(website: Enquiry, settings: Settings) -> None:
    md = to_markdown(_draft(website, settings, held=True))
    assert "Draft held" in md
    assert "Statement of technical uncertainty" not in md
    assert "| Personnel |" not in md  # no cost table for a held draft


def test_docx_has_headings_and_cost_table(musterfeld: Enquiry, settings: Settings) -> None:
    document = docx.Document(BytesIO(to_docx(_draft(musterfeld, settings))))
    text = "\n".join(p.text for p in document.paragraphs)
    assert "Statement of technical uncertainty" in text
    assert "Questions for the client" in text
    cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
    assert "€117,250" in cells
    assert "Contract research" in cells
