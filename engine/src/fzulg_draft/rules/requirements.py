"""What the BSFZ application needs from the client, checked against the intake record by fixed rules.

The requirements live in config/requirements_fzulg.toml, each with its official source (the BSFZ form and
guide, the FZulG, Ignite's FZulG and BSFZ pages). This module only reads the record's field statuses:
- a field `missing` -> MISSING: ask the client;
- a field `inferred` or `check` that the analyst has not confirmed -> CONFIRM;
- otherwise (ok, entered, edited, confirmed) -> COVERED;
- a field an older record does not have counts as missing;
- a filing requirement (kind = "filing": Ignite's own task when filing) -> AT_FILING, never open;
- a value that breaks the rule outright (`fails_when`, e.g. R&D done for another company) -> FAILS;
- a requirement whose condition does not hold (e.g. contractor rules, no contractor costs) -> NOT_APPLICABLE.
No AI is involved: the same record always gives the same list.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from functools import cache
from pathlib import Path

from fzulg_draft.records.extraction_result import ExtractionResult, ReviewField, ReviewStatus, missing_field
from fzulg_draft.rules.rules_loader import DEFAULT_CONFIG_DIR, load_settings

REQUIREMENTS_FILE = "requirements_fzulg.toml"
WHEN = {"", "contractor", "equipment", "cooperation", "sme"}
KINDS = {"client", "filing"}
STAGES = {"bsfz", "finanzamt"}
PARTNERS = {"national_partner", "international_partner"}


class Status(StrEnum):
    FAILS = "fails"
    MISSING = "missing"
    CONFIRM = "confirm"
    COVERED = "covered"
    AT_FILING = "at_filing"
    NOT_APPLICABLE = "not_applicable"

    @property
    def is_open(self) -> bool:
        """Something still to collect or confirm before the application can be filed."""
        return self in (Status.FAILS, Status.MISSING, Status.CONFIRM)


# Why a conditional requirement applies, or does not (for the record's `application` list).
CONDITIONS = {
    "": "always",
    "contractor": "contractor costs are claimed",
    "equipment": "equipment depreciation is claimed",
    "cooperation": "the project is done with partners",
    "sme": "the company is an SME",
}


@dataclass(frozen=True)
class Requirement:
    id: str
    label: str
    group: str  # e.g. Eligibility, Company, Project: the part of the application it belongs to
    ask: str  # the plain question or task for the notes' to-do list
    how: str
    source_text: str  # e.g. "BSFZ form, part 4"
    fields: tuple[str, ...]
    when: str = ""
    stage: str = "bsfz"
    kind: str = "client"  # client: a fact in record fields · filing: Ignite's own task when filing
    fails_field: str = ""  # with fails_in or fails_before: a value that breaks the rule
    fails_in: tuple[str, ...] = ()
    fails_before: str = ""  # "YYYY-MM": a month value earlier than this breaks the rule
    open_field: str = ""  # with open_in: a value that answers the question but leaves work to do
    open_in: tuple[str, ...] = ()


@dataclass(frozen=True)
class RequirementResult:
    requirement: Requirement
    status: Status
    open_fields: tuple[ReviewField, ...] = ()  # the fields that are missing or still to confirm


@cache
def load_requirements(config_dir: Path = DEFAULT_CONFIG_DIR) -> tuple[Requirement, ...]:
    """The requirements in file order. Raises ValueError naming the entry at fault."""
    raw = tomllib.loads((config_dir / REQUIREMENTS_FILE).read_text(encoding="utf-8"))
    sources: dict[str, str] = raw["sources"]
    out: list[Requirement] = []
    for i, entry in enumerate(raw["requirement"]):
        key, detail = entry["source"]
        if key not in sources:
            raise ValueError(f"{REQUIREMENTS_FILE}: requirement[{i}]: unknown source {key!r}")
        when, stage, kind = entry.get("when", ""), entry.get("stage", "bsfz"), entry.get("kind", "client")
        if when not in WHEN or stage not in STAGES or kind not in KINDS:
            raise ValueError(
                f"{REQUIREMENTS_FILE}: requirement[{i}]: unknown when {when!r}, stage {stage!r} "
                f"or kind {kind!r}"
            )
        if bool(entry["fields"]) != (kind == "client"):
            raise ValueError(
                f"{REQUIREMENTS_FILE}: requirement[{i}]: client rules need fields, filing rules none"
            )
        fails = entry.get("fails_when", {})
        out.append(
            Requirement(
                id=entry["id"],
                label=entry["label"],
                group=entry["group"],
                ask=entry["ask"],
                how=entry["how"],
                source_text=f"{sources[key]}, {detail}",
                fields=tuple(entry["fields"]),
                when=when,
                stage=stage,
                kind=kind,
                fails_field=fails.get("field", ""),
                fails_in=tuple(fails.get("in", ())),
                fails_before=fails.get("before", ""),
                open_field=entry.get("open_when", {}).get("field", ""),
                open_in=tuple(entry.get("open_when", {}).get("in", ())),
            )
        )
    if len({r.id for r in out}) != len(out):
        raise ValueError(f"{REQUIREMENTS_FILE}: requirement ids must be unique")
    return tuple(out)


def check_requirements(record: ExtractionResult) -> tuple[RequirementResult, ...]:
    """Each requirement that applies to this record, with its status."""
    return tuple(
        r for r in assess({f.field: f for f in record.fields}) if r.status is not Status.NOT_APPLICABLE
    )


def assess(fields: Mapping[str, ReviewField]) -> tuple[RequirementResult, ...]:
    """Every requirement in the rule file, in file order, with its status: also those that do not apply."""
    has = {
        "": True,
        "contractor": _amount(fields, "costs.contractor_costs_eur") > 0,
        "equipment": _amount(fields, "costs.equipment_depreciation_eur") > 0,
        "cooperation": _value(fields, "funding_scan.collaboration") in PARTNERS
        or _value(fields, "project.project_type") == "cooperation",
        "sme": _sme(fields),
    }
    results = []
    for requirement in load_requirements():
        if not has[requirement.when]:
            results.append(RequirementResult(requirement, Status.NOT_APPLICABLE))
        elif _fails(fields, requirement):
            results.append(RequirementResult(requirement, Status.FAILS, (fields[requirement.fails_field],)))
        elif requirement.open_field and str(_value(fields, requirement.open_field)) in requirement.open_in:
            results.append(RequirementResult(requirement, Status.MISSING, (fields[requirement.open_field],)))
        elif requirement.kind == "filing":
            results.append(RequirementResult(requirement, Status.AT_FILING))
        else:
            results.append(_from_fields(requirement, [_field(fields, name) for name in requirement.fields]))
    return tuple(results)


def _from_fields(requirement: Requirement, fields: list[ReviewField]) -> RequirementResult:
    missing = tuple(f for f in fields if f.value is None or f.status is ReviewStatus.MISSING)
    unconfirmed = tuple(f for f in fields if f.status.needs_confirmation and not f.confirmed)
    if missing:
        return RequirementResult(requirement, Status.MISSING, missing)
    if unconfirmed:
        return RequirementResult(requirement, Status.CONFIRM, unconfirmed)
    return RequirementResult(requirement, Status.COVERED)


def _fails(fields: Mapping[str, ReviewField], requirement: Requirement) -> bool:
    if not requirement.fails_field:
        return False
    value = _value(fields, requirement.fails_field)
    if value is None:
        return False
    if requirement.fails_in:
        return str(value) in requirement.fails_in
    return bool(requirement.fails_before) and str(value)[:7] < requirement.fails_before


def _sme(fields: Mapping[str, ReviewField]) -> bool:
    """The brief's SME test, with the limits from config/rules_2026.toml."""
    if _value(fields, "company.employees") is None or _value(fields, "company.annual_revenue_eur") is None:
        return False
    rules = load_settings().rules
    return (
        _amount(fields, "company.employees") < rules.sme_employee_limit
        and _amount(fields, "company.annual_revenue_eur") <= rules.sme_revenue_limit_eur
    )


def _field(fields: Mapping[str, ReviewField], name: str) -> ReviewField:
    """The record's field; a field an older record does not have counts as missing."""
    return fields[name] if name in fields else missing_field(name)


def _value(fields: Mapping[str, ReviewField], name: str) -> object:
    field = fields.get(name)
    return None if field is None else field.value


def _amount(fields: Mapping[str, ReviewField], name: str) -> Decimal:
    value = _value(fields, name)
    try:
        return Decimal(str(value)) if value is not None else Decimal(0)
    except InvalidOperation:
        return Decimal(0)
