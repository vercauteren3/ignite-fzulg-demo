"""Eligible costs and the indicative tax credit, under the rules in config/rules_2026.toml.

Every rate, share, cap and SME limit comes from CostRules, never from this file. Money is Decimal, rounded
half up to cents at each step a consultant sees (line, credit), so the figures on the page add up.
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

from fzulg_draft.records.enquiry import Enquiry, YesNoUnknown
from fzulg_draft.records.result_types import CostEstimate, CostLine
from fzulg_draft.reports.text_helpers import format_pct
from fzulg_draft.rules.rules_loader import CostRules

CENT = Decimal("0.01")
FULL = Decimal(1)
NONE = Decimal(0)


def round_cents(amount: Decimal) -> Decimal:
    """Round to cents, half up (0.005 -> 0.01), as money is shown and added."""
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def format_eur(amount: Decimal) -> str:
    """Euros with thousands separators, cents only when needed: '€117,250', '€1,234.50'."""
    cents = round_cents(amount)
    if cents == cents.to_integral_value():
        return f"€{cents:,.0f}"
    return f"€{cents:,.2f}"


def is_sme(employees: int, revenue_eur: Decimal, rules: CostRules) -> bool:
    """SME under the brief's simple test: fewer employees than the limit and revenue at or below the limit."""
    return employees < rules.sme_employee_limit and revenue_eur <= rules.sme_revenue_limit_eur


def estimate_costs(enquiry: Enquiry, rules: CostRules) -> CostEstimate:
    """Eligible costs, the cap, the rate and the credit per claim year and in total, for one enquiry."""
    lines = _cost_lines(enquiry, rules)
    eligible = sum((line.eligible_eur for line in lines), NONE)
    capped = min(eligible, rules.eligible_cap_eur)
    sme = is_sme(enquiry.employees, enquiry.annual_revenue_eur, rules)
    rate = rules.rate_sme if sme else rules.rate_standard
    credit = round_cents(capped * rate)
    fte = enquiry.team_size * enquiry.time_share_pct / 100
    return CostEstimate(
        lines=lines,
        eligible_eur=eligible,
        capped_eligible_eur=capped,
        cap_applied=eligible > rules.eligible_cap_eur,
        sme=sme,
        rate=rate,
        credit_per_year_eur=credit,
        years=enquiry.claim_years,
        credit_total_eur=credit * len(enquiry.claim_years),
        credit_without_equipment_per_year_eur=_credit_without_equipment(enquiry, eligible, rate, rules),
        fte=fte,
        personnel_per_fte_eur=_per_fte(enquiry.personnel_costs_eur, fte),
    )


def _per_fte(personnel: Decimal, fte: Decimal) -> Decimal | None:
    """Personnel cost per full-time equivalent, for the plausibility check; None without personnel costs."""
    return round_cents(personnel / fte) if personnel else None


def _cost_lines(enquiry: Enquiry, rules: CostRules) -> tuple[CostLine, ...]:
    """The three cost lines, in the order the draft shows them: personnel, contract research, equipment."""
    contractor_pct = format_pct(rules.contractor_share)
    return (
        _line("personnel", "Personnel", enquiry.personnel_costs_eur, FULL, "Counted in full."),
        _line(
            "contract_research",
            "Contract research",
            enquiry.contractor_costs_eur,
            rules.contractor_share,
            f"{contractor_pct} of contract-research fees count.",
        ),
        _equipment_line(enquiry),
    )


def _equipment_line(enquiry: Enquiry) -> CostLine:
    """Depreciation counts only for project-only equipment; 'unknown' counts it until the client confirms."""
    amount = enquiry.equipment_depreciation_eur
    match enquiry.equipment_exclusive:
        case YesNoUnknown.YES:
            share, note = FULL, "Counted in full: the equipment is used only for this project."
        case YesNoUnknown.UNKNOWN:
            share, note = FULL, "Counted in full, assuming project-only use: confirm with the client."
        case YesNoUnknown.NO:
            share, note = NONE, "Not counted: the equipment is not used only for this project."
    return _line("equipment", "Equipment depreciation", amount, share, note)


def _line(key: str, label: str, amount: Decimal, share: Decimal, note: str) -> CostLine:
    return CostLine(
        key=key,
        label=label,
        input_eur=amount,
        share=share,
        eligible_eur=round_cents(amount * share),
        note=note,
    )


def _credit_without_equipment(
    enquiry: Enquiry, eligible: Decimal, rate: Decimal, rules: CostRules
) -> Decimal | None:
    """The credit per year if the equipment turns out not to be project-only; None once that is settled."""
    if enquiry.equipment_exclusive is not YesNoUnknown.UNKNOWN or not enquiry.equipment_depreciation_eur:
        return None
    without = eligible - round_cents(enquiry.equipment_depreciation_eur)
    return round_cents(min(without, rules.eligible_cap_eur) * rate)
