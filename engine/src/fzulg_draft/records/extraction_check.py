"""Step 2 for free-text enquiries: code checks what Claude extracted, so nothing invented reaches a draft.

For every field:
- the quote must appear in the enquiry (line breaks and repeated spaces may differ);
- a number must be readable from its own quote by `find_numbers`, and equal Claude's value;
- a month or year must appear in its quote;
- a value must have a quote, and a number must be stated, not inferred.
Then a few sanity rules, and a list of numbers in the enquiry that no field used (a fact Claude may have
missed). The result per field is ok, inferred (confirm), check (something does not match) or missing
(ask the client).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from fzulg_draft.ai.extraction import (
    SECTIONS,
    Confidence,
    ExtractedEnquiry,
    Month,
    Number,
    Understanding,
    Years,
)
from fzulg_draft.reports.text_helpers import MONTHS

_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "ten": 10, "eleven": 11, "twelve": 12, "eins": 1, "zwei": 2, "drei": 3, "vier": 4, "fünf": 5,
    "sechs": 6, "sieben": 7, "acht": 8, "neun": 9, "zehn": 10, "elf": 11, "zwölf": 12,
}  # fmt: skip
_GERMAN_MONTHS = ("januar", "februar", "märz", "april", "mai", "juni", "juli", "august", "september",
                  "oktober", "november", "dezember")  # fmt: skip
_MONTH_NUMBER = {
    name: i + 1 for names in (MONTHS, _GERMAN_MONTHS) for i, name in enumerate(n.lower() for n in names)
}
_SCALES = {"million": 10**6, "mio": 10**6, "mn": 10**6, "m": 10**6, "billion": 10**9, "mrd": 10**9,
           "bn": 10**9, "thousand": 10**3, "tsd": 10**3, "k": 10**3}  # fmt: skip

_NUMBER = re.compile(
    r"(?P<month>\b(?:" + "|".join(_MONTH_NUMBER) + r")\s+(?P<month_year>\d{4})\b)"
    r"|(?P<word>\b(?:" + "|".join(_WORDS) + r")\b)"
    r"|(?P<pre>\bEUR\b|€|\bEuro\b)?\s*"
    r"(?P<num>(?<![\d.,])\d{1,3}(?:(?P<sep>[.,'  ])\d{3})(?:(?P=sep)\d{3})*(?:[.,]\d+)?(?![\d])"
    r"|\d+(?:[.,]\d+)?)"
    r"(?:\s*(?P<scale>million|mio|mrd|billion|thousand|tsd|mn|bn|m|k)\b\.?)?"
    r"(?:\s*(?P<post>EUR\b|€|Euro\b))?"
    r"(?:\s*(?P<pct>%|percent\b|per cent\b|prozent\b))?",
    re.IGNORECASE,
)
_SPACE = re.compile(r"\s+")
_SECTION_META = {"confidence", "confidence_reason"}
_CONFIDENCE_ORDER: list[Confidence] = ["low", "medium", "high"]


class Status(StrEnum):
    OK = "ok"
    INFERRED = "inferred"  # follows from a stated fact: the consultant confirms it
    CHECK = "check"  # something does not match: the consultant must look
    MISSING = "missing"


@dataclass(frozen=True)
class FoundNumber:
    value: Decimal
    kind: str  # "eur" | "pct" | "year" | "count" | "number" | "month"
    text: str  # as written in the enquiry
    month: str | None = None  # "YYYY-MM" for kind "month"


@dataclass(frozen=True)
class FieldCheck:
    field: str
    status: Status
    message: str


@dataclass(frozen=True)
class SectionCheck:
    section: str
    claude: Confidence  # what Claude said
    final: Confidence  # after the code checks: never higher than Claude's, lower if a check failed
    claude_reason: str  # Claude's own reason, unchanged
    lowered_because: str | None = None  # the code's reason, when it lowered Claude's rating


@dataclass(frozen=True)
class ExtractionReport:
    fields: tuple[FieldCheck, ...]
    sections: tuple[SectionCheck, ...]
    warnings: tuple[str, ...]  # sanity rules across fields, and what Claude's reading flagged
    unused_numbers: tuple[str, ...]  # numbers in the enquiry that no field used


# What an email address and a phone number must look like (also used for what the analyst types).
CONTACT_FORMATS = {
    "contact.email": re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}"),
    "contact.phone": re.compile(r"\+?[\d\s()/.-]{6,}"),
}


def find_numbers(text: str) -> list[FoundNumber]:
    """Every number in a text, read the way people write them: 'EUR 280,000', '280.000 €', '14 Mio', '95k',
    '60%', 'Four', 'March 2025'. A thousands separator ('.', ',', ' ' or "'") is followed by exactly 3 digits.
    """
    found: list[FoundNumber] = []
    for match in _NUMBER.finditer(text):
        written = match.group().strip()
        if match["month"]:
            month = _MONTH_NUMBER[match["month"].split()[0].lower()]
            year = int(match["month_year"])
            found.append(FoundNumber(Decimal(year), "month", written, f"{year}-{month:02d}"))
        elif match["word"]:
            found.append(FoundNumber(Decimal(_WORDS[match["word"].lower()]), "count", written))
        elif match["num"]:
            found.append(_number(match, written))
    return found


def _number(match: re.Match[str], written: str) -> FoundNumber:
    raw = match["num"]
    if match["sep"]:  # 280,000 / 280.000 / 30 000; a trailing ',5' or '.5' after the groups is a decimal
        groups = re.match(r"\d{1,3}(?:[.,' \u202f]\d{3})+", raw)
        whole = groups.group() if groups else raw
        fraction = raw[len(whole) + 1 :]
        number = Decimal(re.sub(r"\D", "", whole) + (f".{fraction}" if fraction else ""))
    else:
        try:
            number = Decimal(raw.replace(",", "."))
        except InvalidOperation:  # pragma: no cover - the pattern only matches digits
            number = Decimal(0)
    if match["scale"]:
        number *= _SCALES[match["scale"].lower()]
    if match["pct"]:
        kind = "pct"
    elif match["pre"] or match["post"]:
        kind = "eur"
    elif not match["scale"] and number == number.to_integral() and 1990 <= number <= 2100:
        kind = "year"
    else:
        kind = "number"
    return FoundNumber(number.normalize(), kind, written)


def _normal(text: str) -> str:
    return _SPACE.sub(" ", text).strip()


def check_extraction(extracted: ExtractedEnquiry, enquiry_text: str) -> ExtractionReport:
    """Check every field of Claude's extraction against the enquiry text, then each section's confidence."""
    text = _normal(enquiry_text)
    fields: list[FieldCheck] = []
    sections: list[SectionCheck] = []
    for name in SECTIONS:
        section = getattr(extracted, name)
        checks = [_check_field(f"{name}.{key}", value, text) for key, value in _values(section)]
        fields.extend(checks)
        sections.append(_section_check(name, section, checks))
    warnings = (*understanding_warnings(extracted.understanding), *sanity_warnings(values_of(extracted)))
    return ExtractionReport(
        tuple(fields), tuple(sections), warnings, _unused_numbers(extracted, enquiry_text)
    )


def _values(section: BaseModel) -> list[tuple[str, BaseModel]]:
    """The section's sourced values, without its confidence fields."""
    return [(key, getattr(section, key)) for key in type(section).model_fields if key not in _SECTION_META]


