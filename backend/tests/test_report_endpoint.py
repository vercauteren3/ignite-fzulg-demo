"""Report checks stay available to the advisor without appearing in downloads."""
import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import app
from ai.report_writer import Activity, ReportWording
from ai.review import QAIssue, QAResult


class Record:
    provenance = SimpleNamespace(record_id='record-1')
    fields = [SimpleNamespace(field='project.approach', value='Test the sensor')]

    def field(self, name):
        return SimpleNamespace(value=None)


class ReportEndpointTests(unittest.TestCase):
    @patch.dict('os.environ', {'IGNITE_EXTRACTION_PROVIDER': 'openai'})
    @patch('app.review_and_revise')
    @patch('app.server.report_view')
    @patch('app.server.STORE')
    def test_quality_feedback_is_separate_from_downloadable_report(self, store, report_view, revise):
        record = Record()
        store.get_record.return_value = record
        store.add_report.return_value = SimpleNamespace(report_id='report-1', case_id='case-1')
        report_view.return_value = {
            'record_id': 'record-1', 'title': 'Sensor', 'held': False, 'amount': 100,
            'amount_eur': 100, 'html': '<h1>Sensor</h1><h2>1 Project summary</h2>Old'
                '<h2>4 Eligible costs and estimated tax credit</h2>€100'
                '<h2 class="doc-notes">Notes for the consultant</h2>Old notes',
            'markdown': '# Sensor\n\n## Estimated eligible costs\n\n€100\n\n## Check before submitting\n\nOld notes',
        }
        wording = ReportWording(title='Sensor', summary='Build a sensor.', uncertainty='The signal may be too weak.',
                                activities=[Activity(text='Test the sensor.', field='project.approach',
                                                     evidence='Test the sensor')])
        revise.return_value = (wording, QAResult(issues=[QAIssue(field='summary', detail='Check the signal')]))
        request = json.dumps({'record_id': 'record-1'}).encode()
        handler = object.__new__(app.Handler)
        handler.headers = {'Content-Length': str(len(request))}
        handler.rfile = io.BytesIO(request)
        handler.send_json = lambda status, data: setattr(handler, 'result', (status, data))
        handler.report_with_wording()
        status, response = handler.result
        self.assertEqual(status, 200)
        self.assertIn('Check the signal', response['quality_notes'][0])
        self.assertNotIn('Check the signal', response['html'])
        self.assertNotIn('AI-assisted', response['html'])
        self.assertNotIn('AI-assisted', response['markdown'])
        self.assertEqual(response['amount'], 100)


if __name__ == '__main__':
    unittest.main()
