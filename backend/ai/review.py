"""Independent, feedback-only reviewers for the local OpenAI prototype."""

import json
import os

from pydantic import BaseModel, Field

from ai.prompt_loader import load_agent_prompt


class QAIssue(BaseModel):
    field: str = Field(description="Field or report section requiring review")
    detail: str = Field(description="Specific concern, grounded in the supplied evidence")


class QAResult(BaseModel):
    issues: list[QAIssue] = Field(
        description="Problems requiring correction or human review; empty if none found"
    )


def review_and_revise(writer, reviewer):
    """At most two revisions; the reviewer never edits the writer's output."""
    draft = writer([], None)
    try:
        review = reviewer(draft)
    except Exception:
        return draft, None  # Clearly mark an unavailable check; never claim it passed.
    for _ in range(2):
        if not review.issues:
            break
        feedback = [f"{item.field}: {item.detail}" for item in review.issues]
        try:
            revised = writer(feedback, draft)
        except Exception:
            return draft, review
        try:
            next_review = reviewer(revised)
        except Exception:
            return draft, review  # Keep the last actually reviewed draft and its concerns.
        draft, review = revised, next_review
    return draft, review


def qa_call(instructions, payload):
    from openai import OpenAI

    result = OpenAI(timeout=45, max_retries=0).responses.parse(
        model=os.environ.get("IGNITE_OPENAI_MODEL", "gpt-4o"),
        store=False,
        input=[
            {"role": "system", "content": instructions},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ],
        text_format=QAResult,
    )
    if result.output_parsed is None:
        raise ValueError("QA review was incomplete")
    return result.output_parsed


def review_extraction(enquiry, extraction):
    return qa_call(
        load_agent_prompt("extraction_reviewer"),
        {"enquiry": enquiry, "extraction": extraction.model_dump(mode="json")},
    )


def review_report(fields, wording):
    return qa_call(
        load_agent_prompt("report_reviewer"),
        {"reviewed_fields": fields, "draft": wording.model_dump(mode="json")},
    )
