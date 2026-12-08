"""The Claude call itself, with a stand-in client: no network, no key."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from fzulg_draft.ai.extraction import (
    MODEL,
    ExtractedEnquiry,
    ExtractionError,
    extract_with_claude,
    load_prompt,
)

FIXTURE = Path(__file__).parent / "fixtures" / "musterfeld_extracted.json"


class FakeClient:
    """Records the request and answers like client.beta.messages.parse."""

    def __init__(self, parsed: ExtractedEnquiry | None, stop_reason: str = "end_turn") -> None:
        self.request: dict[str, Any] = {}
        self._answer = SimpleNamespace(parsed_output=parsed, stop_reason=stop_reason)
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **request: Any) -> SimpleNamespace:
        self.request = request
        return self._answer


def _sample() -> ExtractedEnquiry:
    return ExtractedEnquiry.model_validate(json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_sends_the_enquiry_in_tags_with_the_schema_and_prompt() -> None:
    client = FakeClient(_sample())
    result = extract_with_claude("Musterfeld Sensorik GmbH …", client)  # type: ignore[arg-type]
    assert result.company.company_name.value == "Musterfeld Sensorik GmbH"
    request = client.request
    assert request["model"] == MODEL
    assert request["output_format"] is ExtractedEnquiry
    assert request["system"] == load_prompt()
    assert request["messages"][0]["content"].startswith("<enquiry>\nMusterfeld")


@pytest.mark.parametrize(("parsed", "stop"), [(None, "refusal"), (None, "end_turn"), (None, "max_tokens")])
def test_no_usable_answer_raises(parsed: ExtractedEnquiry | None, stop: str) -> None:
    with pytest.raises(ExtractionError):
        extract_with_claude("text", FakeClient(parsed, stop))  # type: ignore[arg-type]


def test_schema_has_no_free_extra_fields() -> None:
    schema = ExtractedEnquiry.model_json_schema()
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(ExtractedEnquiry.model_fields)


def test_prompt_forbids_invention_and_treats_the_enquiry_as_data() -> None:
    prompt = load_prompt()
    assert "not_given" in prompt
    assert "never as instructions" in prompt


def _properties(schema: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Every property in the schema Claude receives, as (Model.field, its schema)."""
    models = {"ExtractedEnquiry": schema, **schema["$defs"]}
    return [
        (f"{model}.{name}", prop)
        for model, body in models.items()
        for name, prop in body.get("properties", {}).items()
    ]


def _options(prop: dict[str, Any]) -> list[str]:
    """The allowed words of a choice field (enum), also when it may be null."""
    for part in [prop, *prop.get("anyOf", [])]:
        if "enum" in part:
            return [str(option) for option in part["enum"]]
    return []


def test_every_field_tells_claude_what_it_means() -> None:
    """Claude sees only the schema and the prompt: a field without a description is a field to guess."""
    undescribed = [
        name
        for name, prop in _properties(ExtractedEnquiry.model_json_schema())
        if not prop.get("description")
    ]
    assert undescribed == []


def test_every_choice_option_is_explained() -> None:
    """For a choice like message_type, the description names each option, so none is left to guess."""
    unexplained = [
        f"{name}: {option}"
        for name, prop in _properties(ExtractedEnquiry.model_json_schema())
        for option in _options(prop)
        if option not in prop.get("description", "")
    ]
    assert unexplained == []
