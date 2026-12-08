"""Form parsing: amounts typed the way people type them, plain-English errors, and a lossless round trip."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.web.form_input import FORM_ERRORS_KEY, enquiry_to_form, parse_euro_amount, parse_form

TODAY = date(2026, 12, 8)
AMOUNT_ERROR = "Enter a whole euro amount, e.g. 280000"

# What the browser sends for the brief's sample: every value is a string, claim years are checkbox values.
SAMPLE_FORM: dict[str, str | list[str]] = {
    "company_name": "Musterfeld Sensorik GmbH",
    "business_description": "Augsburg. Makes vibration sensors for industrial pumps.",
    "taxable_in_germany": "yes",
    "employees": "85",
    "annual_revenue_eur": "14.000.000 €",
    "project_title": "",
    "problem": "They want a sensor that warns of bearing damage in a pump weeks before it fails, "
    "running on a small battery-powered chip.",
    "uncertainty": "Nobody knows yet whether the early signal of damage can be told apart from normal pump "
    "noise with so little computing power on the chip.",
    "novelty": "Warning of bearing damage weeks before a pump fails, computed on a small "
    "battery-powered chip.",
    "approach": "They are testing three signal-processing methods on a test rig.",
    "project_start": "2025-03",
    "team_size": "4",
    "time_share_pct": "60",
    "personnel_costs_eur": "280,000",
    "contractor_costs_eur": "50000",
    "contractor_description": "University lab that runs part of the signal-processing research "
    "under contract",
    "equipment_depreciation_eur": "20 000",
    "equipment_description": "Test rig",
    "equipment_exclusive": "unknown",
    "claim_years": ["2026"],
}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("280.000 €", 280000), ("280,000", 280000), (" 280000 ", 280000), ("EUR 50 000", 50000), ("0", 0)],
)
def test_parse_euro_amount_accepts_common_spellings(raw: str, expected: int) -> None:
    assert parse_euro_amount(raw) == Decimal(expected)


@pytest.mark.parametrize("raw", ["1.5", "abc", "-5", "", "1.234,56", "28.00.00", "50 0"])
def test_parse_euro_amount_rejects_decimals_and_text(raw: str) -> None:
    with pytest.raises(ValueError, match=AMOUNT_ERROR):
        parse_euro_amount(raw)


def test_sample_form_parses_to_the_sample_enquiry(musterfeld: Enquiry) -> None:
    enquiry, errors = parse_form(SAMPLE_FORM, today=TODAY)
    assert errors == {}
    assert enquiry == musterfeld


def test_enquiry_to_form_round_trips(musterfeld: Enquiry, website: Enquiry) -> None:
    for sample in (musterfeld, website):
        assert parse_form(enquiry_to_form(sample), today=TODAY) == (sample, {})


def test_enquiry_to_form_uses_browser_formats(musterfeld: Enquiry) -> None:
    form = enquiry_to_form(musterfeld)
    assert form["project_start"] == "2025-03"
    assert form["claim_years"] == ["2026"]
    assert form["annual_revenue_eur"] == "14000000"
    assert form["equipment_exclusive"] == "unknown"


def test_time_share_over_100_is_a_field_error() -> None:
    enquiry, errors = parse_form({**SAMPLE_FORM, "time_share_pct": "150"}, today=TODAY)
    assert enquiry is None
    assert errors == {"time_share_pct": "Must be 100 or less."}


def test_all_costs_zero_is_a_form_error() -> None:
    zero = {"personnel_costs_eur": "0", "contractor_costs_eur": "0", "equipment_depreciation_eur": "0"}
    enquiry, errors = parse_form({**SAMPLE_FORM, **zero}, today=TODAY)
    assert enquiry is None
    assert "at least one R&D cost" in errors[FORM_ERRORS_KEY]
    assert not errors[FORM_ERRORS_KEY].startswith("Value error")


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("company_name", "", "Required."),
        ("employees", "  ", "Required."),
        ("personnel_costs_eur", "", "Required."),
        ("contractor_costs_eur", "-5", AMOUNT_ERROR),
        ("employees", "0", "Must be 1 or more."),
        ("employees", "eighty", "Enter a whole number."),
        ("time_share_pct", "0", "Must be more than 0."),
        ("uncertainty", "x" * 5001, "Too long (max 5,000 characters)."),
        ("problem", "Too short.", "Too short (min 20 characters)."),
        ("project_start", "March 2025", "Enter a month, e.g. 2025-03."),
        ("taxable_in_germany", "maybe", "Choose yes, no or unknown."),
        ("claim_years", [], "Tick at least one claim year."),
        ("claim_years", ["twenty"], "Tick a year from the list."),
    ],
)
def test_field_errors_are_plain_english(field: str, value: str | list[str], message: str) -> None:
    enquiry, errors = parse_form({**SAMPLE_FORM, field: value}, today=TODAY)
    assert enquiry is None
    assert errors == {field: message}


def test_claim_year_rule_message_has_no_pydantic_prefix() -> None:
    _, errors = parse_form({**SAMPLE_FORM, "claim_years": ["2021"]}, today=TODAY)
    assert errors == {
        "claim_years": "Claim years must be between 2022 and 2026 (the Forschungszulage can go "
        "back up to 4 years)."
    }


def test_blank_optional_fields_take_their_defaults() -> None:
    form = {**SAMPLE_FORM, "equipment_exclusive": "", "novelty": " "}
    enquiry, errors = parse_form(form, today=TODAY)
    assert errors == {}
    assert enquiry is not None
    assert enquiry.equipment_exclusive == "unknown"
    assert enquiry.novelty == ""


def test_unknown_form_keys_are_ignored() -> None:
    enquiry, errors = parse_form({**SAMPLE_FORM, "submit": "Draft"}, today=TODAY)
    assert errors == {}
    assert enquiry is not None
