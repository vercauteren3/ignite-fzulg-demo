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
    safe_fallback,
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
                )
            ],
        )

    def test_activity_evidence_must_be_in_reviewed_field(self):
        self.wording.activities[0].evidence = "an invented quote"
        with self.assertRaises(ValueError):
            validate_wording(self.wording, self.record)

    def test_evidence_accepts_equivalent_apostrophes_and_spacing(self):
        self.record.fields[0].value = 'They’re testing  three formulations.'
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

    def test_fallback_avoids_invented_work_packages(self):
        view = {
            "html": '<table class="doc-wp"><tr><td>Invented task</td></tr></table>€83,300',
            "markdown": "## Qualifying R&D activities\n\nInvented task\n\n"
            "## Estimated eligible costs\n\n€83,300",
        }
        result = safe_fallback(view, self.record)
        for key in ("html", "markdown"):
            self.assertNotIn("Invented task", result[key])
            self.assertIn("Testing three formulations", result[key])
            self.assertIn("€83,300", result[key])

    def test_fallback_title_does_not_cut_off_the_project_description(self):
        self.record.fields.extend([
            SimpleNamespace(field='company.company_name', value='Steinbrücke Bau GmbH'),
            SimpleNamespace(field='project.project_title', value=None),
            SimpleNamespace(field='project.problem', value='The team wants to develop a repair mixture that gains strength quickly at low temperatures without needing external heating.'),
        ])
        view = {'title': 'The team wants to develop a repair mixture without',
                'html': '<h1>Old</h1><table class="doc-wp"><tr><td>Old</td></tr></table>',
                'markdown': '# Old\n\n## Qualifying R&D activities\n\nOld\n\n## Estimated eligible costs\n\nCosts'}
        result = safe_fallback(view, self.record)
        self.assertIn('without needing external heating', result['title'])
        self.assertIn('Steinbrücke Bau GmbH', result['title'])
        self.assertIn('without needing external heating', result['html'])

    def test_long_fallback_title_uses_a_complete_generic_title(self):
        self.record.fields.extend([
            SimpleNamespace(field='company.company_name', value='Example GmbH'),
            SimpleNamespace(field='project.project_title', value=None),
            SimpleNamespace(field='project.problem', value='This project ' + 'describes a long technical objective ' * 20),
        ])
        view = {'title': 'A cut-off title',
                'html': '<h1>Old</h1><table class="doc-wp"><tr><td>Old</td></tr></table>',
                'markdown': '# Old\n\n## Qualifying R&D activities\n\nOld\n\n## Estimated eligible costs\n\nCosts'}
        result = safe_fallback(view, self.record)
        self.assertEqual(result['title'], 'Example GmbH — R&D project')


if __name__ == "__main__":
    unittest.main()
