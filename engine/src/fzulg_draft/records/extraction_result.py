"""The final record of one enquiry: every fact the report is built from, and where each one came from.

It is made in one of two ways, and has the same shape either way:
- Claude extracts the enquiry (step 2), code checks every value (step 3), the analyst reviews it (step 4);
- or the analyst types the facts by hand (intake.py).
One entry per field holds everything about it: label, meaning, value, quote and basis, the status, and
the analyst's part (confirmed, or Claude's original value if they changed it). The report reads only this.
For a Claude record, `to_extracted()` rebuilds Claude's answer exactly: nothing is lost (tested).

Every record can be traced back (`provenance`): its own id and the id of the record it was made from,
the record format version, when it was made, and which code (version, git commit, schema fingerprint).
`run` says how the values were read: by Claude (model, prompt and schema fingerprints, when) or by hand.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import uuid
from datetime import datetime
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fzulg_draft import __version__
from fzulg_draft.ai.extraction import (
    MODEL,
    SECTIONS,
    Basis,
    Confidence,
    ExtractedEnquiry,
    Understanding,
    load_prompt,
)
from fzulg_draft.records.extraction_check import ExtractionReport
from fzulg_draft.records.field_guide import WHOLE_NUMBERS, label

_SECTION_META = ("confidence", "confidence_reason")

# Raise this whenever the record's shape changes, so every saved record says which format it has.
# 1: checks beside Claude's answer · 2: one entry per field · 3: funding scan
# 4: provenance, contact details, consents · 5: 'Other' answers typed by the analyst (choice_other)
# 6: the analyst who made the record; previous_record_id is the version it replaces
# 7: the BSFZ application: every requirement with its status (application)
# 8: a record field for every client fact the rules need; filing tasks are a checklist (no typed answers)
FORMAT_VERSION = "intake-record/8"

ReceivedVia = Literal["website_contact_form", "website_funding_scan", "email", "phone", "other"]

Value = str | int | float | list[int] | None


class ReviewStatus(StrEnum):
    OK = "ok"  # from the enquiry; the quote is there and the number re-read from it
    INFERRED = "inferred"  # Claude's conclusion from a quoted fact: the analyst confirms it
    CHECK = "check"  # does not match the enquiry: the analyst must look
    MISSING = "missing"  # not known yet: a question for the client
    ENTERED = "entered"  # typed by the analyst
    EDITED = "edited"  # the analyst changed Claude's value

    @property
    def needs_confirmation(self) -> bool:
        return self in (ReviewStatus.INFERRED, ReviewStatus.CHECK)


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunInfo(_Record):
    """How the values were read: by Claude, or typed by the analyst."""

    source: str = Field(
        description="Where the values came from: Claude (model), a saved Claude answer, or the analyst."
    )
    model: str | None = Field(description="The Claude model, or null when the analyst typed everything.")
    prompt_sha256: str | None = Field(
        description="Fingerprint of the extraction prompt Claude was given; null without Claude."
    )
    schema_sha256: str | None = Field(
        description="Fingerprint of the schema Claude was given; null without Claude."
    )
    extracted_at: datetime | None = Field(description="When Claude read the enquiry; null without Claude.")


class Provenance(_Record):
    """Where this record comes from, so it can always be traced back."""

    record_id: str = Field(description="This record's unique id (UUID). A new id for every record made.")
    previous_record_id: str | None = Field(
        description="The version this one replaces: Claude's record for the analyst's first review, the "
        "analyst's last version after that; null for the first record of an enquiry."
    )
    analyst: str | None = Field(
        default=None, description="Who made this version (name or initials); null for Claude's record."
    )
    format_version: str = Field(description="The record format, e.g. intake-record/6.")
    created_at: datetime = Field(description="When this record was made.")
    engine_version: str = Field(description="Version of the fzulg-draft code that made it.")
    engine_commit: str | None = Field(
        description="Git commit of that code ('-dirty' if it had uncommitted changes); null if unknown."
    )
    schema_sha256: str = Field(description="Fingerprint of the field schema in that code.")


class Consents(_Record):
    """What the client agreed to on Ignite's website contact form."""

    privacy_policy: bool = Field(description="Agreed that Ignite stores and processes their data.")
    marketing: bool = Field(description="Agreed to receive other communications from Ignite.")


