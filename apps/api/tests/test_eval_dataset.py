import unittest
from pathlib import Path

from clear_sky.evals.dataset import (
    CASE_ADAPTER,
    ArtifactRevisionCase,
    CsvArtifactCase,
    ExactTextCase,
    JsonSchemaCase,
    load_dataset,
    score,
)

BASELINE = Path(__file__).resolve().parents[3] / "evals" / "baseline-v1.jsonl"


class DatasetTests(unittest.TestCase):
    def test_baseline_scorers_accept_expected_replies(self) -> None:
        dataset = load_dataset(BASELINE)
        replies = {
            "known-arithmetic": "391",
            "known-capital": "Nairobi",
            "follow-required-words": "The colors are red, green, and blue.",
            "follow-up-code": "R7K2",
            "extract-order": '{"order_id":"A17","units":4,"paid":true}',
        }
        self.assertEqual(set(replies), {case.id for case in dataset.cases})
        for case in dataset.cases:
            with self.subTest(case=case.id):
                assert not isinstance(case, (ArtifactRevisionCase, CsvArtifactCase))
                self.assertTrue(score(case, replies[case.id]))
                self.assertFalse(score(case, "Unrelated reply."))

    def test_known_answer_rejects_a_contradiction(self) -> None:
        case = next(case for case in load_dataset(BASELINE).cases if case.id == "known-capital")
        assert isinstance(case, ExactTextCase)
        self.assertFalse(score(case, "Mombasa is the capital of Kenya, not Nairobi."))

    def test_structured_scorer_checks_json_and_expected_values(self) -> None:
        case = next(case for case in load_dataset(BASELINE).cases if case.id == "extract-order")
        assert isinstance(case, JsonSchemaCase)
        for reply in (
            '{"order_id":"A17","units":5,"paid":true}',
            '{"order_id":"A17","units":NaN,"paid":true}',
            '```json\n{"order_id":"A17","units":4,"paid":true}\n```',
        ):
            with self.subTest(reply=reply):
                self.assertFalse(score(case, reply))

    def test_structured_scorer_blocks_external_schema_retrieval(self) -> None:
        case = CASE_ADAPTER.validate_python(
            {
                "id": "external-reference",
                "tags": ["structured_output"],
                "messages": [{"role": "user", "content": "Reply with JSON."}],
                "scorer": "json_schema",
                "expected": {"$ref": "https://example.invalid/schema.json"},
            }
        )
        assert isinstance(case, JsonSchemaCase)
        self.assertFalse(score(case, "{}"))