def _section_check(name: str, section: BaseModel, checks: list[FieldCheck]) -> SectionCheck:
    """Code caps Claude's confidence: a failed check means low; inferred or missing values at most medium."""
    claude: Confidence = section.confidence  # type: ignore[attr-defined]
    statuses = {check.status for check in checks}
    if Status.CHECK in statuses:
        cap: Confidence = "low"
        why = "a check failed"
    elif statuses & {Status.INFERRED, Status.MISSING}:
        cap, why = "medium", "some values are inferred or missing"
    else:
        cap, why = "high", ""
    final = min(claude, cap, key=_CONFIDENCE_ORDER.index)
    reason = section.confidence_reason  # type: ignore[attr-defined]
    return SectionCheck(name, claude, final, reason, why if final != claude else None)


def understanding_warnings(u: Understanding) -> tuple[str, ...]:
    warnings = [f"Unclear in the enquiry: {item}" for item in u.ambiguities]
    if u.instructions_in_text:
        warnings.append("The enquiry contains text that tries to give instructions; it was ignored.")
    if u.project_count != 1:
        warnings.append(f"The enquiry describes {u.project_count} projects; the form takes one at a time.")
    if u.part_of_group == "yes":
        warnings.append(
            "The client belongs to a group: the full SME test with group figures decides the rate."
        )
    elif u.part_of_group != "no":
        warnings.append("Group membership is not ruled out: check the full SME test (linked companies).")
    return tuple(warnings)


