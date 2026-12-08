from __future__ import annotations

import shutil
from decimal import Decimal
from pathlib import Path

import pytest

from fzulg_draft.rules.rules_loader import DEFAULT_CONFIG_DIR, ConfigError, load_settings


def test_default_config_loads_brief_values() -> None:
    s = load_settings(DEFAULT_CONFIG_DIR)
    assert s.rules.rate_sme == Decimal("0.35")
    assert s.rules.rate_standard == Decimal("0.25")
    assert s.rules.contractor_share == Decimal("0.70")
    assert s.rules.eligible_cap_eur == Decimal("12000000")
    assert s.rules.sme_employee_limit == 250
    assert s.rules.sme_revenue_limit_eur == Decimal("50000000")
    assert "ob" in s.screen.technical_uncertainty
    assert set(s.screen.questions) >= {"uncertainty", "novelty", "systematic_approach", "state_of_the_art"}
    assert [a.id for a in s.activities][:3] == ["feasibility", "compare-methods", "experimental-testing"]
    assert "uncertainty_not_visible" in s.failure_reasons


def _copy_config(tmp_path: Path) -> Path:
    target = tmp_path / "config"
    shutil.copytree(DEFAULT_CONFIG_DIR, target)
    return target


def test_rate_above_one_is_rejected_with_file_and_key(tmp_path: Path) -> None:
    cfg = _copy_config(tmp_path)
    rules = cfg / "rules_2026.toml"
    rules.write_text(rules.read_text().replace('rate_sme = "0.35"', 'rate_sme = "1.5"'))
    with pytest.raises(ConfigError, match=r"rules_2026\.toml: rate_sme"):
        load_settings(cfg)


def test_float_money_is_rejected(tmp_path: Path) -> None:
    cfg = _copy_config(tmp_path)
    rules = cfg / "rules_2026.toml"
    rules.write_text(rules.read_text().replace('rate_sme = "0.35"', "rate_sme = 0.35"))
    with pytest.raises(ConfigError, match="string"):
        load_settings(cfg)


def test_missing_question_is_rejected(tmp_path: Path) -> None:
    cfg = _copy_config(tmp_path)
    screen = cfg / "screen.toml"
    text = "\n".join(line for line in screen.read_text().splitlines() if not line.startswith("novelty = "))
    screen.write_text(text)
    with pytest.raises(ConfigError, match=r"screen\.toml: questions"):
        load_settings(cfg)
