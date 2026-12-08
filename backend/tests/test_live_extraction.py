"""Exercise extraction revision and compatibility with the engine's immutable record check."""

import json
import os
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import http_api as server  # Initializes the engine import path.
from ai.extract import extract_enquiry
from ai.prompt_loader import load_agent_prompt
from ai.review import QAIssue, QAResult
from fzulg_draft.ai.extraction import ExtractedEnquiry
from fzulg_draft.records.extraction_result import prompt_fingerprint
from fzulg_draft.records.intake import IntakeError, _is_claudes_record


class ExtractionRevisionTests(unittest.TestCase):
    @patch.dict(os.environ, {"IGNITE_EXTRACTION_PROVIDER": "openai", "OPENAI_API_KEY": "test-only"})
    @patch("ai.extract.review_extraction")
    @patch("ai.extract.extract_sample", side_effect=IntakeError({"enquiry": "not sample"}))
    @patch("openai.OpenAI")
    def test_revision_receives_prior_extraction_and_keeps_engine_record_valid(self, client, sample, review):
        path = Path(server.ENGINE) / "fzulg_draft/samples/musterfeld_claude_answer.json"
        extracted = ExtractedEnquiry.model_validate(json.loads(path.read_text()))
        client.return_value.responses.parse.return_value = SimpleNamespace(output_parsed=extracted)
        review.side_effect = [
            QAResult(issues=[QAIssue(field="x", detail="Check source")]),
            QAResult(issues=[]),
        ]
        record, qa = extract_enquiry("A different fictional enquiry.", datetime.now(UTC))
        second_call = client.return_value.responses.parse.call_args_list[1].kwargs
        payload = json.loads(second_call["input"][1]["content"])
        self.assertIn("Check source", payload["reviewer_feedback"][0])
        self.assertEqual(
            payload["previous_extraction"]["understanding"]["applicant"], extracted.understanding.applicant
        )
        self.assertEqual(qa["status"], "checked")
        self.assertTrue(_is_claudes_record(record))
        self.assertEqual(second_call["input"][0]["content"], load_agent_prompt("extractor"))
        self.assertEqual(record.run.prompt_sha256, prompt_fingerprint(load_agent_prompt("extractor")))


if __name__ == "__main__":
    unittest.main()
