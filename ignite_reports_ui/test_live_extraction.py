"""Exercise extraction revision and compatibility with the engine's immutable record check."""
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import server  # Initializes the engine import path.
from fzulg_draft.extraction import ExtractedEnquiry
from fzulg_draft.intake import IntakeError, _is_claudes_record
from live_extraction import extract_enquiry
from live_qa import QAIssue, QAResult


class ExtractionRevisionTests(unittest.TestCase):
    @patch.dict(os.environ, {'IGNITE_EXTRACTION_PROVIDER': 'openai', 'OPENAI_API_KEY': 'test-only'})
    @patch('live_extraction.review_extraction')
    @patch('live_extraction.extract_sample', side_effect=IntakeError({'enquiry': 'not sample'}))
    @patch('openai.OpenAI')
    def test_revision_receives_prior_extraction_and_keeps_engine_record_valid(self, client, sample, review):
        path = Path(server.ENGINE) / 'fzulg_draft/samples/musterfeld_claude_answer.json'
        extracted = ExtractedEnquiry.model_validate(json.loads(path.read_text()))
        client.return_value.responses.parse.return_value = SimpleNamespace(output_parsed=extracted)
        review.side_effect = [QAResult(issues=[QAIssue(field='x', detail='Check source')]), QAResult(issues=[])]
        record, qa = extract_enquiry('A different fictional enquiry.', datetime.now(timezone.utc))
        second_call = client.return_value.responses.parse.call_args_list[1].kwargs
        payload = json.loads(second_call['input'][1]['content'])
        self.assertIn('Check source', payload['reviewer_feedback'][0])
        self.assertEqual(payload['previous_extraction']['understanding']['applicant'], extracted.understanding.applicant)
        self.assertEqual(qa['status'], 'checked')
        self.assertTrue(_is_claudes_record(record))


if __name__ == '__main__':
    unittest.main()
