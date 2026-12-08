from __future__ import annotations

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from fzulg_draft.records.enquiry import TEXT_FIELDS, Enquiry, YesNoUnknown, validate_enquiry
from fzulg_draft.samples import SAMPLES, load_sample

TODAY = date(2026, 12, 8)
Make = Callable[..., Enquiry]


def test_both_samples_validate() -> None:
    for name in SAMPLES:
        enquiry = validate_enquiry(load_sample(name), today=TODAY)
        assert enquiry.claim_years == (2026,)


def test_sample_values(musterfeld: Enquiry) -> None:
    assert musterfeld.employees == 85
    assert musterfeld.personnel_costs_eur == Decimal("280000")
    assert musterfeld.project_start == date(2025, 3, 1)
    assert musterfeld.equipment_exclusive is YesNoUnknown.UNKNOWN


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("time_share_pct", 101),
        ("time_share_pct", 0),
        ("employees", 0),
        ("problem", "short"),
        ("personnel_costs_eur", -1),
    ],
)
def test_field_limits(make_enquiry: Make, field: str, value: object) -> None:
    with pytest.raises(ValidationError) as err:
        make_enquiry(**{field: value})
    assert err.value.errors()[0]["loc"] == (field,)


def test_at_least_one_cost(make_enquiry: Make) -> None:
    with pytest.raises(ValidationError, match="Enter at least one R&D cost"):
        make_enquiry(personnel_costs_eur=0, contractor_costs_eur=0, equipment_depreciation_eur=0)


def test_claim_year_window(make_enquiry: Make) -> None:
    with pytest.raises(ValidationError, match="between 2022 and 2026") as err:
        make_enquiry(claim_years=[2021], project_start="2020-01-01")
    assert err.value.errors()[0]["loc"] == ("claim_years",)
    with pytest.raises(ValidationError, match="between 2022 and 2026"):
        make_enquiry(claim_years=[2027])


def test_claim_year_before_project_start(make_enquiry: Make) -> None:
    with pytest.raises(ValidationError, match="before the project start"):
        make_enquiry(claim_years=[2024])


def test_claim_years_deduplicated_and_sorted(make_enquiry: Make) -> None:
    assert make_enquiry(claim_years=[2026, 2025, 2026]).claim_years == (2025, 2026)


def test_project_start_is_first_of_month(make_enquiry: Make) -> None:
    assert make_enquiry(project_start="2025-03-17").project_start == date(2025, 3, 1)


def test_unknown_field_rejected(make_enquiry: Make) -> None:
    with pytest.raises(ValidationError):
        make_enquiry(surprise="x")


def test_today_is_required() -> None:
    with pytest.raises(ValidationError, match="today"):
        Enquiry.model_validate({k: v for k, v in load_sample("musterfeld").items() if k != "_source"})


def test_text_fields_have_labels() -> None:
    assert {"problem", "uncertainty", "novelty", "approach"} <= set(TEXT_FIELDS)
