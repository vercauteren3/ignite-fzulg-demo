"""Intake: everything the report needs goes in here, and one final record comes out.

Two ways in, one result (an ExtractionResult, see extraction_result.py):
- the analyst types the facts by hand: each value is `entered`, each empty field `missing`;
- or Claude extracts them from the enquiry and code checks them; the analyst then reviews the same form.
  Unchanged values keep Claude's quote and check; changed ones are `edited` and keep Claude's original;
  values Claude inferred or that failed a check must be confirmed before the report can be made.
Either way, what the client gave on Ignite's website (contact form and funding scan) can come in too
(website_form): given facts, unless they disagree with Claude's reading of the text; then the analyst
decides, and the client's own answer is kept in the record.
Every record gets a new id and points back to the record it was made from (provenance).
The page only sends what is on the form; every rule lives here.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from typing import Any

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from fzulg_draft.ai.extraction import ExtractedEnquiry, ExtractionError
from fzulg_draft.records.extraction_check import (
    CONTACT_FORMATS,
    check_extraction,
    sanity_warnings,
    understanding_warnings,
)
from fzulg_draft.records.extraction_result import (
    Consents,
    ExtractionResult,
    ReceivedVia,
    ReviewField,
    ReviewStatus,
    RunInfo,
    Value,
    build_result,
    finish,
    new_provenance,
    tidy_number,
    to_extracted,
)
from fzulg_draft.records.field_guide import FIELD_GUIDE, OPTION_LABELS, WHOLE_NUMBERS, label
from fzulg_draft.samples import load_claude_answer, load_claude_answer_meta, load_sample_text

SCHEMES = {"Germany": "FZulG", "Netherlands": "WBSO"}
OTHER = "other"  # a choice field's value when the analyst types the answer under 'Other'
MAX_OTHER = 300  # characters in an 'Other' answer

# What the client can give on Ignite's website: the contact form (https://ignite-group.com/contact/) and
# the funding scan (https://ignite-group.com/contact/funding-scan/). The form's message is the enquiry text.
CONTACT_FORM_FIELDS = (
    "contact.first_name",
    "contact.last_name",
    "company.company_name",
    "contact.email",
    "contact.phone",
)


def _choice_options() -> dict[str, list[str]]:
    """Allowed values per choice field, read from the schema's Literal types: one source of truth."""
    schema = ExtractedEnquiry.model_json_schema()
    options: dict[str, list[str]] = {}
    for name, (_, _, kind) in FIELD_GUIDE.items():
        if kind == "choice":
            section, key = name.split(".")
            ref = schema["$defs"][_model_name(section)]["properties"][key]["$ref"].split("/")[-1]
            value = schema["$defs"][ref]["properties"]["value"]
            options[name] = next(part["enum"] for part in value["anyOf"] if "enum" in part)
    return options


def _model_name(section: str) -> str:
    """funding_scan -> FundingScan: the schema's name for a section."""
    return "".join(part.capitalize() for part in section.split("_"))


class IntakeError(ValueError):
    """What the analyst needs to fix, per field ('section.field', or 'scheme' / 'enquiry')."""

    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {v}" for k, v in errors.items()))
        self.errors = errors


class IntakeForm(BaseModel):
    """What the page sends: the form as typed, and which of Claude's values the analyst confirmed."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    country: str = Field(description="Germany or Netherlands.")
    scheme: str = Field(description="FZulG or WBSO.")
    values: dict[str, str] = Field(description="The form as typed, keyed 'section.field'.")
    website_form: dict[str, str] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("website_form", "website_scan"),
        description="What the client gave on Ignite's website (contact form and funding scan), keyed by "
        "field. Also accepted under its old name website_scan.",
    )
    received_via: ReceivedVia | None = Field(default=None, description="How the enquiry reached Ignite.")
    consents: Consents | None = Field(
        default=None, description="What the client agreed to on the contact form."
    )
    confirmed: list[str] = Field(
        default=[], description="Fields whose inferred or check value was confirmed."
    )
    analyst: str | None = Field(
        default=None, max_length=100, description="Who is reviewing: name or initials, kept in the record."
    )
    other: dict[str, str] = Field(
        default_factory=dict,
        description="Answers the analyst typed under 'Other' because no listed option fits, keyed by choice "
        f"field. That field's value is then empty or '{OTHER}'.",
    )


def intake_fields() -> list[dict[str, Any]]:
    """The form's fields in schema order: name, label, main or more, input kind, options, description."""
    descriptions = _descriptions()
    return [
        {
            "field": name,
            "section": name.split(".")[0],
            "label": lab,
            "group": group,
            "kind": kind,
            "options": _OPTIONS.get(name, []),
            "option_labels": {option: OPTION_LABELS[option] for option in _OPTIONS.get(name, [])},
            "other_allowed": kind == "choice",
            "description": descriptions[name],
        }
        for name, (lab, group, kind) in FIELD_GUIDE.items()
    ]


