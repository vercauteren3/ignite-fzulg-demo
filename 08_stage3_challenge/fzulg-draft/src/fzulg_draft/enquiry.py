"""The enquiry a consultant enters, with every input check in one place.

Validation needs today's date (claim years may go back at most four years), so build enquiries with
`validate_enquiry(data, today=...)`. Library code never calls date.today(): the same input always gives the
same result.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator

MAX_YEARS_BACK = 4  # FZulG: claims may go back up to four years (brief, Track B)
EARLIEST_START = date(1990, 1, 1)
MAX_TEXT = 5000
MAX_EUR = Decimal(10**10)

# Free-text fields the screen and the draft quote from, with the label shown next to each quote.
TEXT_FIELDS: dict[str, str] = {
    "problem": "What problem are you solving?",
    "uncertainty": "What makes it technically uncertain?",
    "novelty": "What is new?",
    "approach": "How are you tackling it?",
    "success_criteria": "How will you measure success?",
    "beyond_routine": "Why can't routine engineering solve it?",
    "contractor_description": "Contractors and what they do",
    "equipment_description": "Equipment that is depreciated",
}


class YesNoUnknown(StrEnum):
    YES = "yes"
    NO = "no"
    UNKNOWN = "unknown"


class Enquiry(BaseModel):
    """One client enquiry. Free text is kept exactly as written (only outer whitespace is trimmed)."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    company_name: str = Field(min_length=2, max_length=200)
    business_description: str = Field(min_length=5, max_length=2000)
    taxable_in_germany: YesNoUnknown
    employees: int = Field(ge=1, le=1_000_000)
    annual_revenue_eur: Decimal = Field(ge=0, le=Decimal(10**12))
    project_title: str = Field(default="", max_length=200)
    problem: str = Field(min_length=20, max_length=MAX_TEXT)
    uncertainty: str = Field(default="", max_length=MAX_TEXT)
    novelty: str = Field(default="", max_length=MAX_TEXT)
    approach: str = Field(default="", max_length=MAX_TEXT)
    success_criteria: str = Field(default="", max_length=MAX_TEXT)  # measurable targets, as stated
    beyond_routine: str = Field(default="", max_length=MAX_TEXT)  # why routine engineering cannot solve it
    project_start: date
    team_size: int = Field(ge=1, le=10_000)
    time_share_pct: Decimal = Field(gt=0, le=100)
    team_roles: str = Field(default="", max_length=200)  # 'engineers': the summary says who does the work
    personnel_costs_eur: Decimal = Field(ge=0, le=MAX_EUR)
    contractor_costs_eur: Decimal = Field(ge=0, le=MAX_EUR)
    contractor_description: str = Field(default="", max_length=MAX_TEXT)
    equipment_depreciation_eur: Decimal = Field(ge=0, le=MAX_EUR)
    equipment_description: str = Field(default="", max_length=MAX_TEXT)
    equipment_exclusive: YesNoUnknown = YesNoUnknown.UNKNOWN
    claim_years: tuple[int, ...] = Field(min_length=1, max_length=MAX_YEARS_BACK + 1)

    @field_validator("project_start")
    @classmethod
    def _first_of_month(cls, value: date) -> date:
        if value < EARLIEST_START:
            raise ValueError(f"Enter a project start from {EARLIEST_START.year} onwards.")
        return value.replace(day=1)

    @field_validator("claim_years")
    @classmethod
    def _claim_years(cls, value: tuple[int, ...], info: ValidationInfo) -> tuple[int, ...]:
        today = (info.context or {}).get("today")
        if not isinstance(today, date):
            raise ValueError(
                "internal error: validation needs today's date (use validate_enquiry(..., today=...))"
            )
        first, last = today.year - MAX_YEARS_BACK, today.year
        years = tuple(sorted(set(value)))
        if years[0] < first or years[-1] > last:
            raise ValueError(
                f"Claim years must be between {first} and {last} "
                f"(the Forschungszulage can go back up to {MAX_YEARS_BACK} years)."
            )
        start = info.data.get("project_start")
        if isinstance(start, date) and years[0] < start.year:
            raise ValueError(f"Claim year {years[0]} is before the project start ({start:%B %Y}).")
        return years

    @model_validator(mode="after")
    def _some_cost(self) -> Self:
        if not (self.personnel_costs_eur or self.contractor_costs_eur or self.equipment_depreciation_eur):
            raise ValueError("Enter at least one R&D cost: personnel, contractors or depreciation.")
        return self


def validate_enquiry(data: Mapping[str, Any], *, today: date) -> Enquiry:
    """Validate raw enquiry data (form or JSON). Raises pydantic.ValidationError, one entry per problem."""
    return Enquiry.model_validate(dict(data), context={"today": today})
