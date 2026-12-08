"""The command line: draft from a file or a sample, check the config, and fail clearly on bad input."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from fzulg_draft.command_line import main
from fzulg_draft.samples import load_sample

TODAY = ["--today", "2026-12-08"]


def _write(tmp_path: Path, data: object, name: str = "enquiry.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_draft_sample_prints_markdown(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["draft", "--sample", "musterfeld", *TODAY]) == 0
    out = capsys.readouterr().out
    assert "# Development of a sensor that warns of bearing damage" in out
    assert "€117,250" in out


def test_draft_from_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(tmp_path, load_sample("website"))
    assert main(["draft", str(path), *TODAY]) == 0
    assert "Draft held" in capsys.readouterr().out
    assert main(["draft", str(path), "--override", *TODAY]) == 0
    assert "Overridden by consultant" in capsys.readouterr().out


def test_missing_file(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["draft", "missing.json", *TODAY]) == 2
    assert "not found" in capsys.readouterr().err


def test_broken_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    assert main(["draft", str(path), *TODAY]) == 2
    assert "not valid JSON" in capsys.readouterr().err


def test_invalid_field_is_named(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _write(tmp_path, {**load_sample("musterfeld"), "time_share_pct": 150})
    assert main(["draft", str(path), *TODAY]) == 2
    err = capsys.readouterr().err
    assert "time_share_pct" in err
    assert "100" in err


def test_word_output(tmp_path: Path) -> None:
    out = tmp_path / "draft.docx"
    assert main(["draft", "--sample", "musterfeld", "--format", "docx", "--out", str(out), *TODAY]) == 0
    assert out.read_bytes()[:2] == b"PK"


def test_word_needs_out(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["draft", "--sample", "musterfeld", "--format", "docx", *TODAY]) == 2
    assert "--out" in capsys.readouterr().err


def test_check_config(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["check-config"]) == 0
    assert "Config OK" in capsys.readouterr().out
    assert main(["check-config", "--config-dir", str(tmp_path)]) == 2
    assert "rules_2026.toml" in capsys.readouterr().err


def test_extract_without_credentials_explains_how_to_sign_in(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", "/nonexistent")  # no `ant auth login` profile either
    assert main(["extract", "--sample", "musterfeld"]) == 2
    assert "ant auth login" in capsys.readouterr().err


def test_extract_checks_a_saved_answer(tmp_path: Path) -> None:
    out = tmp_path / "result.json"
    fixture = Path(__file__).parent / "fixtures" / "musterfeld_extracted.json"
    assert main(["extract", "--sample", "musterfeld", "--claude-json", str(fixture), "--out", str(out)]) == 0
    result = json.loads(out.read_text(encoding="utf-8"))
    assert result["summary"] == {
        "ok": 20,
        "inferred": 8,
        "check": 0,
        "missing": 24,
        "entered": 0,
        "edited": 0,
    }
    assert result["ready_for_report"] is False
    assert result["run"]["source"] == "saved answer: musterfeld_extracted.json"
    employees = next(f for f in result["fields"] if f["field"] == "company.employees")
    assert (employees["value"], employees["status"]) == (85, "ok")
