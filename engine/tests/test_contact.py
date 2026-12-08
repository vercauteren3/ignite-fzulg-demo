"""Client contact details: from Ignite's website contact form, the email signature, or typed by the analyst.

All names and numbers here are fictional (example.com, +49 821 000000).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from fzulg_draft.ai.extraction import ExtractedEnquiry
from fzulg_draft.records.extraction_check import Status, check_extraction
from fzulg_draft.records.extraction_result import ReviewStatus
from fzulg_draft.records.intake import IntakeError, IntakeForm, extract_sample, intake_fields, record_from_form
from fzulg_draft.samples import load_sample_text

WHEN = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
TEXT = load_sample_text("musterfeld")
FIXTURE = Path(__file__).parent / "fixtures" / "musterfeld_extracted.json"
CONTACT_FORM = {
    "contact.first_name": "Erika",
    "contact.last_name": "Musterfrau",
    "company.company_name": "Musterfeld Sensorik GmbH",
    "contact.email": "e.musterfrau@example.com",
    "contact.phone": "+49 821 000000",
}


def test_contact_fields_are_on_the_form() -> None:
    fields = {f["field"]: f for f in intake_fields()}
    for name in ("contact.first_name", "contact.last_name", "contact.email", "contact.phone"):
        assert fields[name]["group"] == "main"
    for name in ("contact.role", "contact.address"):
        assert fields[name]["group"] == "more"


def test_the_contact_form_comes_in_as_given_facts() -> None:
    record = record_from_form(
        IntakeForm(
            country="Germany",
            scheme="FZulG",
            values={},
            website_form=CONTACT_FORM,
            received_via="website_contact_form",
            consents={"privacy_policy": True, "marketing": False},
        ),
        created_at=WHEN,
    )
    email = record.field("contact.email")
    assert (email.value, email.basis, email.status) == (
        "e.musterfrau@example.com",
        "website_form",
        ReviewStatus.OK,
    )
    assert record.field("company.company_name").basis == "website_form"
    assert record.received_via == "website_contact_form"
    assert record.consents is not None
    assert (record.consents.privacy_policy, record.consents.marketing) == (True, False)


def test_the_old_website_scan_key_still_works() -> None:
    form = IntakeForm.model_validate(
        {
            "country": "Germany",
            "scheme": "FZulG",
            "values": {},
            "website_scan": {"funding_scan.project_stage": "ongoing"},
        }
    )
    assert form.website_form == {"funding_scan.project_stage": "ongoing"}


def test_a_typed_email_must_look_like_an_email() -> None:
    with pytest.raises(IntakeError) as error:
        record_from_form(
            IntakeForm(country="Germany", scheme="FZulG", values={"contact.email": "erika at example"}),
            created_at=WHEN,
        )
    assert "contact.email" in error.value.errors


def test_website_form_accepts_only_its_own_fields() -> None:
    with pytest.raises(IntakeError) as error:
        record_from_form(
            IntakeForm(
                country="Germany", scheme="FZulG", values={}, website_form={"costs.personnel_costs_eur": "1"}
            ),
            created_at=WHEN,
        )
    assert "costs.personnel_costs_eur" in error.value.errors


def test_an_email_claude_read_wrongly_is_flagged() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["contact"]["email"] = {
        "value": "Musterfeld Sensorik GmbH",
        "quote": "Musterfeld Sensorik GmbH",
        "basis": "stated",
    }
    report = check_extraction(ExtractedEnquiry.model_validate(data), TEXT)
    check = next(c for c in report.fields if c.field == "contact.email")
    assert check.status is Status.CHECK


def test_the_sample_has_no_contact_details_so_they_are_questions() -> None:
    record = extract_sample(TEXT, created_at=WHEN)
    assert record.field("contact.email").status is ReviewStatus.MISSING
    assert "Email" in record.questions_for_client


def test_changing_a_conflicting_website_answer_to_claudes_keeps_the_clients_choice() -> None:
    """Codex QUESTION 8 Dec 14:47: the client's website answer stays when the analyst overrides it."""
    claude = extract_sample(TEXT, created_at=WHEN)  # Claude reads project_stage "ongoing"
    record = record_from_form(
        IntakeForm(
            country="Germany",
            scheme="FZulG",
            values={"funding_scan.project_stage": "ongoing"},
            website_form={"funding_scan.project_stage": "completed"},
        ),
        previous=claude,
        created_at=WHEN,
    )
    stage = record.field("funding_scan.project_stage")
    assert (stage.value, stage.status, stage.website_value) == ("ongoing", ReviewStatus.EDITED, "completed")


def test_contact_details_must_be_copied_not_inferred() -> None:
    data = json.loads(FIXTURE.read_text(encoding="utf-8"))
    data["contact"]["email"] = {
        "value": "info@musterfeld.example",
        "quote": "Musterfeld Sensorik GmbH",
        "basis": "inferred",
    }
    report = check_extraction(ExtractedEnquiry.model_validate(data), TEXT)
    check = next(c for c in report.fields if c.field == "contact.email")
    assert check.status is Status.CHECK
    assert "copied" in check.message
