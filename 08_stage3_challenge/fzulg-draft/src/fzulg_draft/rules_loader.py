"""Rules and wording live in config/*.toml, not in code. This module reads and checks them.

A scheme specialist can change rates, cue words, questions or activity templates without touching Python;
`fzulg-draft check-config` tells them exactly which file and key is wrong.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"

RULES_FILE = "rules_2026.toml"
SCREEN_FILE = "screen.toml"
ACTIVITIES_FILE = "activities.toml"

REQUIRED_NOTES = (
    "indicative", "sme_full_test", "time_share", "overhead", "contract_research", "equipment_unknown",
    "equipment_excluded", "retro_years", "reconstructed", "per_fte", "cap", "taxable_unknown", "not_taxable",
)  # fmt: skip
REQUIRED_SOURCES = ("brief", "fzulg", "bsfz", "input")
REQUIRED_QUESTIONS = (
    "uncertainty",
    "novelty",
    "systematic_approach",
    "state_of_the_art",
    "routine",
    "commercial",
)
REQUIRED_CUES = ("technical_uncertainty", "novelty_comparison", "approach", "routine", "commercial")
REQUIRED_FAILURE_REASONS = (
    "uncertainty_not_visible", "too_close_to_routine", "state_of_art_not_delimited", "work_packages_mismatch",
    "reconstructed_after_fact",
)  # fmt: skip


class ConfigError(ValueError):
    """A config file is missing a value or has a wrong one. The message starts with '<file>: <key>:'."""


@dataclass(frozen=True)
class CostRules:
    rules_year: int
    label: str
    contractor_share: Decimal
    eligible_cap_eur: Decimal
    rate_standard: Decimal
    rate_sme: Decimal
    sme_employee_limit: int  # SME if employees < this
    sme_revenue_limit_eur: Decimal  # and revenue <= this
    per_fte_low_eur: Decimal
    per_fte_high_eur: Decimal


@dataclass(frozen=True)
class ScreenRules:
    strong_min_hits: int
    routine_min_hits: int
    technical_uncertainty: tuple[str, ...]
    novelty_comparison: tuple[str, ...]
    approach: tuple[str, ...]
    routine: tuple[str, ...]
    commercial: tuple[str, ...]
    questions: Mapping[str, str]


@dataclass(frozen=True)
class ActivityTemplate:
    id: str
    title: str
    description: str
    triggers: tuple[str, ...]
    requires_contractor: bool = False
    always_suggest: bool = False


@dataclass(frozen=True)
class FailureReason:
    title: str
    text: str


@dataclass(frozen=True)
class Settings:
    rules: CostRules
    notes: Mapping[str, str]
    sources: Mapping[str, str]
    screen: ScreenRules
    activities: tuple[ActivityTemplate, ...]
    failure_reasons: Mapping[str, FailureReason]


def load_settings(config_dir: Path = DEFAULT_CONFIG_DIR) -> Settings:
    """Read and check the three config files. Raises ConfigError naming the file and key at fault."""
    rules_raw = _read(config_dir, RULES_FILE)
    screen_raw = _read(config_dir, SCREEN_FILE)
    activities_raw = _read(config_dir, ACTIVITIES_FILE)
    return Settings(
        rules=_cost_rules(rules_raw),
        notes=_text_table(rules_raw, RULES_FILE, "notes", REQUIRED_NOTES),
        sources=_text_table(rules_raw, RULES_FILE, "sources", REQUIRED_SOURCES),
        screen=_screen_rules(screen_raw),
        activities=_activities(activities_raw),
        failure_reasons=_failure_reasons(screen_raw),
    )


def _read(config_dir: Path, name: str) -> dict[str, Any]:
    path = config_dir / name
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{name}: file not found in {config_dir}") from None
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{name}: not valid TOML ({exc})") from None


def _get(raw: Mapping[str, Any], file: str, key: str) -> Any:
    if key not in raw:
        raise ConfigError(f"{file}: {key}: missing")
    return raw[key]


def _decimal(
    raw: Mapping[str, Any], file: str, key: str, *, low: Decimal, high: Decimal | None = None
) -> Decimal:
    value = _get(raw, file, key)
    if not isinstance(value, str):
        raise ConfigError(
            f'{file}: {key}: write amounts and rates as a string, e.g. "0.35", so they stay exact'
        )
    try:
        number = Decimal(value)
    except InvalidOperation:
        raise ConfigError(f"{file}: {key}: {value!r} is not a number") from None
    if number <= low or (high is not None and number > high):
        bound = f"above {low}" + (f" and at most {high}" if high is not None else "")
        raise ConfigError(f"{file}: {key}: {value} must be {bound}")
    return number


def _positive_int(raw: Mapping[str, Any], file: str, key: str) -> int:
    value = _get(raw, file, key)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ConfigError(f"{file}: {key}: must be a whole number of at least 1")
    return value


def _text_table(raw: Mapping[str, Any], file: str, table: str, required: tuple[str, ...]) -> dict[str, str]:
    values = _get(raw, file, table)
    missing = [key for key in required if not isinstance(values.get(key), str) or not values[key].strip()]
    if missing:
        raise ConfigError(f"{file}: {table}: missing or empty: {', '.join(missing)}")
    return {str(k): str(v) for k, v in values.items()}


def _cues(raw: Mapping[str, Any], file: str, key: str) -> tuple[str, ...]:
    value = raw.get(key)
    if not isinstance(value, list) or not value or not all(isinstance(c, str) and c.strip() for c in value):
        raise ConfigError(f"{file}: {key}: must be a non-empty list of words or phrases")
    return tuple(c.strip().lower() for c in value)


def _cost_rules(raw: Mapping[str, Any]) -> CostRules:
    f, one = RULES_FILE, Decimal(1)
    rules = CostRules(
        rules_year=_positive_int(raw, f, "rules_year"),
        label=str(_get(raw, f, "label")),
        contractor_share=_decimal(raw, f, "contractor_share", low=Decimal(0), high=one),
        eligible_cap_eur=_decimal(raw, f, "eligible_cap_eur", low=Decimal(0)),
        rate_standard=_decimal(raw, f, "rate_standard", low=Decimal(0), high=one),
        rate_sme=_decimal(raw, f, "rate_sme", low=Decimal(0), high=one),
        sme_employee_limit=_positive_int(raw, f, "sme_employee_limit"),
        sme_revenue_limit_eur=_decimal(raw, f, "sme_revenue_limit_eur", low=Decimal(0)),
        per_fte_low_eur=_decimal(raw, f, "per_fte_low_eur", low=Decimal(0)),
        per_fte_high_eur=_decimal(raw, f, "per_fte_high_eur", low=Decimal(0)),
    )
    if rules.per_fte_low_eur >= rules.per_fte_high_eur:
        raise ConfigError(f"{f}: per_fte_low_eur: must be below per_fte_high_eur")
    return rules


def _screen_rules(raw: Mapping[str, Any]) -> ScreenRules:
    f = SCREEN_FILE
    thresholds = _get(raw, f, "thresholds")
    cues = _get(raw, f, "cues")
    missing_cues = [key for key in REQUIRED_CUES if key not in cues]
    if missing_cues:
        raise ConfigError(f"{f}: cues: missing: {', '.join(missing_cues)}")
    return ScreenRules(
        strong_min_hits=_positive_int(thresholds, f, "strong_min_hits"),
        routine_min_hits=_positive_int(thresholds, f, "routine_min_hits"),
        technical_uncertainty=_cues(cues, f, "technical_uncertainty"),
        novelty_comparison=_cues(cues, f, "novelty_comparison"),
        approach=_cues(cues, f, "approach"),
        routine=_cues(cues, f, "routine"),
        commercial=_cues(cues, f, "commercial"),
        questions=_text_table(raw, f, "questions", REQUIRED_QUESTIONS),
    )


def _failure_reasons(raw: Mapping[str, Any]) -> dict[str, FailureReason]:
    f = SCREEN_FILE
    table = _get(raw, f, "failure_reasons")
    reasons: dict[str, FailureReason] = {}
    for key in REQUIRED_FAILURE_REASONS:
        entry = table.get(key)
        if not isinstance(entry, dict) or not entry.get("title") or not entry.get("text"):
            raise ConfigError(f"{f}: failure_reasons.{key}: needs a title and a text")
        reasons[key] = FailureReason(title=str(entry["title"]), text=str(entry["text"]))
    return reasons


def _activities(raw: Mapping[str, Any]) -> tuple[ActivityTemplate, ...]:
    f = ACTIVITIES_FILE
    entries = _get(raw, f, "activity")
    templates: list[ActivityTemplate] = []
    for i, entry in enumerate(entries):
        where = f"activity[{i}]"
        for key in ("id", "title", "description"):
            if not isinstance(entry.get(key), str) or not entry[key].strip():
                raise ConfigError(f"{f}: {where}.{key}: missing")
        templates.append(
            ActivityTemplate(
                id=entry["id"],
                title=entry["title"],
                description=entry["description"],
                triggers=_cues(entry, f, "triggers"),
                requires_contractor=bool(entry.get("requires_contractor", False)),
                always_suggest=bool(entry.get("always_suggest", False)),
            )
        )
    ids = [t.id for t in templates]
    if len(set(ids)) != len(ids):
        raise ConfigError(f"{f}: activity: ids must be unique")
    return tuple(templates)
