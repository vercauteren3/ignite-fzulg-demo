"""The report retains the engine's conditional consultant checks."""

import unittest

from report_presentation import present_report


class ReportPresentationTests(unittest.TestCase):
    def test_preserves_engine_notes_and_calculation_in_both_formats(self):
        notes = (
            '<h2 class="doc-notes">Notes for the consultant</h2>'
            "<h3>Ask the client</h3><table><tr><th>Item</th><th>What to ask</th></tr>"
            "<tr><td>Project period</td><td>Confirm the project end date.</td></tr></table>"
            "<h3>Check the estimate</h3><table><tr><td>Check linked companies.</td></tr>"
            "<tr><td>Check the 20% overhead allowance.</td></tr></table>"
        )
        view = {
            "html": "<h1>Project</h1><p>€71,750</p>" + notes,
            "markdown": "# Project\n\n€71,750\n\n## Where the facts come from\n\nInternal details",
            "amount": 71750,
        }
        result = present_report(view, None)
        self.assertEqual(result["html"], view["html"])
        self.assertEqual(result["amount"], 71750)
        for item in ("project end date", "linked companies", "20% overhead"):
            self.assertIn(item, result["html"])
            self.assertIn(item, result["markdown"])
        self.assertNotIn("Internal details", result["markdown"])

    def test_rejects_missing_notes_marker(self):
        with self.assertRaises(ValueError):
            present_report({"html": "<h1>Project</h1>", "markdown": "# Project"}, None)


if __name__ == "__main__":
    unittest.main()
