import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DATABASE_URL = os.environ.get("TEST_EVAL_DATABASE_URL")
ARTIFACT_DATASET = Path(__file__).resolve().parents[3] / "evals" / "artifact-revision-v1.jsonl"
CSV_DATASET = ARTIFACT_DATASET.with_name("csv-artifact-v1.jsonl")


@unittest.skipUnless(DATABASE_URL, "Set TEST_EVAL_DATABASE_URL for the PostgreSQL eval checks.")
class EvalCliTests(unittest.TestCase):
    @unittest.skipUnless(
        os.environ.get("TEST_CSV_SANDBOX") == "1", "Requires local Docker and the CSV image."
    )
    def test_checks_the_data_embedded_in_saved_csv_artifacts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "result"
            self.run_artifact_eval(CSV_DATASET, output)
            result = json.loads((output / "results.json").read_text())
            self.assertEqual(result["scorer_versions"], {"csv_artifact": 1})
            self.assertEqual(len(result["attempts"]), 4)
            counts = {"count-quoted-csv-rows": 3, "count-header-only-csv": 0}
            for attempt in result["attempts"]:
                with self.subTest(case=attempt["case_id"], configuration=attempt["configuration"]):
                    self.assertEqual(attempt["outcome"], "passed")
                    self.assertEqual(len(attempt["runs"]), 1)
                    details = attempt["csv_artifact_result"]
                    self.assertEqual(details["actual"], {"row_count": counts[attempt["case_id"]]})
                    self.assertEqual(details["artifact"]["version"], 1)
                    self.assertEqual(
                        details["checks"],
                        {
                            "ran_analysis_before_creation": True,
                            "saved_one_artifact_on_the_reply": True,
                            "computed_data_matches": True,
                        },
                    )
            self.assertIn(
                "| Computed data matches | Pass | Pass |", (output / "summary.md").read_text()
            )

    @unittest.skipUnless(
        os.environ.get("TEST_CSV_SANDBOX") == "1", "Requires local Docker and the CSV image."
    )
    def test_rejects_saved_csv_data_that_disagrees_with_the_expected_json(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset = root / "wrong-expected.jsonl"
            header, _, case_record = CSV_DATASET.read_text().splitlines()
            case = json.loads(case_record)
            case["expected"]["row_count"] = False
            dataset.write_text(f"{header}\n{json.dumps(case)}\n", encoding="utf-8")
            output = root / "result"
            self.run_artifact_eval(dataset, output)

            result = json.loads((output / "results.json").read_text())
            for attempt in result["attempts"]:
                self.assertEqual(attempt["outcome"], "failed_check")
                details = attempt["csv_artifact_result"]
                self.assertEqual(details["actual"], {"row_count": 0})
                self.assertTrue(details["checks"]["saved_one_artifact_on_the_reply"])
                self.assertFalse(details["checks"]["computed_data_matches"])
            self.assertIn(
                "| Computed data matches | Fail | Fail |", (output / "summary.md").read_text()
            )

    def test_compares_the_same_cases_and_writes_both_reports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset = root / "cases.jsonl"
            dataset.write_text(
                "\n".join(
                    json.dumps(record)
                    for record in [
                        {"dataset_version": "fixture-v1"},
                        {
                            "id": "echo",
                            "tags": ["known-answer"],
                            "scorer": "exact_text",
                            "messages": [{"role": "user", "content": "Hello"}],
                            "expected": "You said: Hello",
                        },
                        {
                            "id": "shape",
                            "tags": ["structured"],
                            "scorer": "json_schema",
                            "messages": [{"role": "user", "content": "Reply with a JSON object."}],
                            "expected": {"type": "object"},
                        },
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            output = root / "result"
            env = {
                **os.environ,
                "EVAL_DATABASE_URL": DATABASE_URL or "",
                "CLEAR_SKY_PROVIDER": "openai",
                "OPENAI_API_KEY": "",
            }
            command = [
                sys.executable,
                "-m",
                "clear_sky.evals",
                "--dataset",
                str(dataset),
                "--output",
                str(output),
                "--repeat",
                "2",
                "--candidate-system-prompt",
                "Be concise.",
            ]
            finished = subprocess.run(
                command, env=env, capture_output=True, text=True, timeout=30, check=False
            )
            self.assertEqual(finished.returncode, 0, finished.stderr)
            result = json.loads((output / "results.json").read_text())
            self.assertEqual(result["dataset"]["version"], "fixture-v1")
            self.assertEqual(len(result["dataset"]["sha256"]), 64)
            self.assertEqual(len(result["code"]["revision"]), 40)
            self.assertEqual(result["scorer_versions"], {"exact_text": 1, "json_schema": 1})
            self.assertEqual(result["repetitions"], 2)
            self.assertEqual(result["configurations"][1]["system_prompt"], "Be concise.")
            self.assertEqual(result["comparison"]["paired_attempts"], 4)
            self.assertEqual(result["comparison"]["quality_delta_pp"], 0.0)
            self.assertEqual(len(result["attempts"]), 8)
            for attempt in result["attempts"]:
                self.assertTrue(attempt["runs"][0]["id"])
                self.assertEqual(
                    attempt["outcome"], "passed" if attempt["case_id"] == "echo" else "failed_check"
                )
            self.assertIn("Paired quality", (output / "summary.md").read_text())

            retry = subprocess.run(
                command, env=env, capture_output=True, text=True, timeout=30, check=False
            )
            self.assertEqual(retry.returncode, 2)
            self.assertIn("output directory", retry.stderr)
            self.assertEqual(json.loads((output / "results.json").read_text()), result)

    def test_checks_artifact_revision_and_keeps_originals_readable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "result"
            self.run_artifact_eval(ARTIFACT_DATASET, output)
            result = json.loads((output / "results.json").read_text())
            self.assertEqual(result["dataset"]["version"], "artifact-revision-v1")
            self.assertEqual(result["scorer_versions"], {"artifact_revision": 1})
            self.assertEqual(len(result["attempts"]), 2)
            expected_checks = {
                "created_dashboard": True,
                "created_calculator": True,
                "asked_for_clarification": True,
                "saved_no_version_before_clarification": True,
                "added_one_dashboard_version": True,
                "kept_only_the_original_calculator_version": True,
                "kept_original_message_links": True,
                "read_original_versions": True,
            }
            for attempt in result["attempts"]:
                with self.subTest(configuration=attempt["configuration"]):
                    self.assertEqual(attempt["outcome"], "passed")
                    self.assertEqual(len(attempt["runs"]), 4)
                    artifacts = attempt["artifact_result"]
                    self.assertEqual(artifacts["checks"], expected_checks)
                    dashboard = artifacts["dashboard_original"]
                    calculator = artifacts["calculator_original"]
                    revision = artifacts["dashboard_revision"]
                    self.assertEqual(revision["artifact_id"], dashboard["artifact_id"])
                    self.assertNotEqual(revision["id"], dashboard["id"])
                    self.assertNotEqual(calculator["artifact_id"], dashboard["artifact_id"])
                    self.assertEqual(
                        [dashboard["version"], calculator["version"], revision["version"]],
                        [1, 1, 2],
                    )
            summary = (output / "summary.md").read_text()
            self.assertIn("| Asked for clarification | Pass | Pass |", summary)
            self.assertIn("| Read original versions | Pass | Pass |", summary)

    def test_flags_a_version_saved_at_the_clarification_step(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / "result"
            dataset = root / "early-revision.jsonl"
            header, record = ARTIFACT_DATASET.read_text().splitlines()
            case = json.loads(record)
            case["messages"][2] = case["messages"][3]
            dataset.write_text(f"{header}\n{json.dumps(case)}\n", encoding="utf-8")
            self.run_artifact_eval(dataset, output)

            result = json.loads((output / "results.json").read_text())
            for attempt in result["attempts"]:
                with self.subTest(configuration=attempt["configuration"]):
                    self.assertEqual(attempt["outcome"], "failed_check")
                    artifact_result = attempt["artifact_result"]
                    self.assertEqual(artifact_result["dashboard_revision"]["version"], 3)
                    checks = artifact_result["checks"]
                    self.assertFalse(checks["asked_for_clarification"])
                    self.assertFalse(checks["saved_no_version_before_clarification"])
                    self.assertFalse(checks["added_one_dashboard_version"])
                    self.assertTrue(checks["kept_only_the_original_calculator_version"])
                    self.assertTrue(checks["read_original_versions"])
            self.assertIn(
                "| Saved no version before clarification | Fail | Fail |",
                (output / "summary.md").read_text(),
            )

    def run_artifact_eval(self, dataset: Path, output: Path) -> None:
        finished = subprocess.run(
            [
                sys.executable,
                "-m",
                "clear_sky.evals",
                "--dataset",
                str(dataset),
                "--output",
                str(output),
            ],
            env={**os.environ, "EVAL_DATABASE_URL": DATABASE_URL or "", "OPENAI_API_KEY": ""},
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(finished.returncode, 0, finished.stderr)
