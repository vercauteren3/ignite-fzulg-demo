"""Report checks stay available to the advisor without appearing in downloads."""

import io
import json
import unittest
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

import app
from ai.report_writer import Activity, ReportWording
from ai.review import QAIssue, QAResult


class Record:
    provenance = SimpleNamespace(record_id="record-1")
    fields: ClassVar = [SimpleNamespace(field="project.approach", value="Test the sensor")]

    def field(self, name):
        return SimpleNamespace(value=None)


class ReportEndpointTests(unittest.TestCase):
    @patch.dict("os.environ", {"IGNITE_EXTRACTION_PROVIDER": "openai", "OPENAI_API_KEY": "test-key"})
    @patch("app.review_and_revise")
    @patch("app.server.report_view")
    @patch("app.server.STORE")
    def test_quality_feedback_is_separate_from_downloadable_report(self, store, report_view, revise):
        record = Record()
        store.get_record.return_value = record
        store.add_report.return_value = SimpleNamespace(report_id="report-1", case_id="case-1")
        report_view.return_value = {
            "record_id": "record-1",
            "title": "Sensor",
            "held": False,
            "amount": 100,
            "amount_eur": 100,
            "html": "<h1>Sensor</h1><h2>1 Project summary</h2>Old"
            "<h2>4 Eligible costs and estimated tax credit</h2>€100"
            '<h2 class="doc-notes">Notes for the consultant</h2>Old notes',
            "markdown": "# Sensor\n\n## Estimated eligible costs\n\n€100\n\n"
            "## Check before submitting\n\nOld notes",
        }
        wording = ReportWording(
            title="Sensor",
            summary="Build a sensor.",
            uncertainty="The signal may be too weak.",
            activities=[
                Activity(text="Test the sensor.", field="project.approach", evidence="Test the sensor")
            ],
        )
        revise.return_value = (
            wording,
            QAResult(issues=[QAIssue(field="summary", detail="Check the signal")]),
        )
        request = json.dumps({"record_id": "record-1"}).encode()
        handler = object.__new__(app.Handler)
        handler.headers = {"Content-Length": str(len(request))}
        handler.rfile = io.BytesIO(request)
        handler.send_json = lambda status, data: setattr(handler, "result", (status, data))
        handler.report_with_wording()
        status, response = handler.result
        self.assertEqual(status, 200)
        self.assertIn("Check the signal", response["quality_notes"][0])
        self.assertNotIn("Check the signal", response["html"])
        self.assertNotIn("AI-assisted", response["html"])
        self.assertNotIn("AI-assisted", response["markdown"])
        self.assertEqual(response["amount"], 100)


class LiveWordingGateTests(unittest.TestCase):
    """AI wording runs only with OpenAI as provider and a key set; otherwise the rules-based report."""

    def test_openai_with_a_key_uses_ai_wording(self):
        with patch.dict("os.environ", {"IGNITE_EXTRACTION_PROVIDER": "openai", "OPENAI_API_KEY": "k"}):
            self.assertTrue(app.live_wording())

    def test_no_key_uses_the_rules_based_report(self):
        with patch.dict("os.environ", {"IGNITE_EXTRACTION_PROVIDER": "openai"}, clear=True):
            self.assertFalse(app.live_wording())

    def test_another_provider_uses_the_rules_based_report(self):
        with patch.dict("os.environ", {"IGNITE_EXTRACTION_PROVIDER": "anthropic", "OPENAI_API_KEY": "k"}):
            self.assertFalse(app.live_wording())

    @patch("app.generate_wording")
    @patch("app.server.report_view")
    @patch("app.server.STORE")
    def test_without_a_key_no_ai_call_and_no_fallback_warning(self, store, report_view, generate):
        store.get_record.return_value = Record()
        store.add_report.return_value = SimpleNamespace(report_id="report-1", case_id="case-1")
        report_view.return_value = {
            "held": False,
            "amount_eur": 100,
            "html": "<h1>Sensor</h1><h2>1 Project summary</h2>Text"
            '<h2>3 Qualifying R&amp;D activities</h2><table class="doc-wp"><tr><td>Task</td></tr></table>'
            "<h2>4 Eligible costs and estimated tax credit</h2>€100"
            '<h2 class="doc-notes">Notes for the consultant</h2>Notes',
            "markdown": "# Sensor\n\n## Qualifying R&D activities\n\nTask\n\n"
            "## Estimated eligible costs\n\n€100\n\n## Check before submitting\n\nNotes",
        }
        request = json.dumps({"record_id": "record-1"}).encode()
        handler = object.__new__(app.Handler)
        handler.headers = {"Content-Length": str(len(request))}
        handler.rfile = io.BytesIO(request)
        handler.send_json = lambda status, data: setattr(handler, "result", (status, data))
        with patch.dict("os.environ", {}, clear=True):
            handler.report_with_wording()
        status, response = handler.result
        generate.assert_not_called()
        self.assertEqual(status, 200)
        self.assertNotIn("could not be prepared", " ".join(response.get("quality_notes", [])))


if __name__ == "__main__":
    unittest.main()
