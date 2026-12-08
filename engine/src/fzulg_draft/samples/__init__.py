"""The two demo enquiries: the brief's sample (Musterfeld Sensorik) and a routine website redesign."""

from __future__ import annotations

import json
from importlib import resources
from typing import Any

SAMPLES: dict[str, str] = {
    "musterfeld": "musterfeld_sensorik.json",
    "website": "website_redesign.json",
}


def load_sample(name: str) -> dict[str, Any]:
    """Raw enquiry data for a sample, minus the '_'-prefixed notes. Raises KeyError for unknown names."""
    raw: dict[str, Any] = json.loads(resources.files(__name__).joinpath(SAMPLES[name]).read_text("utf-8"))
    return {key: value for key, value in raw.items() if not key.startswith("_")}


SAMPLE_TEXTS: dict[str, str] = {"musterfeld": "musterfeld_sensorik.txt"}


def load_sample_text(name: str) -> str:
    """A sample enquiry as free text, the way it arrives. KeyError if unknown name."""
    return resources.files(__name__).joinpath(SAMPLE_TEXTS[name]).read_text("utf-8")


# Claude's answers recorded for the sample texts, so extraction can be shown without an API key.
# Each answer has a .meta.json next to it: model, time, and the prompt and schema it was given.
CLAUDE_ANSWERS: dict[str, str] = {"musterfeld": "musterfeld_claude_answer.json"}


def load_claude_answer(name: str) -> dict[str, Any]:
    """Claude's recorded answer for a sample text, as JSON data. KeyError if unknown name."""
    data: dict[str, Any] = json.loads(
        resources.files(__name__).joinpath(CLAUDE_ANSWERS[name]).read_text("utf-8")
    )
    return data


def load_claude_answer_meta(name: str) -> dict[str, Any]:
    """Where a recorded Claude answer comes from: model, when, and the prompt and schema it was given."""
    meta_file = CLAUDE_ANSWERS[name].replace(".json", ".meta.json")
    data: dict[str, Any] = json.loads(resources.files(__name__).joinpath(meta_file).read_text("utf-8"))
    return data
