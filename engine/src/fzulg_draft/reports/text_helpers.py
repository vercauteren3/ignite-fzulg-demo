"""Text helpers: sentence splitting and cue matching (used by the screen and activities), and the
locale-independent formatters for numbers, shares and months shown to consultants.

A cue ending in '*' matches any word that starts with it ('test*' -> 'testing', 'testen'). Any other cue
matches only as a whole word or phrase ('ob' matches 'Ob es geht', not 'job'). Matching ignores case, and
spaces inside a phrase match any run of whitespace.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from functools import lru_cache

from fzulg_draft.records.enquiry import TEXT_FIELDS, Enquiry
from fzulg_draft.records.result_types import Evidence

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


def split_sentences(text: str) -> list[str]:
    """Split on sentence-ending punctuation followed by whitespace, and on line breaks."""
    return [part.strip() for part in _SENTENCE_END.split(text) if part.strip()]


@lru_cache(maxsize=1024)
def _pattern(cue: str) -> re.Pattern[str]:
    prefix = cue.endswith("*")
    body = re.escape(cue.removesuffix("*")).replace(r"\ ", r"\s+")
    return re.compile(rf"(?<!\w){body}" + ("" if prefix else r"(?!\w)"), re.IGNORECASE)


def find_cues(text: str, cues: Sequence[str]) -> list[tuple[str, str]]:
    """(cue, first sentence containing it) for each cue found, in the order the cues are given."""
    sentences = split_sentences(text)
    hits: list[tuple[str, str]] = []
    for cue in cues:
        sentence = next((s for s in sentences if _pattern(cue).search(s)), None)
        if sentence is not None:
            hits.append((cue, sentence))
    return hits


def collect_evidence(enquiry: Enquiry, fields: Sequence[str], cues: Sequence[str]) -> tuple[Evidence, ...]:
    """Every cue hit in the given text fields, field by field. A cue may appear once per field.

    Callers that count distinct cues should count {e.cue for e in evidence}.
    """
    evidence: list[Evidence] = []
    for field in fields:
        for cue, sentence in find_cues(str(getattr(enquiry, field)), cues):
            evidence.append(Evidence(field=field, label=TEXT_FIELDS[field], sentence=sentence, cue=cue))
    return tuple(evidence)


# Formatting

MONTHS = (
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December",
)  # fmt: skip


def plain_number(value: Decimal) -> str:
    """Decimal('60') -> '60', Decimal('2.40') -> '2.4', never an exponent."""
    return format(value.normalize(), "f")


def format_pct(share: Decimal) -> str:
    """A share as a percentage: Decimal('0.70') -> '70%', Decimal('0.245') -> '24.5%'."""
    return f"{plain_number(share * 100)}%"


def month_year(day: date) -> str:
    """'March 2025', whatever the machine's locale."""
    return f"{MONTHS[day.month - 1]} {day.year}"


def year_list(years: tuple[int, ...]) -> str:
    """(2025, 2026) -> '2025, 2026'."""
    return ", ".join(str(year) for year in years)


NUMBER_WORDS = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
]


def person_months(team_size: int, time_share_pct: Decimal) -> int:
    """Person-months a year, rounded: 4 people at 60% -> 29 (4 x 0.6 x 12 = 28.8). The BSFZ work plan asks for
    person-months; the split per work package is the consultant's."""
    return int(
        (Decimal(team_size) * time_share_pct * 12 / 100).quantize(Decimal(1), rounding="ROUND_HALF_UP")
    )


def team_noun(roles: str) -> str:
    """'engineers' -> 'engineers'; anything longer than a plural of up to 3 words -> 'employees'."""
    words = roles.strip().lower().split()
    return " ".join(words) if 0 < len(words) <= 3 and words[-1].endswith("s") else "employees"


def count_word(n: int) -> str:
    """4 -> 'Four' (start of a sentence), 15 -> '15': small counts read as words in an application."""
    return NUMBER_WORDS[n].capitalize() if 0 <= n < len(NUMBER_WORDS) else str(n)