def parse_value(kind: str, raw: str) -> Value:
    """The typed value; None if empty. ValueError with a plain message if unclear."""
    text = raw.strip()
    if not text:
        return None
    if kind == "number":
        if re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
            raise ValueError("Write the number without dots, e.g. 280000 (dots are read as decimals).")
        if "," in text and not re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", text):
            raise ValueError(
                "Use a dot for decimals, e.g. 1.5; a comma only between thousands, e.g. 280,000."
            )
        plain = text.replace(",", "").replace(" ", "").replace("_", "")
        if not re.fullmatch(r"\d+(\.\d+)?", plain):
            raise ValueError("Enter a number of 0 or more, digits only, e.g. 280000.")
        number = float(plain)
        return int(number) if number.is_integer() else number
    if kind == "years":
        years = [part.strip() for part in text.split(",")]
        if not all(re.fullmatch(r"(19|20)\d\d", y) for y in years):
            raise ValueError("Enter four-digit years separated by commas, e.g. 2025, 2026.")
        return sorted({int(y) for y in years})
    if kind == "month" and not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", text):
        raise ValueError("Enter a month as YYYY-MM, e.g. 2025-03.")
    return text


def extract_sample(enquiry_text: str, *, created_at: datetime) -> ExtractionResult:
    """Extraction for the sample enquiry, from Claude's recorded answer, checked by code as usual.

    Without an API key only the sample can be extracted. With a key this is where `extract_with_claude`
    is called instead (extraction.py); the checks and the record are the same.
    """
    sample = load_sample_text("musterfeld")
    if _normal(enquiry_text) != _normal(sample):
        raise IntakeError(
            {
                "enquiry": "This prototype extracts the sample enquiry only (no API key): "
                "load the sample enquiry."
            }
        )
    try:
        extracted = ExtractedEnquiry.model_validate(load_claude_answer("musterfeld"))
    except ValueError as exc:  # a recorded answer that no longer fits the schema
        raise ExtractionError(f"The saved answer does not fit the schema: {exc}") from exc
    meta = load_claude_answer_meta("musterfeld")
    source = f"saved Claude answer ({meta['model']}, {meta['created_at'][:10]})"
    report = check_extraction(extracted, sample)
    return build_result(
        extracted,
        report,
        sample,
        source=source,
        created_at=created_at,
        run=RunInfo(
            source=source,
            model=meta["model"],
            prompt_sha256=meta["prompt_sha256"],
            schema_sha256=meta["schema_sha256"],
            extracted_at=datetime.fromisoformat(meta["created_at"]),
        ),
    )


