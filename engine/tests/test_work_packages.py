"""Activity mapping: which R&D activity templates the client's own words support."""

from __future__ import annotations

from collections.abc import Callable

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.records.result_types import Activity
from fzulg_draft.rules.rules_loader import ActivityTemplate, Settings
from fzulg_draft.rules.work_packages import ACTIVITY_FIELDS, map_activities

TECHNICAL = {"feasibility", "compare-methods", "experimental-testing", "algorithm-development"}


def _supported(activities: tuple[Activity, ...]) -> set[str]:
    return {a.id for a in activities if a.supported}


def test_sample_supports_the_five_expected_activities(musterfeld: Enquiry, settings: Settings) -> None:
    activities = map_activities(musterfeld, settings.activities)
    assert _supported(activities) == TECHNICAL | {"contract-research"}
    by_id = {a.id: a for a in activities}
    for always in ("requirements", "evaluation-documentation"):
        assert always in by_id
        assert by_id[always].supported is False
        assert by_id[always].evidence == ()


def test_website_supports_none_of_the_technical_activities(website: Enquiry, settings: Settings) -> None:
    activities = map_activities(website, settings.activities)
    assert not (_supported(activities) & TECHNICAL)


def test_contract_research_needs_contractor_costs(
    make_enquiry: Callable[..., Enquiry], settings: Settings
) -> None:
    enquiry = make_enquiry(contractor_costs_eur=0)
    ids = [a.id for a in map_activities(enquiry, settings.activities)]
    assert "contract-research" not in ids


def test_evidence_sentences_are_verbatim_client_text(musterfeld: Enquiry, settings: Settings) -> None:
    for activity in map_activities(musterfeld, settings.activities):
        if activity.supported:
            assert activity.evidence, activity.id
        for ev in activity.evidence:
            assert ev.field in ACTIVITY_FIELDS
            assert ev.sentence in str(getattr(musterfeld, ev.field))


def test_config_order_is_kept(musterfeld: Enquiry, settings: Settings) -> None:
    ids = [a.id for a in map_activities(musterfeld, settings.activities)]
    config_ids = [t.id for t in settings.activities]
    assert ids == [i for i in config_ids if i in ids]


def test_unsupported_template_without_always_suggest_is_left_out(musterfeld: Enquiry) -> None:
    template = ActivityTemplate(id="x", title="X", description="X.", triggers=("blockchain",))
    assert map_activities(musterfeld, [template]) == ()


def test_always_suggest_template_is_supported_when_triggered(musterfeld: Enquiry) -> None:
    template = ActivityTemplate(id="x", title="X", description="X.", triggers=("pump",), always_suggest=True)
    (activity,) = map_activities(musterfeld, [template])
    assert activity.supported is True
    assert activity.evidence[0].cue == "pump"


def test_requires_contractor_with_costs_but_no_trigger_is_unsupported(musterfeld: Enquiry) -> None:
    template = ActivityTemplate(
        id="x",
        title="X",
        description="X.",
        triggers=("blockchain",),
        requires_contractor=True,
        always_suggest=True,
    )
    (activity,) = map_activities(musterfeld, [template])
    assert activity.supported is False


def test_same_input_gives_same_output(musterfeld: Enquiry, settings: Settings) -> None:
    assert map_activities(musterfeld, settings.activities) == map_activities(musterfeld, settings.activities)
