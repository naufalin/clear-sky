import asyncio
import json
import os
import unittest
from collections.abc import AsyncGenerator
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from httpx2 import AsyncClient, MockTransport, Request, Response
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from clear_sky.artifact_tool import CSV_RESULT_MARKER, HTML_TOOL_NAME
from clear_sky.conversations import Conversations
from clear_sky.csv_analysis import CSV_TOOL_NAME
from clear_sky.evals.dataset import Dataset, DatasetInfo, ExactTextCase, UserTurn, load_dataset
from clear_sky.evals.report import CodeRevision, make_report, summary_markdown
from clear_sky.evals.runner import EvalConfiguration, SpendBudget, run_case, run_dataset
from clear_sky.generation import (
    DeterministicProvider,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    GenerationToolCall,
    GenerationToolStarted,
)
from clear_sky.openai_provider import MAX_OUTPUT_TOKENS, OpenAIProvider
from clear_sky.pricing import standard_cost_ceiling
from tests.test_eval_cli import CSV_DATASET
from tests.test_openai_provider import MODEL, ResponsesWire, completion

DATABASE_URL = os.environ.get("TEST_EVAL_DATABASE_URL")


def cases(*prompts: str) -> Dataset:
    return Dataset(
        DatasetInfo(
            version="fixture", filename="fixture.jsonl", sha256="test", case_count=len(prompts)
        ),
        tuple(
            ExactTextCase(
                id=prompt,
                scorer="exact_text",
                expected="Final reply",
                tags=("fixture",),
                messages=(UserTurn(role="user", content=prompt),),
            )
            for prompt in prompts
        ),
    )


def configurations(baseline: str, candidate: str) -> tuple[EvalConfiguration, EvalConfiguration]:
    return (
        EvalConfiguration(name="baseline", model=baseline, system_prompt="Baseline prompt"),
        EvalConfiguration(name="candidate", model=candidate, system_prompt="Candidate prompt"),
    )


class OutcomeProvider(DeterministicProvider):
    def __init__(self) -> None:
        self.active = 0
        self.peak = 0

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        self.active += 1
        self.peak = max(self.active, self.peak)
        try:
            await asyncio.sleep(0.05)
            prompt = request.messages[-1].content
            if prompt == "provider error":
                raise RuntimeError("Fixture provider error")
            if prompt == "missing reply":
                yield GenerationDelta("Partial reply")
                return
            if prompt == "empty reply":
                yield GenerationFinished(text="")
                return
            yield GenerationFinished(
                text="Final reply" if request.system_prompt == "Candidate prompt" else "Wrong reply"
            )
        finally:
            self.active -= 1


class ClarificationErrorProvider(DeterministicProvider):
    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        if request.messages[-1].content == "Add a date filter":
            raise RuntimeError("Fixture provider error")
        async for event in super().stream(request):
            yield event


