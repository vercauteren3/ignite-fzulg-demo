"""Activity mapping: match the activity templates in config/activities.toml against the client's own words.

An activity is supported when at least one of its triggers appears in the client's text (and, for contract
research, when contractor costs were entered). Each supported activity carries the client sentences that
triggered it. Unsupported activities are listed only when the template says always_suggest, so the
consultant can confirm them with the client.
"""

from __future__ import annotations

from collections.abc import Sequence

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.records.result_types import Activity
from fzulg_draft.rules.rules_loader import ActivityTemplate
from fzulg_draft.reports.text_helpers import collect_evidence

ACTIVITY_FIELDS: tuple[str, ...] = (
    "problem",
    "uncertainty",
    "novelty",
    "approach",
    "contractor_description",
    "equipment_description",
)
"""The enquiry fields searched for triggers, in the order their evidence is listed."""


def map_activities(enquiry: Enquiry, templates: Sequence[ActivityTemplate]) -> tuple[Activity, ...]:
    """One Activity per supported or always-suggested template, in config order."""
    activities = (_map_one(enquiry, template) for template in templates)
    return tuple(activity for activity in activities if activity is not None)


def _map_one(enquiry: Enquiry, template: ActivityTemplate) -> Activity | None:
    """The Activity for one template, or None when it is unsupported and not always suggested."""
    evidence = collect_evidence(enquiry, ACTIVITY_FIELDS, template.triggers)
    has_contractor = enquiry.contractor_costs_eur > 0
    supported = bool(evidence) and (has_contractor or not template.requires_contractor)
    if not supported and not template.always_suggest:
        return None
    return Activity(
        id=template.id,
        title=template.title,
        description=template.description,
        supported=supported,
        evidence=evidence if supported else (),
    )
