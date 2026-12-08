"""docs/RULES.md: every rule the tool applies and where it comes from, written from the rule files themselves.

    python -m fzulg_draft.rules.rules_doc > docs/RULES.md

Two files hold all rules: config/requirements_fzulg.toml (what the BSFZ application and the tax-office claim
need, each with its official source) and config/rules_2026.toml (the brief's cost-estimate rules and the
checklist notes). A test keeps docs/RULES.md equal to this output, so the document cannot drift from the code.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from fzulg_draft.rules.requirements import CONDITIONS, REQUIREMENTS_FILE, Requirement, load_requirements
from fzulg_draft.rules.rules_loader import DEFAULT_CONFIG_DIR

COST_FILE = "rules_2026.toml"
_GROUP = re.compile(r"^# --- (.+?) -+\s*$")
_STAGES = {"bsfz": "BSFZ certificate", "finanzamt": "Tax office claim, after the year ends"}


def groups(config_dir: Path = DEFAULT_CONFIG_DIR) -> dict[str, str]:
    """Requirement id -> the heading of its part of the rule file (the '# --- ... ---' comment above it)."""
    out: dict[str, str] = {}
    group = ""
    for line in (config_dir / REQUIREMENTS_FILE).read_text(encoding="utf-8").splitlines():
        if match := _GROUP.match(line):
            group = match.group(1)
        elif match := re.match(r'^id = "(.+)"', line):
            out[match.group(1)] = group
    return out


def render(config_dir: Path = DEFAULT_CONFIG_DIR) -> str:
    requirements = load_requirements(config_dir)
    part_of = groups(config_dir)
    lines = [
        "# The rules fzulg-draft applies, and their sources",
        "",
        "Written by `python -m fzulg_draft.rules.rules_doc` from `config/requirements_fzulg.toml` and "
        f"`config/{COST_FILE}`. Do not edit by hand: change the rule files and run it again (a test checks).",
        "",
        "Primary sources (checked 8 Dec 2026):",
        "",
        "- **BSFZ form**: BSFZ, *Kurzübersicht zum Antragsformular* (13 pages, PDF of 5 Aug 2025). "
        "Pages are its *Seite n von 13*.",
        "- **BSFZ guide**: BSFZ, *Leitfaden zur Antragstellung*, as of 10 Feb 2026.",
        "- **FZulG**: Forschungszulagengesetz, gesetze-im-internet.de, as last amended 22 Dec 2025.",
        "- **Ignite pages**: ignite-group.com/de-en/grants/forschungszulage/ and .../bsfz/ "
        "(principles only).",
        "",
        f"## Part 1. What the application needs ({len(requirements)} requirements)",
        "",
        "Checked against every intake record by fixed rules (`requirements.py`), with no AI. Each one is "
        "saved in the record's `application` list with its status: fails, missing, confirm, covered, "
        "at_filing or not_applicable. Client rules are answered by record fields (read by Claude from the "
        "enquiry or typed by the analyst); filing rules are Ignite's own tasks when filing.",
        "",
    ]
    current = None
    for number, r in enumerate(requirements, 1):
        if part_of.get(r.id) != current:
            current = part_of.get(r.id)
            heading = (current or "").replace(" (bsfz)", "")
            lines += [f"### {heading[:1].upper() + heading[1:]}", ""]
        lines += _requirement(number, r)
    lines += _cost_rules(config_dir)
    return "\n".join(lines).rstrip() + "\n"


def _requirement(number: int, r: Requirement) -> list[str]:
    answered = ", ".join(f"`{f}`" for f in r.fields) if r.fields else "nothing to collect"
    rows = [
        f"**{number}. {r.label}** (`{r.id}`)",
        "",
        f"- Needed: {r.how[:1].upper() + r.how[1:]}.",
        f"- Source: {r.source_text}",
        f"- Who: {'the client' if r.kind == 'client' else 'Ignite, when filing'}. In the record: {answered}",
        f"- Applies: {CONDITIONS[r.when]}. Stage: {_STAGES[r.stage]}.",
    ]
    if r.fails_field:
        test = f"is {' or '.join(r.fails_in)}" if r.fails_in else f"earlier than {r.fails_before}"
        rows.append(f"- Hard rule: fails when `{r.fails_field}` {test}.")
    return [*rows, ""]


def _cost_rules(config_dir: Path) -> list[str]:
    raw = tomllib.loads((config_dir / COST_FILE).read_text(encoding="utf-8"))

    def pct(key: str) -> str:
        return f"{float(raw[key]) * 100:g}%"

    def eur(key: str) -> str:
        return f"EUR {int(raw[key]):,}"

    lines = [
        "## Part 2. The cost estimate",
        "",
        f'Source: {raw["sources"]["brief"]} ("Rules for the cost estimate"), used for every claim year '
        "as the brief asks. Differences from the law are not calculated; they appear as notes (below).",
        "",
        "| Rule | Value |",
        "|---|---|",
        f"| Contract research counts at | {pct('contractor_share')} of the fees |",
        f"| Eligible costs capped at | {eur('eligible_cap_eur')} per year |",
        f"| Rate | {pct('rate_standard')}; SME {pct('rate_sme')} |",
        f"| SME test | fewer than {raw['sme_employee_limit']} employees and revenue up to "
        f"{eur('sme_revenue_limit_eur')} |",
        f"| Personnel cost per FTE, plausible range | {eur('per_fte_low_eur')} to {eur('per_fte_high_eur')} "
        "(a judgement call, not law) |",
        "",
        "### Notes the consultant gets when they apply",
        "",
        "The code decides when each note applies (`checklist.py`); the legal references are in the text.",
        "",
    ]
    lines += [f"- **{key}**: {text}" for key, text in raw["notes"].items()]
    return [*lines, ""]


if __name__ == "__main__":
    print(render(), end="")
