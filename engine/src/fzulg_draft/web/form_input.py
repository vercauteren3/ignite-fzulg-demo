"""Turn the enquiry form into an Enquiry, and an Enquiry back into form values.

The browser sends every value as text. This module reads amounts the way people type them ("280.000 €"),
months from `<input type="month">` and claim years from checkboxes, then lets the Enquiry model run every
other check. Each problem becomes one plain-English message next to its field; problems that belong to no
single field go under FORM_ERRORS_KEY.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from pydantic_core import ErrorDetails

from fzulg_draft.records.enquiry import Enquiry, validate_enquiry

FORM_ERRORS_KEY = "__all__"

AMOUNT_ERROR = "Enter a whole euro amount, e.g. 280000"
MONTH_ERROR = "Enter a month, e.g. 2025-03."
YEAR_ERROR = "Tick a year from the list."

EURO_FIELDS = (
    "annual_revenue_eur",
    "personnel_costs_eur",
    "contractor_costs_eur",
    "equipment_depreciation_eur",
)

# Pydantic error type -> message, filled from the error's context. too_short/too_long only arise for
# claim_years, the one list field.
_MESSAGES: dict[str, str] = {
    "missing": "Required.",
    "string_too_short": "Too short (min {min_length:,} characters).",
    "string_too_long": "Too long (max {max_length:,} characters).",
    "greater_than_equal": "Must be {ge:,} or more.",
    "greater_than": "Must be more than {gt:,}.",
    "less_than_equal": "Must be {le:,} or less.",
    "int_parsing": "Enter a whole number.",
    "int_from_float": "Enter a whole number.",
    "decimal_parsing": "Enter a number.",
    "too_short": "Tick at least one claim year.",
    "too_long": "Tick at most {max_length} claim years.",
}

_CURRENCY = re.compile(r"€|\beur\b", re.IGNORECASE)
# Digits, optionally grouped in threes by one consistent separator: 280000, 280.000, 280,000, 50 000.
_WHOLE_EUROS = re.compile(r"\d+|\d{1,3}(?P<sep>[.,' ])\d{3}(?:(?P=sep)\d{3})*")
_MONTH = re.compile(r"(?P<year>\d{4})-(?P<month>\d{2})")


def parse_euro_amount(raw: str) -> Decimal:
    """Read a whole euro amount typed by a person. Raises ValueError for decimals, signs or text."""
    text = _CURRENCY.sub("", raw.replace("\u00a0", " ")).strip()
    if not _WHOLE_EUROS.fullmatch(text):
        raise ValueError(AMOUNT_ERROR)
    return Decimal(re.sub(r"\D", "", text))


def parse_form(form: Mapping[str, str | list[str]], *, today: date) -> tuple[Enquiry | None, dict[str, str]]:
    """Validate a submitted form. Returns (enquiry, {}) or (None, {field or FORM_ERRORS_KEY: message})."""
    data, errors = _read_fields(form)
    try:
        enquiry = validate_enquiry(data, today=today)
    except ValidationError as exc:
        for error in exc.errors(include_url=False):
            loc = error["loc"]
            key = str(loc[0]) if loc else FORM_ERRORS_KEY
            errors.setdefault(key, _message(error))
        return None, errors
    if errors:  # a field we could not read is missing from data, so the model may still have passed
        return None, errors
    return enquiry, {}


def enquiry_to_form(enquiry: Enquiry) -> dict[str, str | list[str]]:
    """Form values for an enquiry, in the formats the browser sends back (so parse_form round-trips)."""
    form: dict[str, str | list[str]] = {}
    for name in Enquiry.model_fields:
        value = getattr(enquiry, name)
        if name == "project_start":
            form[name] = f"{value:%Y-%m}"
        elif name == "claim_years":
            form[name] = [str(year) for year in value]
        elif isinstance(value, Decimal):
            form[name] = _plain_number(value)
        else:
            form[name] = str(value)
    return form


def _read_fields(form: Mapping[str, str | list[str]]) -> tuple[dict[str, Any], dict[str, str]]:
    """Pick the Enquiry fields out of the form and convert the ones the model cannot read from text.

    Blank values are left out, so the model reports "Required." or uses the field's default.
    """
    data: dict[str, Any] = {}
    errors: dict[str, str] = {}
    for name in Enquiry.model_fields:
        if name not in form:
            continue
        if name == "claim_years":
            try:
                data[name] = [int(year) for year in _as_list(form[name])]
            except ValueError:
                errors[name] = YEAR_ERROR
            continue
        raw = _as_text(form[name]).strip()
        if not raw:
            continue
        try:
            data[name] = _convert(name, raw)
        except ValueError as exc:
            errors[name] = str(exc)
    return data, errors


def _convert(name: str, raw: str) -> Any:
    """Convert one non-blank text value; raises ValueError with the message to show."""
    if name in EURO_FIELDS:
        return parse_euro_amount(raw)
    if name == "project_start":
        return _parse_month(raw)
    return raw


def _parse_month(raw: str) -> date:
    """Read "YYYY-MM" from a month input as the first day of that month."""
    match = _MONTH.fullmatch(raw)
    if match is None:
        raise ValueError(MONTH_ERROR)
    try:
        return date(int(match["year"]), int(match["month"]), 1)
    except ValueError:
        raise ValueError(MONTH_ERROR) from None


def _as_text(value: str | list[str]) -> str:
    """A single form value; for a repeated field, the last one sent."""
    if isinstance(value, str):
        return value
    return value[-1] if value else ""


def _as_list(value: str | list[str]) -> list[str]:
    """Checkbox values without blanks."""
    values = [value] if isinstance(value, str) else value
    return [item.strip() for item in values if item.strip()]


def _message(error: ErrorDetails) -> str:
    """One pydantic error as a short sentence for a consultant."""
    kind, ctx = error["type"], error.get("ctx", {})
    if kind == "value_error":  # our own model checks: show their text without pydantic's "Value error, "
        return str(ctx.get("error", error["msg"]))
    if kind == "enum":
        choices = str(ctx["expected"]).replace("'", "")
        return f"Choose {choices}."
    if kind in _MESSAGES:
        return _MESSAGES[kind].format(**ctx)
    return error["msg"]


def _plain_number(value: Decimal) -> str:
    """A Decimal as plain digits, without exponent or trailing zeros: Decimal("14000000") -> "14000000"."""
    return format(value.normalize(), "f")