def _check_field(name: str, field: BaseModel, text: str) -> FieldCheck:  # noqa: PLR0911, PLR0912 - one exit per rule
    value, quote, basis = field.value, field.quote, field.basis  # type: ignore[attr-defined]
    if basis == "not_given":
        if value not in (None, []) or quote:
            return FieldCheck(name, Status.CHECK, "Marked as not given, but a value or quote was filled in.")
        return FieldCheck(name, Status.MISSING, "Not in the enquiry: ask the client.")
    if value in (None, []) or not quote:
        return FieldCheck(name, Status.CHECK, "A value needs a quote from the enquiry, and the reverse.")
    if _normal(quote) not in text:
        return FieldCheck(name, Status.CHECK, f"The quote is not in the enquiry: “{quote}”.")
    numbers = find_numbers(_normal(quote))
    if isinstance(field, Number):
        if basis != "stated":
            return FieldCheck(name, Status.CHECK, "A number must be stated by the client, not inferred.")
        written = [n for n in numbers if n.kind != "month"]
        if not any(n.value == Decimal(str(value)).normalize() for n in written):
            seen = ", ".join(n.text for n in written) or "no number"
            return FieldCheck(name, Status.CHECK, f"{_plain(value)} is not what the quote says ({seen}).")
    if isinstance(field, Month) and not any(n.month == value for n in numbers):
        return FieldCheck(name, Status.CHECK, f"{value} is not the month in the quote.")
    if isinstance(field, Years):
        quoted = {int(n.value) for n in numbers if n.kind == "year"}
        if missing := [year for year in value if year not in quoted]:
            return FieldCheck(name, Status.CHECK, f"Year(s) {missing} not in the quote.")
    if name.startswith("contact.") and basis == "inferred":
        return FieldCheck(name, Status.CHECK, "Contact details must be copied from the text, not inferred.")
    if name in CONTACT_FORMATS and not CONTACT_FORMATS[name].fullmatch(_normal(str(value))):
        return FieldCheck(name, Status.CHECK, f"“{value}” does not look like a valid {name.split('.')[1]}.")
    if basis == "inferred":
        return FieldCheck(name, Status.INFERRED, f"Inferred from “{_normal(quote)}”: confirm.")
    return FieldCheck(name, Status.OK, f"From “{_normal(quote)}”.")


def _plain(number: float) -> str:
    """15000000, not 1.5e+07: a number as the analyst would write it."""
    return str(int(number)) if float(number).is_integer() else str(number)


def _start_year(values: Mapping[str, Any]) -> int | None:
    """The project's start year, or None when there is no start written as YYYY-MM."""
    start = values.get("project.project_start")
    match = re.fullmatch(r"(\d{4})-\d\d", start) if isinstance(start, str) else None
    return int(match.group(1)) if match else None


def sanity_warnings(values: Mapping[str, Any]) -> tuple[str, ...]:
    """Rules across fields, on values keyed 'section.field' (Claude's answer or the analyst's form)."""
    warnings: list[str] = []
    share, team, employees = (
        values.get("team.time_share_pct"),
        values.get("team.team_size"),
        values.get("company.employees"),
    )
    if share is not None and not 0 < share <= 100:
        warnings.append(f"Time share of {share:g}% is more than 100% or not positive.")
    if team is not None and employees is not None and team > employees:
        warnings.append("There are more people on the project than the company employs.")
    costs = [
        v
        for key in (
            "costs.personnel_costs_eur",
            "costs.contractor_costs_eur",
            "costs.equipment_depreciation_eur",
        )
        if (v := values.get(key))
    ]
    revenue = values.get("company.annual_revenue_eur")
    if revenue is not None and costs and sum(costs) > revenue:
        warnings.append("The yearly R&D costs are higher than the company's annual revenue.")
    start, claims = _start_year(values), values.get("claim.claim_years") or []
    if start and claims and min(claims) < start:
        warnings.append("A claim year is before the project started.")
    return (*warnings, *_scan_warnings(values, costs))


