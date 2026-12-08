"""Every record can be traced back: which record, made when, by which code, from which Claude run."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from fzulg_draft import __version__
from fzulg_draft.ai.extraction import load_prompt
from fzulg_draft.records.extraction_result import FORMAT_VERSION, prompt_fingerprint, schema_fingerprint
from fzulg_draft.records.intake import IntakeForm, extract_sample, record_from_form
from fzulg_draft.samples import load_claude_answer_meta, load_sample_text

WHEN = datetime(2026, 12, 8, 15, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 8, 16, 30, tzinfo=UTC)
TEXT = load_sample_text("musterfeld")


def _manual(when: datetime = WHEN):  # type: ignore[no-untyped-def]
    form = IntakeForm(
        country="Germany", scheme="FZulG", values={"company.company_name": "Musterfeld Sensorik GmbH"}
    )
    return record_from_form(form, created_at=when)


def test_every_record_has_an_id_a_format_version_a_time_and_the_code_version() -> None:
    p = _manual().provenance
    assert uuid.UUID(p.record_id)
    assert p.format_version == FORMAT_VERSION
    assert p.created_at == WHEN
    assert p.engine_version == __version__
    assert p.schema_sha256 == schema_fingerprint()
    assert p.previous_record_id is None


def test_two_records_never_share_an_id() -> None:
    assert _manual().provenance.record_id != _manual().provenance.record_id


def test_a_reviewed_record_points_back_to_claudes_record_and_keeps_both_times() -> None:
    claude = extract_sample(TEXT, created_at=WHEN)
    reviewed = record_from_form(
        IntakeForm(country="Germany", scheme="FZulG", values={}), previous=claude, created_at=LATER
    )
    assert reviewed.provenance.previous_record_id == claude.provenance.record_id
    assert reviewed.provenance.created_at == LATER  # when the analyst finished
    assert reviewed.run.extracted_at == claude.run.extracted_at  # when Claude read the enquiry


def test_a_typed_record_says_no_claude_was_involved() -> None:
    run = _manual().run
    assert run.source == "entered by analyst"
    assert (run.model, run.prompt_sha256, run.schema_sha256, run.extracted_at) == (None, None, None, None)


def test_the_saved_claude_answer_says_when_and_with_which_prompt_and_schema_it_was_made() -> None:
    meta = load_claude_answer_meta("musterfeld")
    assert meta["model"] == "claude-opus-5-5"
    datetime.fromisoformat(meta["created_at"])
    # If the prompt or schema changes, this fails: the saved answer must then be made again.
    assert meta["prompt_sha256"] == prompt_fingerprint(load_prompt())
    assert meta["schema_sha256"] == schema_fingerprint()


def test_an_extracted_record_carries_the_saved_answers_origin() -> None:
    meta = load_claude_answer_meta("musterfeld")
    run = extract_sample(TEXT, created_at=WHEN).run
    assert run.extracted_at == datetime.fromisoformat(meta["created_at"])
    assert (run.prompt_sha256, run.schema_sha256) == (meta["prompt_sha256"], meta["schema_sha256"])


def test_provenance_survives_json() -> None:
    record = _manual()
    again = json.loads(record.model_dump_json())
    assert again["provenance"]["record_id"] == record.provenance.record_id
    assert again["provenance"]["format_version"] == FORMAT_VERSION
