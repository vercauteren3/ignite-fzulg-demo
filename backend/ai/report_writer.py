"""Optional evidence-linked narrative for the local OpenAI demo.

Calculations, decisions and consultant checks remain the rules engine's output.
The model sees only the reviewed project fields, not the original enquiry.
"""

import html
import json
import os
import re
import unicodedata

from pydantic import BaseModel, Field

from ai.prompt_loader import load_agent_prompt


class Activity(BaseModel):
    text: str
    field: str
    evidence: str


class ReportWording(BaseModel):
    title: str
    summary: str
    uncertainty: str
    activities: list[Activity] = Field(min_length=1, max_length=6)  # validate_wording asks for 3 or more


FIELDS = {
    "project.problem",
    "project.novelty",
    "project.uncertainty",
    "project.approach",
    "project.state_of_art",
    "project.technical_risks",
    "project.success_criteria",
    "project.beyond_routine",
    "project.work_plan",
    "company.company_name",
    "company.business_description",
    "costs.contractor_details",
    "costs.contractor",
}
# Where an activity may come from: the client's description of the work or of the open technical question
# (as the engine's activities do), never the problem or the goal.
ACTIVITY_FIELDS = {
    "project.approach",
    "project.uncertainty",
    "project.success_criteria",
    "project.work_plan",
    "costs.contractor",
}
MIN_ACTIVITIES = 3  # asked of the writer on its first attempt
MIN_SHOWN_ACTIVITIES = 2  # fewer evidenced activities than this: the engine's activities table stays
# The application speaks about the company; the client's "we" must not reach it.
FIRST_PERSON = re.compile(r"\b(?:we|our|ours|us)\b", re.IGNORECASE)
NUMBER_WORDS = re.compile(
    r"\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen|twice)\b|\b\d+(?:[.,]\d+)*\b",
    re.I,
)
MONEY_OR_RATE = re.compile(r"€|\b(?:eur|euro|euros|percent|percentage)\b|%", re.I)


def _normal_evidence(text):
    """Normalize typography only; the same words and punctuation must still be present."""
    replacements = {"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-"}
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans(replacements))
    return " ".join(text.split()).lower()


def reviewed_fields(record):
    return {
        f.field: str(f.value)
        for f in record.fields
        if f.field in FIELDS and f.value is not None and str(f.value).strip()
    }


def validate_wording(output, record, *, need_activities=True):
    """Raise ValueError if the text breaks a rule. With need_activities=False, fewer than MIN_ACTIVITIES
    supported activities is accepted: the report then keeps the engine's activities (apply_wording)."""
    fields = reviewed_fields(record)
    source_numbers = {
        match.group().lower() for value in fields.values() for match in NUMBER_WORDS.finditer(value)
    }
    for text in [output.title, output.summary, output.uncertainty, *(a.text for a in output.activities)]:
        if not text.strip() or len(text) > 2200:
            raise ValueError("Invalid narrative text")
        if MONEY_OR_RATE.search(text):
            raise ValueError("Financial figures belong in the deterministic calculation")
        if any(match.group().lower() not in source_numbers for match in NUMBER_WORDS.finditer(text)):
            raise ValueError("Narrative contains a number not found in reviewed fields")
    for text in [output.title, output.summary, output.uncertainty, *(a.text for a in output.activities)]:
        if FIRST_PERSON.search(text):
            raise ValueError("Narrative uses the first person; write about the company")
    if len(output.title) > 160:
        raise ValueError("Title too long")
    # An activity stays only if its evidence is the client's own words in one of the allowed fields.
    supported, unsupported = [], []
    for item in output.activities:
        source = _evidence_field(item, fields)
        if source:
            supported.append(item.model_copy(update={"field": source}))
        else:
            unsupported.append(item.evidence)
    if need_activities and len(supported) < MIN_ACTIVITIES:
        detail = (
            f" (not found in the allowed fields: {'; '.join(repr(e) for e in unsupported)})"
            if unsupported
            else ""
        )
        raise ValueError(
            f"List at least {MIN_ACTIVITIES} distinct activities with evidence from the record{detail}"
        )
    return output.model_copy(update={"activities": supported})


