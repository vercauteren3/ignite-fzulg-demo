"""The browser version's entry points: the same checks, rules and draft as the web app, as JSON in and out.

`artifact/index.html` runs this package in the browser with Pyodide (Python compiled for the browser) and
calls these four functions. They only translate: every decision is made by the same code the local web app
uses (`web/form_input.parse_form`, `application_draft.build_draft`, `web/page_data`). Dates arrive as
ISO text from the page, so nothing here reads the clock.
"""

from __future__ import annotations

import base64
import json
from dataclasses import asdict
from datetime import UTC, date, datetime, time
from functools import cache
from typing import Any

from fzulg_draft.records.enquiry import MAX_YEARS_BACK
from fzulg_draft.records.result_types import STATUS_LABELS, VERDICT_LABELS, Draft
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.export import to_docx, to_markdown
from fzulg_draft.rules.rules_loader import Settings, load_settings
from fzulg_draft.web.form_input import parse_form
from fzulg_draft.web.page_data import (
    SAMPLE_NOTES,
    STATUS_TONES,
    VERDICT_TONES,
    company_slug,
    form_groups,
    review_data,
    sample_form_values,
)


@cache
def _settings() -> Settings:
    return load_settings()


def form_spec(today: str) -> str:
    """The form's questions, the claimable years and the samples, for the page to draw the form."""
    day = date.fromisoformat(today)
    groups = form_groups(_settings().rules)
    labels = {field.name: field.label for group in groups for field in group.fields}
    return json.dumps(
        {
            "groups": [asdict(group) for group in groups],
            "labels": {**labels, "claim_years": "Claim years"},
            "claim_years": list(range(day.year - MAX_YEARS_BACK, day.year + 1)),
            "max_years_back": MAX_YEARS_BACK,
            "samples": SAMPLE_NOTES,
            "rules_label": _settings().rules.label,
        }
    )


def sample_values(name: str, today: str) -> str:
    """Form values for a sample enquiry; an unknown name gives an empty form."""
    if name not in SAMPLE_NOTES:
        return "{}"
    return json.dumps(sample_form_values(name, date.fromisoformat(today)))


def draft(values: str, today: str, *, override: bool) -> str:
    """Check the form values; return the field errors, or the draft as page data plus its Markdown."""
    result = _build(values, today, override)
    if isinstance(result, dict):
        return json.dumps({"ok": False, "errors": result})
    return json.dumps(
        {
            "ok": True,
            "view": _view(result, date.fromisoformat(today)),
            "markdown": to_markdown(result),
            "filename": f"{company_slug(result.enquiry.company_name)}-bsfz-draft",
        }
    )


def word(values: str, today: str, *, override: bool) -> str:
    """The draft as a Word file, base64-encoded for the page; empty if the values have errors."""
    result = _build(values, today, override)
    if isinstance(result, dict):
        return ""
    return base64.b64encode(to_docx(result)).decode("ascii")


def _build(values: str, today: str, override: bool) -> Draft | dict[str, str]:
    day = date.fromisoformat(today)
    enquiry, errors = parse_form(json.loads(values), today=day)
    if enquiry is None:
        return errors
    return build_draft(enquiry, _settings(), today=day, override_hold=override)


def _view(result: Draft, day: date) -> dict[str, Any]:
    """The review page's content as plain JSON: the same banner, figures and sections as the web app."""
    data = review_data(result, datetime.combine(day, time(), UTC))
    verdict = result.screen.verdict
    return {
        "title": result.title,
        "title_generated": result.title_generated,
        "company": result.enquiry.company_name,
        "years": data["years"],
        "verdict": VERDICT_LABELS[verdict],
        "verdict_tone": VERDICT_TONES[verdict],
        "banner": data["banner"],
        "reasons": list(result.screen.reasons),
        "held": result.held,
        "overridden": result.overridden,
        "credit": "" if result.held else data["credit"],
        "credit_total": data["credit_total"],
        "rules_label": result.rules_label,
        "sections": [
            {
                "key": view.section.key,
                "title": view.section.title,
                "rating": STATUS_LABELS[view.section.confidence],
                "tone": STATUS_TONES[view.section.confidence],
                "rating_reason": view.section.confidence_reason,
                "paragraphs": list(view.section.paragraphs),
                "activities": list(view.activities),
                "table": None if view.table is None else asdict(view.table),
                "gaps": list(view.section.gaps),
                "quotes": [{"sentence": q.sentence, "label": q.label} for q in view.quotes],
                "empty_note": view.empty_note,
            }
            for view in data["sections"]
        ],
        "questions": list(result.questions),
        "checklist": [{"text": item.text, "source": item.source} for item in result.checklist],
    }
