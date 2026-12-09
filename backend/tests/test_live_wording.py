"""Checks for evidence-linked wording and preservation of engine calculations."""

import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ai.prompt_loader import load_agent_prompt
from ai.report_writer import (
    Activity,
    ReportWording,
    apply_wording,
    generate_wording,
    validate_wording,
)


class WordingTests(unittest.TestCase):
    def setUp(self):
        self.record = SimpleNamespace(
            fields=[SimpleNamespace(field="project.approach", value="Testing three formulations")]
        )
        self.wording = ReportWording(
            title="Recyclable coatings",
            summary="Develop a recyclable coating.",
            uncertainty="Heating could weaken the barrier.",
            activities=[
                Activity(
                    text="Compare the formulations.",
                    field="project.approach",
                    evidence="Testing three formulations",
                ),
                Activity(text="Build a test set-up.", field="project.approach", evidence="Testing"),
                Activity(text="Record the results.", field="project.approach", evidence="formulations"),
            ],
        )

    def test_activity_evidence_must_be_in_reviewed_field(self):
        self.wording.activities[0].evidence = "an invented quote"
        with self.assertRaises(ValueError):
            validate_wording(self.wording, self.record)

    def test_evidence_accepts_equivalent_apostrophes_and_spacing(self):
        self.record.fields[0].value = "They’re testing  three formulations."
        self.wording.activities[0].evidence = "They're testing three formulations."
        self.assertEqual(validate_wording(self.wording, self.record), self.wording)

    def test_no_model_generated_numbers(self):
        self.wording.activities[0].text = "Compare 99 formulations."
        with self.assertRaises(ValueError):
            validate_wording(self.wording, self.record)

    def test_no_model_generated_number_words(self):
        self.wording.summary = "Four prototypes were tested."
        with self.assertRaises(ValueError):
            validate_wording(self.wording, self.record)

    def test_numeric_claim_in_reviewed_fields_can_be_used(self):
        self.wording.activities[0].text = "Compare three formulations."
        self.assertEqual(validate_wording(self.wording, self.record), self.wording)

    def test_financial_claims_are_not_generated_by_writer(self):
        self.wording.summary = "The project will receive €500."
        with self.assertRaises(ValueError):
            validate_wording(self.wording, self.record)

    def test_title_includes_company_and_team_tile_is_removed(self):
        self.record.fields.append(SimpleNamespace(field="company.company_name", value="Example GmbH"))
        view = {
            "html": '<h1>Old</h1><table class="doc-kpis">'
            "<tr><td><strong>1.8 FTE</strong><br>R&amp;D team</td></tr></table>"
            "<h2>1 Project summary</h2>Text<h2>4 Eligible costs and estimated tax credit</h2>Costs",
            "markdown": "# Old\n\n## Estimated eligible costs\n\nCosts",
            "title": "Old",
        }
        result = apply_wording(view, self.wording, self.record)
        self.assertIn("Example GmbH — Recyclable coatings", result["html"])
        self.assertNotIn("1.8 FTE", result["html"])

    def test_engine_costs_and_checks_are_preserved(self):
        validate_wording(self.wording, self.record)
        view = {
            "html": "<h1>Old</h1><h2>1 Project summary</h2>Old text"
            "<h2>4 Eligible costs and estimated tax credit</h2>€83,300 CHECK",
            "markdown": "# Old\n\n## Estimated eligible costs\n\n€83,300 CHECK",
            "amount": 83300,
            "title": "Old",
        }
        result = apply_wording(view, self.wording)
        self.assertIn("€83,300 CHECK", result["html"])
        self.assertIn("€83,300 CHECK", result["markdown"])
        self.assertEqual(result["amount"], 83300)
        self.assertIn("<li>Compare the formulations.</li>", result["html"])
        self.assertNotIn("AI-assisted", result["html"])
        self.assertNotIn("AI-assisted", result["markdown"])

    def test_with_too_few_ai_activities_the_engine_activities_stay(self):
        self.wording.activities = self.wording.activities[:2]
        view = {
            "html": "<h1>Old</h1><h2>1 Project summary</h2>Old text<h2>2 Technical uncertainty</h2>Old"
            "<h2>3 Qualifying R&amp;D activities</h2><table>ENGINE TABLE</table>"
            "<h2>4 Eligible costs and estimated tax credit</h2>Costs",
            "markdown": "# Old\n\n## Qualifying R&D activities\n\nENGINE LIST\n\n"
            "## Estimated eligible costs\n\nCosts",
            "title": "Old",
        }
        result = apply_wording(view, self.wording)
        self.assertIn("Develop a recyclable coating.", result["html"])  # AI summary used
        self.assertIn("<table>ENGINE TABLE</table>", result["html"])
        self.assertNotIn("<li>Compare the formulations.</li>", result["html"])
        self.assertIn("ENGINE LIST", result["markdown"])

    def test_unexpected_report_shape_is_rejected(self):
        with self.assertRaises(ValueError):
            apply_wording({"html": "<h1>Old</h1>", "markdown": ""}, self.wording)

    @patch("openai.OpenAI")
    def test_writer_gets_one_retry_after_validation_failure(self, client):
        self.record.fields.append(
            SimpleNamespace(field="project.uncertainty", value="Heating weakens the barrier")
        )
        invalid = self.wording.model_copy(deep=True)
        invalid.summary = "There were 99 tests."
        client.return_value.responses.parse.side_effect = [
            SimpleNamespace(output_parsed=invalid),
            SimpleNamespace(output_parsed=self.wording),
        ]
        result = generate_wording(self.record)
        self.assertEqual(result.summary, self.wording.summary)
        self.assertEqual(client.return_value.responses.parse.call_count, 2)
        retry = client.return_value.responses.parse.call_args_list[1].kwargs
        self.assertEqual(retry["input"][0]["content"], load_agent_prompt("report_writer"))
        payload = json.loads(retry["input"][1]["content"])
        self.assertEqual(payload["previous_draft"]["summary"], "There were 99 tests.")
        self.assertIn("number not found", payload["reviewer_feedback"][0])

    def test_the_client_we_never_reaches_the_report(self):
        self.wording.summary = "We are developing a recyclable coating."
        with self.assertRaisesRegex(ValueError, "first person"):
            validate_wording(self.wording, self.record)

    def test_at_least_three_activities(self):
        self.wording.activities = self.wording.activities[:1]
        with self.assertRaisesRegex(ValueError, "at least 3"):
            validate_wording(self.wording, self.record)

    def test_an_activity_may_rest_on_the_success_criteria(self):
        self.record.fields.append(
            SimpleNamespace(field="project.success_criteria", value="They will measure barrier strength.")
        )
        self.wording.activities[2] = Activity(
            text="Measure the barrier strength.",
            field="project.success_criteria",
            evidence="barrier strength",
        )
        self.assertEqual(validate_wording(self.wording, self.record), self.wording)

    def test_an_activity_may_rest_on_the_uncertainty(self):
        self.record.fields.append(
            SimpleNamespace(field="project.uncertainty", value="Nobody knows if it survives heating.")
        )
        self.wording.activities[2] = Activity(
            text="Test whether the coating survives heating.",
            field="project.uncertainty",
            evidence="survives heating",
        )
        self.assertEqual(
            validate_wording(self.wording, self.record).activities[2].field, "project.uncertainty"
        )

    def test_an_activity_may_not_rest_on_the_problem(self):
        self.record.fields.append(
            SimpleNamespace(field="project.problem", value="Coatings are not recyclable.")
        )
        self.wording.activities[2] = Activity(
            text="Make coatings recyclable.", field="project.problem", evidence="not recyclable"
        )
        with self.assertRaises(ValueError):
            validate_wording(self.wording, self.record)

    def test_an_activity_without_evidence_is_dropped_when_three_remain(self):
        self.wording.activities.append(
            Activity(text="Invented step.", field="project.approach", evidence="an invented quote")
        )
        result = validate_wording(self.wording, self.record)
        self.assertEqual([a.text for a in result.activities][-1], "Record the results.")
        self.assertEqual(len(result.activities), 3)

    def test_evidence_found_in_another_allowed_field_is_accepted(self):
        self.record.fields.append(SimpleNamespace(field="costs.contractor", value="a lab measuring moisture"))
        self.wording.activities[2] = Activity(
            text="A lab measures moisture.", field="project.approach", evidence="a lab measuring moisture"
        )
        result = validate_wording(self.wording, self.record)
        self.assertEqual(result.activities[2].field, "costs.contractor")

    def test_after_the_retry_fewer_activities_are_accepted(self):
        self.wording.activities[0].evidence = "an invented quote"
        result = validate_wording(self.wording, self.record, need_activities=False)
        self.assertEqual(len(result.activities), 2)

    def test_after_the_retry_other_rules_still_hold(self):
        self.wording.summary = "We are developing a recyclable coating."
        with self.assertRaisesRegex(ValueError, "first person"):
            validate_wording(self.wording, self.record, need_activities=False)

    def test_the_retry_names_the_evidence_that_was_not_found(self):
        self.wording.activities[0].evidence = "an invented quote"
        with self.assertRaisesRegex(ValueError, "an invented quote"):
            validate_wording(self.wording, self.record)


if __name__ == "__main__":
    unittest.main()