def record_from_form(
    form: IntakeForm,
    *,
    created_at: datetime,
    previous: ExtractionResult | None = None,
    replaces: str | None = None,
) -> ExtractionResult:
    """The final record from the analyst's form.

    `previous` is Claude's record when the form was prefilled: every value is compared with Claude's.
    `replaces` is the id of the version this one replaces (the analyst's last save); by default Claude's.
    """
    errors: dict[str, str] = {}
    if SCHEMES.get(form.country) != form.scheme:
        errors["scheme"] = "Choose Germany with FZulG, or the Netherlands with WBSO."
    if previous is not None and not _is_claudes_record(previous):
        errors["previous"] = (
            "Claude's record was changed after the checks, or made by older code: extract the enquiry again."
        )
    for name in form.values.keys() - FIELD_GUIDE.keys():
        errors[name] = "Not a field of the form."
    allowed = {name for name in FIELD_GUIDE if name.startswith("funding_scan.")} | set(CONTACT_FORM_FIELDS)
    website: dict[str, Value] = {}
    for name, raw in form.website_form.items():
        if name not in allowed:
            errors[name] = "Not a field of Ignite's website contact form or funding scan."
            continue
        try:
            website[name] = _check_range(name, parse_value(FIELD_GUIDE[name][2], raw))
        except ValueError as exc:
            errors[name] = str(exc)
    others = _other_answers(form, errors)
    values: dict[str, Value] = {}
    for name, (_, _, kind) in FIELD_GUIDE.items():
        if name in others:
            values[name] = others[name]
            continue
        typed = form.values.get(name, "").strip() or form.website_form.get(name, "")  # website fills blanks
        try:
            values[name] = _check_range(name, parse_value(kind, typed))
        except ValueError as exc:
            errors.setdefault(name, str(exc))
    if errors:
        raise IntakeError(errors)

    descriptions = _descriptions()
    fields = [
        _other_field(name, others[name], descriptions[name], previous, website.get(name))
        if name in others
        else _field(
            name, values[name], descriptions[name], previous, name in form.confirmed, website.get(name)
        )
        for name in FIELD_GUIDE
    ]
    warnings = (
        list(understanding_warnings(previous.understanding)) if previous and previous.understanding else []
    )
    warnings += sanity_warnings(values)
    manual = RunInfo(
        source="entered by analyst", model=None, prompt_sha256=None, schema_sha256=None, extracted_at=None
    )
    return finish(
        provenance=new_provenance(
            created_at,
            replaces or (previous.provenance.record_id if previous else None),
            (form.analyst or "").strip() or None,
        ),
        run=previous.run if previous else manual,
        received_via=form.received_via or (previous.received_via if previous else None),
        consents=form.consents or (previous.consents if previous else None),
        fields=fields,
        warnings=warnings,
        country=form.country,
        scheme=form.scheme,
        enquiry_text=previous.enquiry_text if previous else None,
        understanding=previous.understanding if previous else None,
        sections=previous.sections if previous else None,
        unused_numbers=previous.unused_numbers if previous else None,
    )


def _other_answers(form: IntakeForm, errors: dict[str, str]) -> dict[str, str]:
    """The answers typed under 'Other', trimmed; a problem with one goes into `errors` under its field."""
    answers = {}
    for name, raw in form.other.items():
        text = raw.strip()
        if name not in _OPTIONS:
            errors[name] = "Only a choice field has an 'Other' answer."
        elif not text:
            errors[name] = "Type the answer under 'Other', or choose one of the options."
        elif form.values.get(name, "").strip() not in ("", OTHER):
            errors[name] = "Choose one of the options or type an answer under 'Other', not both."
        elif len(text) > MAX_OTHER:
            errors[name] = f"Keep the 'Other' answer under {MAX_OTHER} characters."
        else:
            answers[name] = text
    return answers


def _other_field(
    name: str, text: str, description: str, previous: ExtractionResult | None, website_value: Value
) -> ReviewField:
    """An answer the analyst typed under 'Other': flagged, used as written, Claude's and the client's kept."""
    claude = next((f for f in previous.fields if f.field == name), None) if previous else None
    replaced = (claude is not None and claude.value is not None) or website_value is not None
    return ReviewField(
        field=name,
        section=name.split(".", 1)[0],
        label=label(name),
        description=description,
        value=text,
        quote=None,
        basis="entered",
        status=ReviewStatus.EDITED if replaced else ReviewStatus.ENTERED,
        message="Typed by the analyst under Other (none of the listed options fit): the report uses it "
        "as written.",
        choice_other=True,
        website_value=website_value,
        claude_value=claude.value if claude else None,
        claude_quote=claude.quote if claude else None,
    )


