"""How each extraction field is shown to the analyst: a plain label, main or more details, and its input.

The meaning of each field lives in the schema's descriptions (extraction.py); this file only adds what a
form needs. Main details are what an analyst knows after a first call; more details are optional.
"""

from __future__ import annotations

from typing import Literal

Group = Literal["main", "more"]

# field: (label, group, kind). kind: text, textarea, number, month, years or choice.
FIELD_GUIDE: dict[str, tuple[str, Group, str]] = {
    "funding_scan.applicant_type": ("Who is applying?", "main", "choice"),
    "funding_scan.project_theme": ("What is the project about?", "main", "choice"),
    "funding_scan.collaboration": ("Working alone or with partners?", "main", "choice"),
    "funding_scan.project_stage": ("Project stage", "main", "choice"),
    "funding_scan.project_volume": ("Total project or investment volume", "main", "choice"),
    "contact.first_name": ("First name", "main", "text"),
    "contact.last_name": ("Last name", "main", "text"),
    "contact.email": ("Email", "main", "text"),
    "contact.phone": ("Phone", "main", "text"),
    "contact.role": ("Role", "more", "text"),
    "contact.address": ("Company address", "more", "textarea"),
    "company.company_name": ("Company name", "main", "text"),
    "company.legal_form": ("Legal form", "more", "text"),
    "company.city": ("City", "more", "text"),
    "company.business_description": ("What the company does", "more", "textarea"),
    "company.industry": ("Industry", "more", "text"),
    "company.employees": ("Employees", "main", "number"),
    "company.annual_revenue_eur": ("Annual revenue (€)", "main", "number"),
    "company.taxable_in_germany": ("Taxable in Germany", "more", "choice"),
    "company.elster_certificate": ("ELSTER organisation certificate", "more", "choice"),
    "company.linked_companies": ("Linked companies (group)", "more", "textarea"),
    "company.figures_3_years": ("Figures, last 3 closed years", "more", "textarea"),
    "project.project_title": ("Project title", "more", "text"),
    "project.problem": ("Project goal", "main", "textarea"),
    "project.uncertainty": ("Technical uncertainty", "main", "textarea"),
    "project.novelty": ("What is new", "more", "textarea"),
    "project.approach": ("How they test it (approach)", "main", "textarea"),
    "project.technical_field": ("Technical field", "more", "text"),
    "project.project_type": ("Project type", "more", "choice"),
    "project.project_start": ("Project start", "more", "month"),
    "project.project_end": ("Project end", "more", "month"),
    "project.earlier_bsfz_decision": ("Earlier BSFZ application", "more", "textarea"),
    "project.success_criteria": ("Success criteria", "more", "textarea"),
    "project.beyond_routine": ("Where routine work ends", "more", "textarea"),
    "project.work_plan": ("Work plan", "more", "textarea"),
    "project.horizon_keywords": ("Horizon and keywords", "more", "text"),
    "project.partners": ("Cooperation partners", "more", "textarea"),
    "team.team_size": ("People on the project", "main", "number"),
    "team.team_roles": ("Their roles", "more", "text"),
    "team.time_share_pct": ("Time on the project (%)", "main", "number"),
    "team.time_records": ("Time records kept", "more", "choice"),
    "costs.cost_year": ("Year of the cost figures", "more", "years"),
    "costs.personnel_costs_eur": ("Personnel costs per year (€)", "main", "number"),
    "costs.contractor_costs_eur": ("Contract research per year (€)", "main", "number"),
    "costs.contractor": ("Contractor", "more", "text"),
    "costs.contractor_details": ("Contractor details", "more", "textarea"),
    "costs.equipment_depreciation_eur": ("Equipment depreciation per year (€)", "main", "number"),
    "costs.equipment": ("Equipment", "more", "text"),
    "costs.equipment_details": ("Equipment details", "more", "textarea"),
    "costs.equipment_project_only": ("Equipment used only for this project", "more", "choice"),
    "costs.other_public_funding": ("Other public funding", "more", "text"),
    "claim.claim_years": ("Claim year(s)", "main", "years"),
}

# How each choice option reads on the form and in the report, worded as on Ignite's website scan.
OPTION_LABELS: dict[str, str] = {
    "yes": "Yes",
    "no": "No",
    "company": "Company",
    "research_institution": "Research institution",
    "sole_proprietor": "Sole proprietor or self-employed",
    "start_up": "Start-up",
    "government": "Government or public authority",
    "educational_institution": "Educational institution",
    "research_development": "Research and development",
    "digitalisation": "Digitalisation",
    "business_model_innovation": "Business model innovation",
    "energy_resource_efficiency": "Energy and resource efficiency",
    "climate_cleantech_environment": "Climate, clean technology and environment",
    "investment_regional_development": "Investment and regional development",
    "other": "Other",
    "alone": "Working alone",
    "national_partner": "Partner in the same country",
    "international_partner": "International partner",
    "idea_planning": "Idea or planning",
    "ongoing": "In progress",
    "completed": "Completed",
    "under_100k": "Under €100,000",
    "100k_500k": "€100,000–€500,000",
    "500k_2_5m": "€500,000–€2.5 million",
    "over_2_5m": "Over €2.5 million",
    "own_project": "Own project",
    "contract_research_for_others": "Research for another company",
    "cooperation": "Joint project with partners",
}

# Counts are whole numbers; everything else numeric may have decimals.
WHOLE_NUMBERS = {"company.employees", "team.team_size"}


def label(field: str) -> str:
    return FIELD_GUIDE[field][0]


def show_choice(value: object) -> str:
    """A choice value as words ('In progress'); text typed under 'Other' unchanged."""
    return OPTION_LABELS.get(str(value), str(value))