def _evidence_field(item, fields):
    """The allowed field holding the activity's evidence (the one it names first), or None."""
    evidence = _normal_evidence(item.evidence)
    if not evidence:
        return None
    order = [item.field, *sorted(ACTIVITY_FIELDS - {item.field})]
    return next(
        (f for f in order if f in ACTIVITY_FIELDS and evidence in _normal_evidence(fields.get(f, ""))), None
    )


def generate_wording(record, feedback=None, previous=None):
    from openai import OpenAI

    fields = reviewed_fields(record)
    if not fields.get("project.approach") or not fields.get("project.uncertainty"):
        raise ValueError("Insufficient reviewed project information")
    client = OpenAI(timeout=30, max_retries=0)
    system = load_agent_prompt("report_writer")
    validation_feedback = []
    previous_draft = previous.model_dump(mode="json") if previous else None
    for attempt in range(2):
        response = client.responses.parse(
            model=os.environ.get("IGNITE_OPENAI_MODEL", "gpt-4o"),
            store=False,
            input=[
                {"role": "system", "content": system},
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "reviewed_fields": fields,
                            "previous_draft": previous_draft,
                            "reviewer_feedback": (feedback or []) + validation_feedback,
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            text_format=ReportWording,
        )
        if response.output_parsed is None:
            raise ValueError("No structured wording returned")
        try:
            # The retry may keep fewer evidenced activities: the summary and uncertainty are still used.
            return validate_wording(response.output_parsed, record, need_activities=not attempt)
        except ValueError as exc:
            if attempt:
                raise
            previous_draft = response.output_parsed.model_dump(mode="json")
            validation_feedback = [load_agent_prompt("report_validation_retry").replace("{reason}", str(exc))]
    raise ValueError("Wording validation failed")


def apply_wording(view, wording, record=None):
    """Replace narrative only; leave the deterministic cost and checks sections intact."""
    document = view["html"]
    before, marker, after = document.partition("<h2>1 Project summary</h2>")
    _, marker4, rest = after.partition("<h2>4 Eligible costs and estimated tax credit</h2>")
    if not marker or not marker4 or not re.search(r"<h1>.*?</h1>", before, re.S):
        raise ValueError("Unexpected report format")
    e = html.escape
    company = (
        next((str(f.value) for f in record.fields if f.field == "company.company_name" and f.value), "")
        if record
        else ""
    )
    title = f"{company} — {wording.title}" if company else wording.title
    before = re.sub(r"<h1>.*?</h1>", lambda _: "<h1>" + e(title) + "</h1>", before, count=1, flags=re.S)
    before = re.sub(r"<td><strong>[^<]*</strong><br>R&amp;D team</td>", "", before, count=1)
    activities_html = "".join("<li>" + e(a.text) + "</li>" for a in wording.activities)
    # Too few activities traced to the client's words: keep the engine's activities table.
    marker3 = "<h2>3 Qualifying R&amp;D activities</h2>"
    engine_activities = len(wording.activities) < MIN_SHOWN_ACTIVITIES and marker3 in after
    if engine_activities:
        activities_section = marker3 + after.split(marker3, 1)[1].split(marker4, 1)[0]
    else:
        activities_section = marker3 + "<ul>" + activities_html + "</ul>"
    narrative = (
        "<h2>1 Project summary</h2><p>" + e(wording.summary) + "</p>"
        '<h2>2 Technical uncertainty</h2><p class="doc-key">'
        + e(wording.uncertainty)
        + "</p>"
        + activities_section
    )
    result = dict(view)
    result["title"] = title
    result["html"] = before + narrative + marker4 + rest
    # The Markdown export and the stored report must describe the same narrative as the page.
    markdown = view["markdown"]
    split = re.search(r"^## Estimated eligible costs", markdown, re.M)
    if not split:
        raise ValueError("Unexpected Markdown report format")
    activities = "\n".join("- " + a.text for a in wording.activities)
    if engine_activities:
        found = re.search(
            r"^## Qualifying R&D activities\n\n(.*?)\n\n(?=^## Estimated eligible costs)",
            markdown,
            re.M | re.S,
        )
        if found:
            activities = found.group(1)
    result["markdown"] = (
        "# " + title + "\n\n"
        "## Project title and summary\n\n"
        + wording.summary
        + "\n\n## Statement of technical uncertainty\n\n"
        + wording.uncertainty
        + "\n\n## Qualifying R&D activities\n\n"
        + activities
        + "\n\n"
        + markdown[split.start() :]
    )
    return result