class ReviewSection(_Record):
    section: str = Field(description="company, project, team, costs or claim.")
    confidence_claude: Confidence = Field(description="Claude's own rating of the section.")
    confidence_final: Confidence = Field(
        description="The rating after the code checks: never higher than Claude's, low if a check failed."
    )
    reason_claude: str = Field(description="Claude's reason for its rating, unchanged.")
    lowered_because: str | None = Field(
        description="Why the code lowered Claude's rating; null when it kept it."
    )


class ReviewField(_Record):
    field: str = Field(description="Section and field name, e.g. company.employees.")
    section: str = Field(description="The section the field belongs to.")
    label: str = Field(description="The field's name on the form, e.g. Employees.")
    description: str = Field(description="What belongs in the field: the same text Claude is given.")
    value: Value = Field(description="The value the report uses; null if not known.")
    quote: str | None = Field(description="The exact words from the enquiry the value comes from.")
    basis: Basis | Literal["entered", "website_form"] = Field(
        description="stated, inferred or not_given as Claude marked it; entered when the analyst typed it; "
        "website_form when the client gave it on Ignite's website (contact form or funding scan)."
    )
    status: ReviewStatus = Field(
        description="ok: from the enquiry, checked by code, or the client's own website-scan choice. "
        "inferred: "
        "Claude's conclusion, to confirm. check: does not match the enquiry, or the client's scan choice "
        "differs from Claude's reading, to look at. missing: ask the client. entered: typed by the analyst. "
        "edited: the analyst changed Claude's value."
    )
    message: str = Field(description="The status in one sentence, for the analyst.")
    confirmed: bool = Field(
        default=False, description="The analyst checked an inferred or check value and kept it."
    )
    choice_other: bool = Field(
        default=False,
        description="True when the analyst typed this answer under 'Other' because none of the listed "
        "options fit. The report uses it as written; rules that need a listed option treat it as unknown.",
    )
    website_value: Value = Field(
        default=None, description="The client's own choice in the website funding scan; null without a scan."
    )
    claude_quote: str | None = Field(
        default=None,
        description="Claude's quote for its own reading when it differs from the client's scan choice.",
    )
    claude_value: Value = Field(
        default=None,
        description="Claude's original value when the analyst changed it, or when it differs from the "
        "client's "
        "website-scan choice; else null.",
    )


ApplicationStatus = Literal["fails", "missing", "confirm", "covered", "at_filing", "not_applicable"]


class ApplicationItem(_Record):
    """One thing the BSFZ application (or the later claim at the tax office) needs, and where it stands.

    Worked out from the record's fields by fixed rules (requirements.py, with
    config/requirements_fzulg.toml). Saved with the record, so the JSON alone shows what is in and what not.
    """

    requirement: str = Field(description="The requirement's id in config/requirements_fzulg.toml.")
    label: str = Field(description="What is needed, e.g. Project period.")
    group: str = Field(description="The part of the application: Eligibility, Company, Project, ...")
    stage: Literal["bsfz", "finanzamt"] = Field(
        description="bsfz: the certificate application. finanzamt: the claim at the tax office, later."
    )
    applies: bool = Field(description="False when its condition does not hold for this enquiry.")
    condition: str = Field(description="When it applies, e.g. 'always' or 'contractor costs are claimed'.")
    status: ApplicationStatus = Field(
        description="fails: a value breaks the rule. missing: a record field is empty, ask the client. "
        "confirm: read from the enquiry, the analyst confirms. covered: answered. at_filing: Ignite's own "
        "task when filing, nothing to collect. not_applicable: the condition does not hold."
    )
    kind: Literal["client", "filing"] = Field(
        description="client: a fact from the client, held in record fields. filing: Ignite's own task."
    )
    fields: list[str] = Field(description="The record fields that answer it; none for a filing task.")
    values: dict[str, Value] = Field(description="Those fields' values in this record.")
    open_fields: list[str] = Field(description="The fields still missing, to confirm, or breaking the rule.")
    how: str = Field(description="What exactly is needed and in which form (limits, what is not accepted).")
    source: str = Field(description="Where the rule comes from: BSFZ form or guide page, FZulG paragraph.")
    message: str = Field(description="Where it stands, in one sentence, for the analyst.")


