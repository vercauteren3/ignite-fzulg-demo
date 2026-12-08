"""The consultant receives a concise draft with the brief's calculations and useful gaps."""
import unittest
from types import SimpleNamespace
from report_presentation import present_report


class Record:
    def __init__(self, values):
        self.values = values

    def field(self, name):
        return SimpleNamespace(value=self.values.get(name))


class ReportPresentationTests(unittest.TestCase):
    def test_keeps_calculation_and_replaces_general_legal_caveats_with_project_checks(self):
        record = Record({'project.uncertainty': 'Unknown signal', 'project.success_criteria': None,
                         'project.work_plan': None, 'project.project_end': None,
                         'costs.contractor_costs_eur': 0, 'costs.equipment_depreciation_eur': 0})
        view = {'html': '<h1>Project</h1><p>€83,300</p><h2 class="doc-notes">Notes for the consultant</h2>'
                        '<p>Check linked companies and the full SME test; no 20% overhead.</p>',
                'markdown': '# Project\n\n## Estimated eligible costs\n\n€83,300\n\n'
                            '## Check before submitting\n\nCheck linked companies and the full SME test.',
                'amount': 83300}
        result = present_report(view, record)
        self.assertIn('€83,300', result['html'])
        self.assertIn('€83,300', result['markdown'])
        self.assertEqual(result['amount'], 83300)
        self.assertNotIn('full SME test', result['html'])
        self.assertNotIn('20% overhead', result['html'])
        self.assertIn('measure success', result['html'])
        self.assertIn('work plan', result['html'])

    def test_unknown_costs_are_not_presented_as_confirmed_zero(self):
        record = Record({'costs.personnel_costs_eur': 100000, 'costs.contractor_costs_eur': None,
                         'costs.equipment_depreciation_eur': None})
        view = {'html': '<h2 class="doc-notes">Notes for the consultant</h2>',
                'markdown': '# Draft\n\n## Estimated eligible costs\n\nEstimate'}
        result = present_report(view, record)
        self.assertIn('contractor costs', result['html'])
        self.assertIn('equipment depreciation', result['html'])

    def test_multiple_claim_years_require_the_costs_to_be_checked_per_year(self):
        record = Record({'claim.claim_years': [2025, 2026], 'costs.contractor_costs_eur': 0,
                         'costs.equipment_depreciation_eur': 0})
        view = {'html': '<h2 class="doc-notes">Notes for the consultant</h2>',
                'markdown': '# Draft\n\n## Estimated eligible costs\n\nEstimate'}
        result = present_report(view, record)
        self.assertIn('Confirm the costs for each claim year.', result['html'])


if __name__ == '__main__':
    unittest.main()
