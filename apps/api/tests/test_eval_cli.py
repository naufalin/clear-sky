import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DATABASE_URL = os.environ.get("TEST_EVAL_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "Set TEST_EVAL_DATABASE_URL for the PostgreSQL eval checks.")
class EvalCliTests(unittest.TestCase):
    def test_compares_the_same_cases_and_writes_both_reports(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dataset = root / "cases.jsonl"
            dataset.write_text("\n".join(json.dumps(record) for record in [
                {"dataset_version": "fixture-v1"},
                {
                    "id": "echo", "tags": ["known-answer"], "scorer": "exact_text",
                    "messages": [{"role": "user", "content": "Hello"}],
                    "expected": "You said: Hello",
                },
                {
                    "id": "shape", "tags": ["structured"], "scorer": "json_schema",
                    "messages": [{"role": "user", "content": "Reply with a JSON object."}],
                    "expected": {"type": "object"},
                },
            ]) + "\n", encoding="utf-8")

            output = root / "result"
            env = {
                **os.environ,
                "EVAL_DATABASE_URL": DATABASE_URL or "",
                "CLEAR_SKY_PROVIDER": "openai",
                "OPENAI_API_KEY": "",
            }
            command = [
                sys.executable, "-m", "clear_sky.evals", "--dataset", str(dataset),
                "--output", str(output), "--repeat", "2",
                "--candidate-system-prompt", "Be concise.",
            ]
            finished = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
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

            retry = subprocess.run(command, env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(retry.returncode, 2)
            self.assertIn("output directory", retry.stderr)
            self.assertEqual(json.loads((output / "results.json").read_text()), result)
