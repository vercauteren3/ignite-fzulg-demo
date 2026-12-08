"""phrasing.py: the client's words in application language, changed only in their opening words."""

from __future__ import annotations

from datetime import date

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.export import activity_line
from fzulg_draft.reports.phrasing import (
    business_clause,
    company_voice,
    contractor_sentence,
    in_this_project,
    objective,
    open_question,
)
from fzulg_draft.rules.rules_loader import Settings


def test_open_question() -> None:
    assert open_question("Nobody knows yet whether X works.") == ("whether X works", "")
    assert open_question("It is unclear how fast it is. More text.") == ("how fast it is", "More text.")
    assert open_question("We don't know if it scales") == ("if it scales", "")
    assert open_question("The signal may drown in noise.") is None
    assert open_question("Nobody knows the answer.") is None  # no question word: left as written


def test_company_voice_and_objective() -> None:
    assert company_voice("They are testing three methods. We have built a rig.") == (
        "The company is testing three methods. The company has built a rig."
    )
    assert company_voice("A lab runs part of it.") == "A lab runs part of it."
    assert objective("They want a sensor that warns early.") == "a sensor that warns early."
    assert objective("We want to build X.") == "to build X."
    assert objective("A sensor that warns early.") == "A sensor that warns early."


def test_in_this_project() -> None:
    assert in_this_project("Nobody knows yet whether X works.") == "Establishing whether X works."
    assert in_this_project("They are testing three methods on a test rig.") == (
        "The company is testing three methods on a test rig."
    )


def test_work_packages_say_what_they_mean_in_this_project(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    lines = [activity_line(a) for a in build_draft(musterfeld, settings, today=today).activities]
    assert all("“" not in line and "Based on" not in line for line in lines)
    assert any(
        "In this project: The company is testing three signal-processing methods on a test rig." in line
        for line in lines
    )
    assert any("In this project: Establishing whether the early signal of damage" in line for line in lines)


# --- content review ---------------------------------------------------------------------------------

from fzulg_draft.reports.phrasing import approach_object, competing_requirements  # noqa: E402

SAMPLE_QUESTION = (
    "whether the early signal of damage can be told apart from normal pump noise with so little computing "
    "power on the chip"
)


def test_the_open_question_splits_into_two_competing_requirements() -> None:
    assert competing_requirements(SAMPLE_QUESTION) == (
        "the early signal of damage must be told apart from normal pump noise",
        "little computing power on the chip",
    )


def test_no_split_without_a_limit_or_a_can() -> None:
    assert competing_requirements("whether the coating survives salt water") is None
    assert competing_requirements("whether the design is final with the new supplier") is None  # no 'can'
    assert competing_requirements("how to cut costs") is None


def test_the_object_of_the_approach() -> None:
    assert approach_object("They are testing three signal-processing methods on a test rig.") == (
        "three signal-processing methods"
    )
    assert approach_object("We compare two coatings in a salt-spray chamber.") == "two coatings"
    assert approach_object("Some work happens.") is None


def test_the_contractor_as_a_sentence() -> None:
    assert (
        contractor_sentence(
            "a university lab that runs part of the signal-processing research under contract"
        )
        == "A university lab runs part of the signal-processing research under contract."
    )
    assert contractor_sentence("University lab that runs tests") == "A university lab runs tests."
    assert contractor_sentence("Fraunhofer IIS that builds the rig") == "Fraunhofer IIS builds the rig."
    assert contractor_sentence("Fraunhofer IIS") is None  # a bare name is no sentence


def test_a_noun_like_test_chamber_is_not_read_as_the_verb() -> None:
    approach = "The team is building a small test chamber and comparing three airflow patterns at 40 degrees."
    assert approach_object(approach) == "three airflow patterns"


def test_a_first_person_business_description_speaks_about_the_company() -> None:
    assert (
        business_clause("We are a food-processing equipment company")
        == "is a food-processing equipment company"
    )
    assert business_clause("We make pumps") == "makes pumps"
    assert business_clause("makes vibration sensors") == "makes vibration sensors"


def test_we_are_developing_gives_the_objective() -> None:
    assert (
        objective("We are developing a drying process for apple pieces.")
        == "a drying process for apple pieces."
    )


def test_a_contractor_doing_something_reads_as_a_sentence() -> None:
    assert contractor_sentence("university laboratory carrying out moisture analysis under contract") == (
        "A university laboratory carries out moisture analysis under contract."
    )


def test_a_question_written_as_whether_is_the_open_question() -> None:
    assert open_question("Whether X works with little power.") == ("whether X works with little power", "")


def test_a_contractor_sentence_is_kept() -> None:
    assert contractor_sentence("A university lab runs part of the research under contract") == (
        "A university lab runs part of the research under contract."
    )


def test_an_approach_written_as_a_note_speaks_about_the_company() -> None:
    assert company_voice("Testing three methods.") == "The company is testing three methods."


def test_our_becomes_the_companys() -> None:
    assert company_voice("Our engineers are testing two additives.") == (
        "The company's engineers are testing two additives."
    )
    assert company_voice("In our first trials, 4 of 10 trays warped.") == (
        "In the company's first trials, 4 of 10 trays warped."
    )
    assert company_voice("Hours of labour are tracked.") == "Hours of labour are tracked."  # whole word only
