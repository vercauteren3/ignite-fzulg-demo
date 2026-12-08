"""QA reviewers return feedback; only the writer is allowed to revise."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ai.review import QAIssue, QAResult, review_and_revise, review_extraction


class QATests(unittest.TestCase):
    def test_feedback_returns_to_writer_and_is_reviewed_again(self):
        calls = []

        def writer(feedback, previous):
            calls.append((feedback, previous))
            return "revised" if feedback else "first"

        def reviewer(draft):
            return (
                QAResult(issues=[QAIssue(field="summary", detail="Missing technical problem")])
                if draft == "first"
                else QAResult(issues=[])
            )

        value, result = review_and_revise(writer, reviewer)
        self.assertEqual(value, "revised")
        self.assertEqual(calls, [([], None), (["summary: Missing technical problem"], "first")])
        self.assertEqual(result.issues, [])

    def test_unresolved_feedback_is_returned_after_bounded_revisions(self):
        calls = []

        def writer(feedback, previous):
            calls.append(previous)
            return "draft"

        value, result = review_and_revise(
            writer, lambda draft: QAResult(issues=[QAIssue(field="x", detail="Check this")])
        )
        self.assertEqual(value, "draft")
        self.assertEqual(len(result.issues), 1)
        self.assertEqual(calls, [None, "draft", "draft"])

    def test_unavailable_review_is_not_reported_as_passed(self):
        def unavailable(draft):
            raise RuntimeError("service unavailable")

        value, review = review_and_revise(lambda feedback, previous: "draft", unavailable)
        self.assertEqual(value, "draft")
        self.assertIsNone(review)

    def test_writer_failure_keeps_first_draft_and_original_feedback(self):
        def writer(feedback, previous):
            if feedback:
                raise RuntimeError("writer unavailable")
            return "first draft"

        result, review = review_and_revise(
            writer, lambda draft: QAResult(issues=[QAIssue(field="x", detail="Check this")])
        )
        self.assertEqual(result, "first draft")
        self.assertEqual(review.issues[0].detail, "Check this")

    def test_followup_review_failure_retains_previously_reviewed_draft_and_feedback(self):
        def writer(feedback, previous):
            return "revised" if previous else "first"

        def reviewer(draft):
            if draft == "revised":
                raise RuntimeError("review unavailable")
            return QAResult(issues=[QAIssue(field="project", detail="Check this")])

        result, review = review_and_revise(writer, reviewer)
        self.assertEqual(result, "first")
        self.assertEqual(review.issues[0].detail, "Check this")

    @patch("ai.review.qa_call")
    def test_extraction_review_distinguishes_contractors_from_partners(self, call):
        review_extraction("a paid contractor", SimpleNamespace(model_dump=lambda **kw: {}))
        instructions = call.call_args.args[0]
        self.assertIn("not necessarily a project partner", instructions)
        self.assertIn("does not establish a partner or rule partners out", instructions)
        self.assertIn("Do not flag missing contact details", instructions)


if __name__ == "__main__":
    unittest.main()