class ExtractionResult(_Record):
    """Everything the report is built from, for one enquiry, and where each value came from."""

    provenance: Provenance = Field(description="This record's id, its origin, when and by which code.")
    run: RunInfo = Field(description="How the values were read: by Claude or by hand.")
    received_via: ReceivedVia | None = Field(
        default=None, description="How the enquiry reached Ignite; null if not known."
    )
    consents: Consents | None = Field(
        default=None, description="What the client agreed to on the website contact form; null otherwise."
    )
    country: str = Field(default="Germany", description="Country of the claim: Germany or Netherlands.")
    scheme: str = Field(default="FZulG", description="Funding scheme: FZulG (Germany) or WBSO (Netherlands).")
    enquiry_text: str | None = Field(
        description="The enquiry as received, unchanged, so every quote can be traced; null if none."
    )
    understanding: Understanding | None = Field(
        description="Claude's reading of the whole message, unchanged; null when the analyst typed it all."
    )
    sections: list[ReviewSection] = Field(
        description="Confidence per section from Claude; empty without Claude."
    )
    fields: list[ReviewField] = Field(
        description="Every field, in schema order, with value, source and status."
    )
    warnings: list[str] = Field(
        description="What is unclear in the enquiry, and cross-field rules that failed."
    )
    unused_numbers: list[str] = Field(description="Numbers in the enquiry that no field used.")
    summary: dict[str, int] = Field(description="How many fields have each status.")
    questions_for_client: list[str] = Field(description="The labels of the fields still missing.")
    other_choices: list[str] = Field(
        default_factory=list,
        description="Choice fields whose answer the analyst typed under 'Other' (see choice_other).",
    )
    ready_for_report: bool = Field(
        description="True when every inferred or check value is confirmed or changed by the analyst. "
        "Missing values do not block: they become questions for the client."
    )
    application: list[ApplicationItem] = Field(
        default_factory=list,
        description="Every requirement of the BSFZ application and the later tax-office claim, in the "
        "order of the BSFZ form, with its answer and status. Empty only in records older than format 7.",
    )
    application_open: list[str] = Field(
        default_factory=list,
        description="Ids of the BSFZ requirements that apply and still need something from the client: "
        "fails, missing or confirm.",
    )
    application_complete: bool = Field(
        default=False,
        description="True when every BSFZ requirement that applies is covered (application_open is empty).",
    )

    @model_validator(mode="before")
    @classmethod
    def _drop_old_application(cls, data: Any) -> Any:
        """Records older than format 8 kept typed answers and an older application list: drop both, so the
        application is worked out again from the fields (_fill_application)."""
        if not isinstance(data, dict):
            return data
        provenance = data.get("provenance")
        version = (
            provenance.format_version
            if isinstance(provenance, Provenance)
            else (provenance or {}).get("format_version", FORMAT_VERSION)
        )
        if version == FORMAT_VERSION:
            return data
        old = ("application_answers", "application", "application_open", "application_complete")
        return {k: v for k, v in data.items() if k not in old}

    @model_validator(mode="after")
    def _fill_application(self) -> ExtractionResult:
        if self.application or not self.fields:
            return self
        application = application_items(list(self.fields))
        open_ids = [i.requirement for i in application if i.stage == "bsfz" and i.applies and _is_open(i)]
        for key, value in (
            ("application", application),
            ("application_open", open_ids),
            ("application_complete", not open_ids),
        ):
            object.__setattr__(self, key, value)  # frozen model: set once, while it is being built
        return self

    def field_or_missing(self, name: str) -> ReviewField:
        """The field, or a missing one if this record was made before the field existed."""
        return next((f for f in self.fields if f.field == name), None) or missing_field(name)

    def field(self, name: str) -> ReviewField:
        """One field by name, e.g. 'company.employees'. Raises KeyError if there is none."""
        for item in self.fields:
            if item.field == name:
                return item
        raise KeyError(name)


