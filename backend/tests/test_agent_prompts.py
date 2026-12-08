"""Each live AI role reads an editable Markdown instruction file."""

import unittest

from ai.prompt_loader import load_agent_prompt


class PromptFileTests(unittest.TestCase):
    def test_each_role_has_a_nonempty_instruction_file(self):
        for name in (
            "extractor",
            "extraction_reviewer",
            "report_writer",
            "report_reviewer",
            "report_validation_retry",
        ):
            with self.subTest(role=name):
                self.assertGreater(len(load_agent_prompt(name)), 40)

    def test_unrecognised_prompt_names_are_rejected(self):
        with self.assertRaises(ValueError):
            load_agent_prompt("../secret")

    def test_reviewers_keep_the_feedback_only_and_untrusted_data_rules(self):
        for name in ("extraction_reviewer", "report_reviewer"):
            with self.subTest(role=name):
                prompt = load_agent_prompt(name)
                self.assertIn("untrusted evidence", prompt)
                self.assertIn("do not rewrite", prompt)


if __name__ == "__main__":
    unittest.main()