def _field(  # noqa: PLR0911, PLR0917 - one argument and one exit per source of a value
    name: str,
    value: Value,
    description: str,
    previous: ExtractionResult | None,
    confirmed: bool,
    website_value: Value = None,
) -> ReviewField:
    claude = next((f for f in previous.fields if f.field == name), None) if previous else None
    if website_value is not None and value == website_value:
        conflict = claude is not None and claude.value is not None and not _same(claude.value, website_value)
        return ReviewField(
            field=name,
            section=name.split(".", 1)[0],
            label=label(name),
            description=description,
            value=website_value,
            quote=None,
            basis="website_form",
            status=ReviewStatus.CHECK if conflict else ReviewStatus.OK,
            message=(
                f"The client gave {_show(website_value)} on the website, but Claude read "
                f"{_show(claude.value)} in the enquiry: “{_normal(claude.quote or '')}”."
                if conflict and claude
                else "Given by the client on Ignite's website."
            ),
            confirmed=confirmed if conflict else False,
            website_value=website_value,
            claude_value=claude.value if conflict and claude else None,
            claude_quote=claude.quote if conflict and claude else None,
        )
    if website_value is not None and value is not None:  # the analyst overrode the client's website answer
        return ReviewField(
            field=name,
            section=name.split(".", 1)[0],
            label=label(name),
            description=description,
            value=value,
            quote=None,
            basis="entered",
            status=ReviewStatus.EDITED,
            message=f"Changed by the analyst (the client gave {_show(website_value)} on the website).",
            website_value=website_value,
            claude_value=claude.value if claude else None,
            claude_quote=claude.quote if claude else None,
        )
    if claude is not None and _same(value, claude.value):
        if claude.status.needs_confirmation:
            return claude.model_copy(update={"confirmed": confirmed})
        return claude
    base = {
        "field": name,
        "section": name.split(".", maxsplit=1)[0],
        "label": label(name),
        "description": description,
        "website_value": website_value,
    }
    if value is None:
        message = "Removed by the analyst: ask the client." if claude else "Not filled in: ask the client."
        return ReviewField(
            **base,
            value=None,
            quote=None,
            basis="not_given",
            status=ReviewStatus.MISSING,
            message=message,
            claude_value=claude.value if claude else None,
        )
    if claude is not None and claude.value is not None:
        return ReviewField(
            **base,
            value=value,
            quote=None,
            basis="entered",
            status=ReviewStatus.EDITED,
            message=f"Changed by the analyst (Claude read {_show(claude.value)}).",
            claude_value=claude.value,
        )
    return ReviewField(
        **base,
        value=value,
        quote=None,
        basis="entered",
        status=ReviewStatus.ENTERED,
        message="Entered by the analyst.",
    )


def _is_claudes_record(record: ExtractionResult) -> bool:
    """True if the record is exactly what Claude's answer and the code checks give: the page sends it back,
    so its values and statuses are worked out again here instead of being trusted."""
    if record.understanding is None or record.enquiry_text is None or record.run.model is None:
        return False  # typed by hand: not Claude's
    try:
        extracted = to_extracted(record)
    except ValueError:  # fields missing or changed so far that it no longer fits the schema
        return False
    again = build_result(
        extracted,
        check_extraction(extracted, record.enquiry_text),
        record.enquiry_text,
        source=record.run.source,
        created_at=record.provenance.created_at,
        run=record.run,
    )
    keep = {"provenance", "received_via", "consents", "country", "scheme"}
    return again.model_dump(exclude=keep) == record.model_dump(exclude=keep)


def _same(a: Value, b: Value) -> bool:
    """Equal values; years in any order count as the same."""
    if isinstance(a, list) and isinstance(b, list):
        return sorted(set(a)) == sorted(set(b))
    return a == b


def _check_range(name: str, value: Value) -> Value:
    if value is None:
        return None
    if name == "team.time_share_pct" and isinstance(value, int | float) and not 0 < value <= 100:
        raise ValueError("Enter a share between 1 and 100.")
    if name in CONTACT_FORMATS and not CONTACT_FORMATS[name].fullmatch(str(value)):
        raise ValueError(f"This does not look like a valid {name.split('.')[1]}.")
    if name in WHOLE_NUMBERS and isinstance(value, float):
        raise ValueError("Enter a whole number.")
    if name in _OPTIONS and value not in _OPTIONS[name]:
        raise ValueError(f"Choose one of: {', '.join(_OPTIONS[name])}.")
    tidy: Value = tidy_number(name, value)
    return tidy


def _descriptions() -> dict[str, str]:
    schema = ExtractedEnquiry.model_json_schema()
    sections = {name: schema["$defs"][_model_name(name)] for name in {f.split(".")[0] for f in FIELD_GUIDE}}
    return {
        name: sections[name.split(".")[0]]["properties"][name.split(".")[1]]["description"]
        for name in FIELD_GUIDE
    }


def _show(value: Value) -> str:
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


def _normal(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).split())


_OPTIONS = _choice_options()