@unittest.skipUnless(DATABASE_URL, "Set TEST_EVAL_DATABASE_URL for the PostgreSQL eval checks.")
class EvalRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        assert DATABASE_URL is not None
        self.engine: AsyncEngine = create_async_engine(DATABASE_URL, hide_parameters=True)
        self.addAsyncCleanup(self.engine.dispose)

    async def test_counts_provider_errors_and_missing_replies_in_paired_quality(self) -> None:
        provider = OutcomeProvider()
        agent = Conversations(async_sessionmaker(self.engine, expire_on_commit=False), provider)
        dataset = cases("successful check", "provider error", "missing reply", "empty reply")
        pair = configurations(*provider.models)
        attempts = await run_dataset(agent, dataset, pair, repetitions=1, concurrency=2)
        report = make_report(
            dataset,
            CodeRevision(revision=None, dirty=None),
            provider.name,
            pair,
            attempts,
            repetitions=1,
            concurrency=2,
            budget=None,
        )
        self.assertEqual(provider.peak, 2)
        self.assertEqual(provider.active, 0)
        self.assertEqual(report.comparison.paired_attempts, 4)
        self.assertAlmostEqual(report.comparison.quality_delta_pp or 0, 25)
        self.assertEqual(report.summaries["baseline"].provider_errors, 1)
        self.assertEqual(report.summaries["candidate"].missing_responses, 2)
        self.assertIsNone(report.summaries["candidate"].total_tokens)
        self.assertIsNone(report.summaries["candidate"].cost_usd)
        self.assertEqual(report.summaries["candidate"].cost_covered_runs, 0)
        self.assertEqual(len({attempt.conversation_id for attempt in attempts}), 8)

    async def test_reports_artifact_checks_that_a_provider_error_prevented(self) -> None:
        dataset = load_dataset(
            Path(__file__).resolve().parents[3] / "evals" / "artifact-revision-v1.jsonl"
        )
        provider = ClarificationErrorProvider()
        agent = Conversations(async_sessionmaker(self.engine, expire_on_commit=False), provider)
        pair = configurations(*provider.models)
        attempts = await run_dataset(agent, dataset, pair, repetitions=1, concurrency=2)
        report = make_report(
            dataset,
            CodeRevision(revision=None, dirty=None),
            provider.name,
            pair,
            attempts,
            repetitions=1,
            concurrency=2,
            budget=None,
        )
        summary = summary_markdown(report)
        self.assertIn("| Created dashboard | Pass | Pass |", summary)
        self.assertIn("| Added one dashboard version | Not run | Not run |", summary)
        for attempt in report.model_dump(mode="json")["attempts"]:
            self.assertEqual(attempt["outcome"], "provider_error")
            self.assertIsNone(attempt["artifact_result"]["checks"]["read_original_versions"])

    async def test_reserves_spend_before_any_generation_and_counts_the_same_input(self) -> None:
        counted = []
        generated = []

        async def respond(request: Request) -> Response:
            payload = json.loads(request.content)
            if request.url.path.endswith("/input_tokens"):
                counted.append(payload)
                await asyncio.sleep(0.04)
                return Response(200, json={"object": "response.input_tokens", "input_tokens": 100})
            generated.append(payload)
            return Response(
                200,
                stream=ResponsesWire(
                    [
                        {
                            "type": "response.completed",
                            "sequence_number": 0,
                            "response": completion(),
                        }
                    ]
                ),
                headers={"Content-Type": "text/event-stream"},
            )

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http, max_retries=0) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            agent = Conversations(async_sessionmaker(self.engine, expire_on_commit=False), provider)
            budget = SpendBudget(provider, Decimal("0.018507"))
            dataset = cases("quoted request")
            pair = configurations(MODEL, MODEL)
            attempts = await run_dataset(
                agent, dataset, pair, repetitions=1, concurrency=2, budget=budget
            )

        self.assertEqual(len(counted), 2)
        self.assertEqual(len(generated), 1)
        actual = generated[0]
        self.assertEqual(actual["max_output_tokens"], 4096)
        self.assertEqual(actual["service_tier"], "default")
        quoted = next(item for item in counted if item["instructions"] == actual["instructions"])
        self.assertEqual(quoted, {key: actual[key] for key in quoted})
        self.assertEqual(budget.reserved, budget.cap)
        self.assertCountEqual(
            [attempt.outcome for attempt in attempts], ["passed", "budget_skipped"]
        )
        skipped = next(attempt for attempt in attempts if attempt.outcome == "budget_skipped")
        self.assertEqual(skipped.runs, [])
        self.assertIsNone(skipped.conversation_id)
        report = make_report(
            dataset,
            CodeRevision(revision=None, dirty=None),
            provider.name,
            pair,
            attempts,
            repetitions=1,
            concurrency=2,
            budget=budget,
        )
        self.assertEqual(report.comparison.paired_attempts, 0)
        self.assertIsNone(report.comparison.quality_delta_pp)
        self.assertEqual(sum(summary.cost_covered_runs for summary in report.summaries.values()), 1)

    async def test_token_count_error_blocks_generation_and_leaves_no_model_run(self) -> None:
        paths = []

        def respond(request: Request) -> Response:
            paths.append(request.url.path)
            return Response(500, json={"error": {"message": "Test error"}})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http, max_retries=0) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            agent = Conversations(async_sessionmaker(self.engine, expire_on_commit=False), provider)
            budget = SpendBudget(provider, Decimal("0.25"))
            attempts = await run_dataset(
                agent,
                cases("unavailable count"),
                configurations(MODEL, MODEL),
                repetitions=1,
                concurrency=2,
                budget=budget,
            )

        self.assertEqual(paths, ["/v1/responses/input_tokens"] * 2)
        self.assertEqual(budget.reserved, Decimal(0))
        self.assertFalse(agent.active)
        for attempt in attempts:
            self.assertEqual(attempt.outcome, "provider_error")
            self.assertEqual(attempt.detail, "Input token count failed.")
            self.assertIsNone(attempt.conversation_id)
            self.assertEqual(attempt.runs, [])

    async def test_reserves_the_actual_csv_continuation_before_generation(self) -> None:
        case = load_dataset(CSV_DATASET).cases[0]
        first_allowance = standard_cost_ceiling(MODEL, 100, MAX_OUTPUT_TOKENS)
        second_allowance = standard_cost_ceiling(MODEL, 1000, MAX_OUTPUT_TOKENS)

        for allow_continuation in (False, True):
            with self.subTest(allow_continuation=allow_continuation):
                requests: list[tuple[str, dict[str, Any]]] = []

                def respond(
                    request: Request, request_log: list[tuple[str, dict[str, Any]]] = requests
                ) -> Response:
                    payload = json.loads(request.content)
                    action = payload["tool_choice"]["name"]
                    if request.url.path.endswith("/input_tokens"):
                        request_log.append(("count", payload))
                        count = 100 if action == CSV_TOOL_NAME else 1000
                        return Response(
                            200, json={"object": "response.input_tokens", "input_tokens": count}
                        )
                    request_log.append(("generate", payload))
                    args = (
                        {"code": "print('{\"row_count\":3}')", "result_use": "artifact"}
                        if action == CSV_TOOL_NAME
                        else {
                            "title": "CSV count",
                            "html": f"<html><body>{CSV_RESULT_MARKER}<script>document.getElementById('csv-result')</script></body></html>",
                        }
                    )
                    output = [
                        {
                            "type": "function_call",
                            "id": "fc_" + action,
                            "call_id": "call_" + action,
                            "name": action,
                            "arguments": json.dumps(args),
                            "status": "completed",
                        }
                    ]
                    return Response(
                        200,
                        headers={"Content-Type": "text/event-stream"},
                        stream=ResponsesWire(
                            [
                                {
                                    "type": "response.completed",
                                    "sequence_number": 0,
                                    "response": completion(output=output),
                                }
                            ]
                        ),
                    )

                cap = (
                    first_allowance
                    + second_allowance
                    - (Decimal(0) if allow_continuation else Decimal("0.000001"))
                )
                with patch(
                    "clear_sky.openai_provider.analyze_csv",
                    new=AsyncMock(return_value='{"row_count":3}'),
                ):
                    async with (
                        AsyncClient(transport=MockTransport(respond)) as http,
                        AsyncOpenAI(api_key="test-key", http_client=http, max_retries=0) as client,
                    ):
                        provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
                        agent = Conversations(
                            async_sessionmaker(self.engine, expire_on_commit=False), provider
                        )
                        budget = SpendBudget(provider, cap)
                        attempt = await run_case(
                            agent, case, configurations(MODEL, MODEL)[0], 1, budget
                        )

                self.assertEqual(
                    [kind for kind, _ in requests],
                    ["count", "generate", "count", "generate"]
                    if allow_continuation
                    else ["count", "generate", "count"],
                )
                quote = requests[2][1]
                self.assertEqual(quote["tool_choice"]["name"], HTML_TOOL_NAME)
                self.assertEqual(json.loads(quote["input"][-1]["output"]), {"row_count": 3})
                assert attempt.csv_artifact_result is not None and attempt.runs[0].usage is not None
                self.assertEqual(len(attempt.runs), 1)
                self.assertFalse(attempt.runs[0].usage.partial)
                if allow_continuation:
                    self.assertEqual(quote, {key: requests[-1][1][key] for key in quote})
                    self.assertEqual(budget.reserved, first_allowance + second_allowance)
                    self.assertEqual(attempt.outcome, "passed")
                    self.assertEqual(attempt.runs[0].usage.total_tokens, 240)
                else:
                    self.assertEqual(budget.reserved, first_allowance)
                    self.assertEqual(attempt.outcome, "budget_skipped")
                    self.assertIsNone(attempt.csv_artifact_result.artifact)
                    self.assertEqual(attempt.runs[0].usage.total_tokens, 120)

    async def test_rejects_expected_data_inside_an_inert_template(self) -> None:
        class InertArtifactProvider(DeterministicProvider):
            async def stream(
                self, request: GenerationRequest
            ) -> AsyncGenerator[GenerationEvent, None]:
                yield GenerationToolStarted("analyze_csv")
                yield GenerationToolStarted("create")
                html = '<template><script type="application/json" id="csv-result">{"row_count":3}</script></template>'
                call = GenerationToolCall(
                    HTML_TOOL_NAME, json.dumps({"title": "CSV count", "html": html})
                )
                yield GenerationFinished(text=None, tool_calls=(call,))

        provider = InertArtifactProvider()
        agent = Conversations(async_sessionmaker(self.engine, expire_on_commit=False), provider)
        attempt = await run_case(
            agent,
            load_dataset(CSV_DATASET).cases[0],
            configurations(*provider.models)[0],
            1,
            None,
        )
        self.assertEqual(attempt.outcome, "failed_check")
        assert attempt.csv_artifact_result is not None
        self.assertTrue(attempt.csv_artifact_result.checks.saved_one_artifact_on_the_reply)
        self.assertFalse(attempt.csv_artifact_result.checks.computed_data_matches)
