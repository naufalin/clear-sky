import unittest
from uuid import uuid4

from clear_sky.artifact_tool import ArtifactReference, is_revision_request, named_revision_target


class ArtifactTargetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.sales = ArtifactReference(uuid4(), uuid4(), 1, "Sales dashboard")
        self.regional = ArtifactReference(uuid4(), uuid4(), 1, "Regional dashboard")
        self.calculator = ArtifactReference(uuid4(), uuid4(), 1, "Calculator")

    def test_explicit_title_takes_priority_over_a_shared_alias(self) -> None:
        self.assertEqual(
            named_revision_target(
                "Add a date filter to the dashboard named SALES DASHBOARD.",
                (self.sales, self.regional, self.calculator),
            ),
            self.sales,
        )
        self.assertIsNone(
            named_revision_target("Change the dashboard", (self.sales, self.regional))
        )

    def test_nested_title_matches_only_count_as_separate_mentions_when_named_separately(
        self,
    ) -> None:
        dashboard = ArtifactReference(uuid4(), uuid4(), 1, "Dashboard")
        self.assertEqual(
            named_revision_target("Add a filter to the Sales dashboard", (dashboard, self.sales)),
            self.sales,
        )
        self.assertIsNone(
            named_revision_target("Update Dashboard and Sales dashboard", (dashboard, self.sales))
        )

    def test_unique_alias_resolves_the_example_and_a_clarification_answer(self) -> None:
        artifacts = (self.sales, self.calculator)
        self.assertEqual(
            named_revision_target("Add a date filter to the dashboard", artifacts), self.sales
        )
        self.assertEqual(
            named_revision_target("The dashboard, please", artifacts, clarification=True),
            self.sales,
        )
        self.assertIsNone(
            named_revision_target(
                "What does the Sales dashboard show?", artifacts, clarification=True
            )
        )

    def test_only_recognized_edit_requests_trigger_revision_mode(self) -> None:
        self.assertTrue(is_revision_request("Could you please add a date filter?"))
        self.assertTrue(is_revision_request("Make it easier to read"))
        self.assertFalse(
            is_revision_request("Create a new artifact inspired by the Sales dashboard")
        )
        self.assertTrue(is_revision_request("Add a new date filter to the dashboard"))
        self.assertFalse(is_revision_request("Add another dashboard"))
        self.assertFalse(is_revision_request("What does the Sales dashboard show?"))
        self.assertFalse(is_revision_request("Add 2 and 3"))
        self.assertFalse(is_revision_request("Sort the numbers 3, 1, and 2"))
