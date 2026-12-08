"""The consultant checklist: each note appears exactly when its condition holds."""

from __future__ import annotations

from collections.abc import Callable

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.rules.checklist import build_checklist
from fzulg_draft.rules.rules_loader import Settings
from fzulg_draft.rules.tax_credit import estimate_costs

Make = Callable[..., Enquiry]


def _texts(enquiry: Enquiry, settings: Settings) -> list[str]:
    costs = estimate_costs(enquiry, settings.rules)
    return [item.text for item in build_checklist(enquiry, costs, settings)]


def _has(texts: list[str], fragment: str) -> bool:
    return any(fragment in text for text in texts)


def test_sample_checklist(musterfeld: Enquiry, settings: Settings) -> None:
    texts = _texts(musterfeld, settings)
    assert _has(texts, "indicative estimate")
    assert _has(texts, "full SME test")
    assert _has(texts, "about 60% of working time on the project for 4 people (2.4 full-time equivalents)")
    assert _has(texts, "No 20% overhead: the project started in March 2025, and the flat 20% applies only")
    assert _has(texts, "The 2026 costs are planned figures")
    assert not _has(texts, "same annual figures")
    assert _has(texts, "Contract research counts at 70%")
    assert _has(texts, "University lab")
    assert _has(texts, "€110,250 per year")
    assert not _has(texts, "Claim years before 2026")
    assert not _has(texts, "outside the usual")


def test_sources_are_display_text(musterfeld: Enquiry, settings: Settings) -> None:
    costs = estimate_costs(musterfeld, settings.rules)
    sources = {item.source for item in build_checklist(musterfeld, costs, settings)}
    assert sources <= set(settings.sources.values())


def test_overheads_for_a_project_begun_in_2026(make_enquiry: Make, settings: Settings) -> None:
    texts = _texts(make_enquiry(project_start="2026-02-01"), settings)
    assert _has(texts, "the law adds a flat 20% for overheads")


def test_several_claim_years_say_the_same_figures_are_used(make_enquiry: Make, settings: Settings) -> None:
    texts = _texts(make_enquiry(claim_years=[2025, 2026], project_start="2024-06-01"), settings)
    assert _has(texts, "The same annual figures are used for every claim year (2025, 2026)")


def test_past_years(make_enquiry: Make, settings: Settings) -> None:
    texts = _texts(make_enquiry(claim_years=[2024, 2025, 2026], project_start="2024-01-01"), settings)
    assert _has(texts, "Claim years before 2026 (2024, 2025)")
    assert _has(texts, "reconstructed after the fact")


def test_large_company_has_no_sme_note(make_enquiry: Make, settings: Settings) -> None:
    assert not _has(_texts(make_enquiry(employees=250), settings), "full SME test")


def test_per_fte_out_of_range(make_enquiry: Make, settings: Settings) -> None:
    texts = _texts(make_enquiry(personnel_costs_eur=1_000_000), settings)
    assert _has(texts, "€416,666.67, outside the usual €30,000 to €200,000 range")


def test_cap(make_enquiry: Make, settings: Settings) -> None:
    assert _has(_texts(make_enquiry(personnel_costs_eur=20_000_000), settings), "EUR 12m annual cap")


def test_equipment_known(make_enquiry: Make, settings: Settings) -> None:
    yes = _texts(make_enquiry(equipment_exclusive="yes"), settings)
    assert not _has(yes, "Depreciation is")
    assert _has(_texts(make_enquiry(equipment_exclusive="no"), settings), "Depreciation is excluded")


def test_tax_status(make_enquiry: Make, settings: Settings) -> None:
    assert _has(_texts(make_enquiry(taxable_in_germany="unknown"), settings), "Confirm that the company")
    assert _has(_texts(make_enquiry(taxable_in_germany="no"), settings), "does not apply")


def test_no_contractor_no_contract_note(make_enquiry: Make, settings: Settings) -> None:
    texts = _texts(make_enquiry(contractor_costs_eur=0), settings)
    assert not _has(texts, "Contract research counts")