def missing_field(name: str) -> ReviewField:
    """A field an older record does not have: it counts as missing, so it becomes a question."""
    return ReviewField(
        field=name,
        section=name.split(".", 1)[0],
        label=label(name),
        description="",
        value=None,
        quote=None,
        basis="not_given",
        status=ReviewStatus.MISSING,
        message="Not in this record: it was made before the field existed.",
    )


def tidy_number(field: str, value: Any) -> Any:
    """Counts as whole numbers (85, not 85.0); other whole amounts too, for readability."""
    if isinstance(value, float) and value.is_integer() and (field in WHOLE_NUMBERS or value >= 1):
        return int(value)
    return value


def prompt_fingerprint(prompt: str) -> str:
    return hashlib.sha256(prompt.encode("utf-8")).hexdigest()


@cache
def schema_fingerprint() -> str:
    """The schema Claude fills, as a fingerprint: it changes whenever a field or description changes."""
    canonical = json.dumps(ExtractedEnquiry.model_json_schema(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@cache
def engine_commit() -> str | None:
    """The git commit of this code, '-dirty' when it has uncommitted changes; None outside git."""
    try:
        result = subprocess.run(
            ["git", "describe", "--always", "--dirty"],
            cwd=Path(__file__).parent,
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def new_provenance(
    created_at: datetime, previous_record_id: str | None = None, analyst: str | None = None
) -> Provenance:
    return Provenance(
        record_id=str(uuid.uuid4()),
        previous_record_id=previous_record_id,
        analyst=analyst,
        format_version=FORMAT_VERSION,
        created_at=created_at,
        engine_version=__version__,
        engine_commit=engine_commit(),
        schema_sha256=schema_fingerprint(),
    )


def finish(
    *,
    provenance: Provenance,
    run: RunInfo,
    fields: list[ReviewField],
    warnings: list[str],
    country: str = "Germany",
    scheme: str = "FZulG",
    enquiry_text: str | None = None,
    understanding: Understanding | None = None,
    sections: list[ReviewSection] | None = None,
    unused_numbers: list[str] | None = None,
    received_via: ReceivedVia | None = None,
    consents: Consents | None = None,
) -> ExtractionResult:
    """The record, with the summary, client questions, readiness and application status worked out."""
    application = application_items(fields)
    open_ids = [i.requirement for i in application if i.stage == "bsfz" and i.applies and _is_open(i)]
    return ExtractionResult(
        provenance=provenance,
        run=run,
        received_via=received_via,
        consents=consents,
        country=country,
        scheme=scheme,
        enquiry_text=enquiry_text,
        understanding=understanding,
        sections=sections or [],
        fields=fields,
        warnings=warnings,
        unused_numbers=unused_numbers or [],
        summary={status.value: sum(f.status is status for f in fields) for status in ReviewStatus},
        questions_for_client=[f.label for f in fields if f.status is ReviewStatus.MISSING],
        other_choices=[f.field for f in fields if f.choice_other],
        ready_for_report=not any(f.status.needs_confirmation and not f.confirmed for f in fields),
        application=application,
        application_open=open_ids,
        application_complete=not open_ids,
    )


def application_items(fields: list[ReviewField]) -> list[ApplicationItem]:
    """Every requirement in config/requirements_fzulg.toml with its status in this record."""
    from fzulg_draft.rules.requirements import CONDITIONS, assess  # noqa: PLC0415 - requirements imports this module

    by_name = {f.field: f for f in fields}
    items = []
    for result in assess(by_name):
        r = result.requirement
        items.append(
            ApplicationItem.model_validate(  # validated: stage and status must be the allowed values
                {
                    "requirement": r.id,
                    "label": r.label,
                    "group": r.group,
                    "stage": r.stage,
                    "applies": result.status.value != "not_applicable",
                    "condition": CONDITIONS[r.when],
                    "status": result.status.value,
                    "kind": r.kind,
                    "fields": list(r.fields),
                    "values": {name: by_name[name].value for name in r.fields if name in by_name},
                    "open_fields": [f.field for f in result.open_fields],
                    "how": r.how,
                    "source": r.source_text,
                    "message": _application_message(
                        result.status.value, [f.label for f in result.open_fields], CONDITIONS[r.when]
                    ),
                }
            )
        )
    return items


def _application_message(status: str, open_labels: list[str], condition: str) -> str:
    named = ", ".join(open_labels)
    return {
        "fails": f"Does not meet the rule: {named}.",
        "missing": f"Missing, ask the client: {named}.",
        "confirm": f"Read from the enquiry, not stated: confirm {named}.",
        "at_filing": "Ignite's own task when filing: nothing to collect from the client.",
        "covered": "Covered.",
        "not_applicable": f"Does not apply: only when {condition}.",
    }[status]


def _is_open(item: ApplicationItem) -> bool:
    return item.status in ("fails", "missing", "confirm")


def build_result(
    extracted: ExtractedEnquiry,
    report: ExtractionReport,
    enquiry_text: str,
    *,
    source: str,
    created_at: datetime,
    prompt: str | None = None,
    run: RunInfo | None = None,
) -> ExtractionResult:
    """Join Claude's answer and the code checks into one record.

    `run` says how Claude's answer was made; by default a live call now, with the current prompt and schema.
    """
    checks = {check.field: check for check in report.fields}
    fields = []
    for section_name in SECTIONS:
        section = getattr(extracted, section_name)
        for key, info in type(section).model_fields.items():
            if key in _SECTION_META:
                continue
            answer, name = getattr(section, key), f"{section_name}.{key}"
            fields.append(
                ReviewField(
                    field=name,
                    section=section_name,
                    label=label(name),
                    description=info.description or "",
                    value=tidy_number(name, answer.value),
                    quote=answer.quote,
                    basis=answer.basis,
                    status=ReviewStatus(checks[name].status.value),
                    message=checks[name].message,
                )
            )
    return finish(
        provenance=new_provenance(created_at),
        run=run
        or RunInfo(
            source=source,
            model=MODEL,
            prompt_sha256=prompt_fingerprint(prompt or load_prompt()),
            schema_sha256=schema_fingerprint(),
            extracted_at=created_at,
        ),
        enquiry_text=enquiry_text,
        understanding=extracted.understanding,
        sections=[
            ReviewSection(
                section=s.section,
                confidence_claude=s.claude,
                confidence_final=s.final,
                reason_claude=s.claude_reason,
                lowered_because=s.lowered_because,
            )
            for s in report.sections
        ],
        fields=fields,
        warnings=list(report.warnings),
        unused_numbers=list(report.unused_numbers),
    )


def to_extracted(result: ExtractionResult) -> ExtractedEnquiry:
    """Claude's answer rebuilt from a record Claude made: proof that the record holds all of it."""
    data: dict[str, Any] = {
        "understanding": result.understanding.model_dump() if result.understanding else None
    }
    for s in result.sections:
        data[s.section] = {"confidence": s.confidence_claude, "confidence_reason": s.reason_claude}
    for item in result.fields:
        key = item.field.split(".", 1)[1]
        data[item.section][key] = {"value": item.value, "quote": item.quote, "basis": item.basis}
    return ExtractedEnquiry.model_validate(data)
