"""The consultant checklist: what to verify before submitting, and where each rule comes from.

The wording lives in [notes] of config/rules_2026.toml; this module only decides when each note applies and
fills in its numbers. Each item carries its source (the brief, Ignite's FZulG or BSFZ page, or the enquiry).
"""

from __future__ import annotations

from datetime import date

from fzulg_draft.records.enquiry import Enquiry, YesNoUnknown
from fzulg_draft.records.result_types import ChecklistItem, CostEstimate
from fzulg_draft.reports.text_helpers import month_year, plain_number, year_list
from fzulg_draft.rules.rules_loader import Settings
from fzulg_draft.rules.tax_credit import format_eur

OVERHEAD_FROM = date(2026, 1, 1)  # FZulG § 3(3b): projects begun after 31 December 2025


def build_checklist(enquiry: Enquiry, costs: CostEstimate, settings: Settings) -> tuple[ChecklistItem, ...]:
    """Every note whose condition holds, in a fixed order: general, company, time, costs, years."""
    notes, rules = settings.notes, settings.rules

    def item(key: str, source: str, group: str = "numbers", **values: str) -> ChecklistItem:
        return ChecklistItem(
            text=notes[key].format(**values), source=settings.sources[source], group=group, key=key
        )

    items = [item("indicative", "brief", group="info")]
    if enquiry.taxable_in_germany is YesNoUnknown.UNKNOWN:
        items.append(item("taxable_unknown", "fzulg", group="must"))
    elif enquiry.taxable_in_germany is YesNoUnknown.NO:
        items.append(item("not_taxable", "fzulg", group="must"))
    if costs.sme:
        items.append(item("sme_full_test", "brief"))
    items.append(
        item(
            "time_share",
            "input",
            pct=plain_number(enquiry.time_share_pct),
            team=str(enquiry.team_size),
            fte=plain_number(costs.fte),
        )
    )
    # FZulG § 3(3b): the flat 20% for overheads applies only to projects begun after 31 Dec 2025.
    overhead = "overhead" if enquiry.project_start >= OVERHEAD_FROM else "overhead_none"
    items.append(item(overhead, "fzulg", start=month_year(enquiry.project_start)))
    if enquiry.contractor_costs_eur:
        contractor = enquiry.contractor_description or "not described"
        items.append(item("contract_research", "fzulg", group="must", contractor=contractor))
    planned = [year for year in costs.years if year >= rules.rules_year]
    if planned:
        items.append(item("planned_costs", "input", years=year_list(tuple(planned))))
    if len(costs.years) > 1:
        items.append(item("same_figures", "brief", years=year_list(costs.years)))
    if costs.credit_without_equipment_per_year_eur is not None:
        equipment = enquiry.equipment_description or "not described"
        amount = format_eur(costs.credit_without_equipment_per_year_eur)
        items.append(item("equipment_unknown", "input", equipment=equipment, amount=amount))
    elif enquiry.equipment_exclusive is YesNoUnknown.NO and enquiry.equipment_depreciation_eur:
        items.append(item("equipment_excluded", "input"))
    if costs.personnel_per_fte_eur is not None and not (
        rules.per_fte_low_eur <= costs.personnel_per_fte_eur <= rules.per_fte_high_eur
    ):
        items.append(
            item(
                "per_fte",
                "input",
                amount=format_eur(costs.personnel_per_fte_eur),
                low=format_eur(rules.per_fte_low_eur),
                high=format_eur(rules.per_fte_high_eur),
            )
        )
    if costs.cap_applied:
        items.append(item("cap", "brief"))
    past = [year for year in costs.years if year < rules.rules_year]
    if past:
        items.append(item("retro_years", "fzulg", years=year_list(tuple(past))))
        items.append(item("reconstructed", "bsfz"))
    return tuple(items)
