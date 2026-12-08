from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal

import pytest

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.rules.rules_loader import CostRules, Settings
from fzulg_draft.rules.tax_credit import estimate_costs, format_eur, is_sme

Make = Callable[..., Enquiry]


@pytest.fixture
def rules(settings: Settings) -> CostRules:
    return settings.rules


def test_sample(musterfeld: Enquiry, rules: CostRules) -> None:
    estimate = estimate_costs(musterfeld, rules)
    assert [line.key for line in estimate.lines] == ["personnel", "contract_research", "equipment"]
    assert [line.eligible_eur for line in estimate.lines] == [
        Decimal("280000"),
        Decimal("35000"),
        Decimal("20000"),
    ]
    assert estimate.eligible_eur == Decimal("335000")
    assert estimate.capped_eligible_eur == Decimal("335000")
    assert estimate.cap_applied is False
    assert estimate.sme is True
    assert estimate.rate == Decimal("0.35")
    assert estimate.credit_per_year_eur == Decimal("117250")
    assert estimate.years == (2026,)
    assert estimate.credit_total_eur == Decimal("117250")
    assert estimate.credit_without_equipment_per_year_eur == Decimal("110250")
    assert estimate.fte == Decimal("2.4")
    assert estimate.personnel_per_fte_eur == Decimal("116666.67")


def test_250_employees_standard_rate(make_enquiry: Make, rules: CostRules) -> None:
    estimate = estimate_costs(make_enquiry(employees=250), rules)
    assert estimate.sme is False
    assert estimate.rate == Decimal("0.25")
    assert estimate.credit_per_year_eur == Decimal("83750")


def test_sme_boundary(rules: CostRules) -> None:
    assert is_sme(249, Decimal(50_000_000), rules) is True
    assert is_sme(250, Decimal(1), rules) is False
    assert is_sme(10, Decimal(50_000_001), rules) is False


def test_cap(make_enquiry: Make, rules: CostRules) -> None:
    sme = estimate_costs(make_enquiry(personnel_costs_eur=20_000_000), rules)
    assert sme.eligible_eur == Decimal("20055000")
    assert sme.capped_eligible_eur == Decimal("12000000")
    assert sme.cap_applied is True
    assert sme.credit_per_year_eur == Decimal("4200000")
    assert sme.credit_without_equipment_per_year_eur == Decimal("4200000")

    standard = estimate_costs(make_enquiry(personnel_costs_eur=20_000_000, employees=250), rules)
    assert standard.credit_per_year_eur == Decimal("3000000")


def test_equipment_not_exclusive(make_enquiry: Make, rules: CostRules) -> None:
    estimate = estimate_costs(make_enquiry(equipment_exclusive="no"), rules)
    equipment = estimate.lines[2]
    assert equipment.input_eur == Decimal("20000")
    assert equipment.share == Decimal(0)
    assert equipment.eligible_eur == Decimal(0)
    assert estimate.eligible_eur == Decimal("315000")
    assert estimate.credit_without_equipment_per_year_eur is None


def test_equipment_confirmed_has_no_conditional_figure(make_enquiry: Make, rules: CostRules) -> None:
    estimate = estimate_costs(make_enquiry(equipment_exclusive="yes"), rules)
    assert estimate.eligible_eur == Decimal("335000")
    assert estimate.credit_without_equipment_per_year_eur is None


def test_no_depreciation_has_no_conditional_figure(make_enquiry: Make, rules: CostRules) -> None:
    estimate = estimate_costs(make_enquiry(equipment_depreciation_eur=0), rules)
    assert estimate.credit_without_equipment_per_year_eur is None


def test_no_personnel_has_no_per_fte(make_enquiry: Make, rules: CostRules) -> None:
    estimate = estimate_costs(make_enquiry(personnel_costs_eur=0), rules)
    assert estimate.personnel_per_fte_eur is None
    assert estimate.eligible_eur == Decimal("55000")


def test_multi_year(make_enquiry: Make, rules: CostRules) -> None:
    estimate = estimate_costs(make_enquiry(claim_years=[2025, 2026]), rules)
    assert estimate.years == (2025, 2026)
    assert estimate.credit_total_eur == 2 * estimate.credit_per_year_eur == Decimal("234500")


def test_rounds_half_up_to_cents(make_enquiry: Make, rules: CostRules) -> None:
    changes = {"personnel_costs_eur": 1, "contractor_costs_eur": 3, "equipment_depreciation_eur": 0}
    estimate = estimate_costs(make_enquiry(**changes), rules)
    assert estimate.lines[1].eligible_eur == Decimal("2.10")  # 3 x 0.70
    assert estimate.credit_per_year_eur == Decimal("1.09")  # 3.10 x 0.35 = 1.085, rounded half up


@pytest.mark.parametrize(
    ("amount", "expected"),
    [
        (Decimal("117250"), "€117,250"),
        (Decimal("1234.5"), "€1,234.50"),
        (Decimal("0"), "€0"),
        (Decimal("116666.666"), "€116,666.67"),
        (Decimal("0.005"), "€0.01"),
        (Decimal("12000000.00"), "€12,000,000"),
    ],
)
def test_format_eur(amount: Decimal, expected: str) -> None:
    assert format_eur(amount) == expected
