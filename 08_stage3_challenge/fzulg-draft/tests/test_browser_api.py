"""The browser version calls these functions with JSON text and gets JSON text back (Word as base64)."""

from __future__ import annotations

import base64
import io
import json

import docx

from fzulg_draft import browser_api

TODAY = "2026-12-08"


def test_form_spec_lists_groups_years_and_samples() -> None:
    spec = json.loads(browser_api.form_spec(TODAY))
    names = [field["name"] for group in spec["groups"] for field in group["fields"]]
    assert names[0] == "company_name"
    assert "uncertainty" in names
    assert spec["claim_years"] == [2022, 2023, 2024, 2025, 2026]
    assert set(spec["samples"]) == {"musterfeld", "website"}
    assert spec["labels"]["claim_years"] == "Claim years"
    assert "2026" in spec["rules_label"]


def test_sample_values_round_trip_into_the_sample_draft() -> None:
    values = browser_api.sample_values("musterfeld", TODAY)
    result = json.loads(browser_api.draft(values, TODAY, override=False))
    assert result["ok"] is True
    view = result["view"]
    assert view["credit"] == "€117,250"
    assert view["verdict"] == "Likely R&D"
    assert view["held"] is False
    assert [s["key"] for s in view["sections"]][:2] == ["summary", "uncertainty"]
    costs = next(s for s in view["sections"] if s["key"] == "costs")
    assert costs["table"]["rows"]
    assert result["markdown"].startswith("# Development of a sensor that warns of bearing damage")
    assert result["filename"] == "musterfeld-sensorik-gmbh-bsfz-draft"


def test_routine_sample_is_held_until_overridden() -> None:
    values = browser_api.sample_values("website", TODAY)
    held = json.loads(browser_api.draft(values, TODAY, override=False))["view"]
    assert held["held"] is True
    assert held["credit"] == ""
    drafted = json.loads(browser_api.draft(values, TODAY, override=True))["view"]
    assert drafted["held"] is False
    assert drafted["overridden"] is True


def test_bad_input_returns_field_errors_and_no_draft() -> None:
    values = json.loads(browser_api.sample_values("musterfeld", TODAY))
    values["personnel_costs_eur"] = "-5"
    values["time_share_pct"] = "150"
    result = json.loads(browser_api.draft(json.dumps(values), TODAY, override=False))
    assert result["ok"] is False
    assert set(result["errors"]) >= {"personnel_costs_eur", "time_share_pct"}
    assert "view" not in result


def test_unknown_sample_gives_an_empty_form() -> None:
    assert json.loads(browser_api.sample_values("nope", TODAY)) == {}


def test_word_is_a_real_docx() -> None:
    values = browser_api.sample_values("musterfeld", TODAY)
    data = base64.b64decode(browser_api.word(values, TODAY, override=False))
    document = docx.Document(io.BytesIO(data))
    assert any("bearing damage" in p.text for p in document.paragraphs)


def test_word_refuses_input_with_errors() -> None:
    assert browser_api.word(json.dumps({"company_name": "X"}), TODAY, override=False) == ""