# Upper limit of each project-volume band in the website scan (EUR).
_VOLUME_LIMITS = {"under_100k": 100_000, "100k_500k": 500_000, "500k_2_5m": 2_500_000}


def _scan_warnings(values: Mapping[str, Any], yearly_costs: list[Any]) -> list[str]:
    """Where the website-scan answers contradict the other facts."""
    warnings = []
    if (
        values.get("funding_scan.collaboration") == "alone"
        and values.get("project.project_type") == "cooperation"
    ):
        warnings.append(
            "The funding scan says the client works alone, but the project is described as a cooperation "
            "with partners."
        )
    stage, start = values.get("funding_scan.project_stage"), _start_year(values)
    claims = values.get("claim.claim_years") or []
    if stage == "idea_planning" and start and claims and start < min(claims):
        warnings.append(
            "The funding scan says the project has not begun (idea or planning), but it started in "
            f"{values['project.project_start']}."
        )
    limit = _VOLUME_LIMITS.get(values.get("funding_scan.project_volume") or "")
    if limit is not None and yearly_costs and sum(yearly_costs) > limit:
        warnings.append(
            "The planned project volume in the funding scan is lower than one year of the stated costs."
        )
    return warnings


def values_of(e: ExtractedEnquiry) -> dict[str, Any]:
    """Claude's values keyed 'section.field'."""
    return {
        f"{name}.{key}": field.value  # type: ignore[attr-defined]
        for name in SECTIONS
        for key, field in _values(getattr(e, name))
    }


def _unused_numbers(e: ExtractedEnquiry, enquiry_text: str) -> tuple[str, ...]:
    """Numbers in the enquiry that no number, month or year field took: possibly a missed fact."""
    used: set[Decimal] = set()
    months: set[str] = set()
    for _, field in (pair for name in SECTIONS for pair in _values(getattr(e, name))):
        if isinstance(field, Number) and field.value is not None:
            used.add(Decimal(str(field.value)).normalize())
        elif isinstance(field, Years) and field.value:
            used.update(Decimal(year) for year in field.value)
        elif isinstance(field, Month) and field.value:
            months.add(field.value)
    return tuple(
        _normal(n.text)
        for n in find_numbers(enquiry_text)
        if (n.month not in months if n.kind == "month" else n.value not in used)
    )


def unused_euro_amounts(unused: Sequence[str]) -> tuple[str, ...]:
    """The euro amounts among the unused numbers, as written: a cost the estimate may have missed, such as a
    second year's personnel costs."""
    return tuple(text for text in unused if any(n.kind == "eur" for n in find_numbers(text)))


# The same client sentence in two project fields: (field that keeps it, field that loses it). A work plan or
# success criteria copied from the approach would make the checklist count a missing item as answered.
COPIED_TEXT = (("approach", "work_plan"), ("approach", "success_criteria"), ("beyond_routine", "novelty"))


def drop_copied_text(extracted: ExtractedEnquiry) -> ExtractedEnquiry:
    """Clear a project field whose text only repeats (part of) another field (see COPIED_TEXT), so it stays
    open."""
    project = extracted.project
    cleared = {}
    for keep, drop in COPIED_TEXT:
        kept, dropped = getattr(project, keep).value, getattr(project, drop).value
        if kept and dropped and _same_text(kept, dropped):
            cleared[drop] = getattr(project, drop).model_copy(
                update={"value": None, "quote": None, "basis": "not_given"}
            )
    if not cleared:
        return extracted
    return extracted.model_copy(update={"project": project.model_copy(update=cleared)})


def _same_text(kept: str, dropped: str) -> bool:
    """The dropped field adds nothing: its text is the kept field's text or a part of it."""
    return _normal(dropped).rstrip(".").casefold() in _normal(kept).casefold()
