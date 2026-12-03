import asyncio
import os
import unittest
from collections.abc import AsyncGenerator
from contextlib import aclosing
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.csv_analysis import CsvAnalysisDetails, CsvAnalysisError, CsvAttachment, CsvProgram
from clear_sky.generation import (
    DeterministicProvider,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    RunCost,
    RunStep,
    RunStepKind,
    TokenUsage,
)
from clear_sky.schemas import RetryRun, RunFinished, SendMessage

DATABASE_URL = os.environ.get("TEST_EVAL_DATABASE_URL")
PROGRAM = CsvProgram(code="print('{\"row_count\":3}')")


class WaitingProvider(DeterministicProvider):
    def __init__(self, paused_step: RunStepKind) -> None:
        self.waiting = asyncio.Event()
        self.paused_step = paused_step

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        async with request.measure_step("model_request") as step:
            step.usage = TokenUsage(input_tokens=100, output_tokens=20, total_tokens=120)
            step.cost = RunCost(usd=Decimal("0.00015"), kind="estimated")
        if self.paused_step == "html_request":
            async with request.measure_step("python_execution", program=PROGRAM) as step:
                step.result_json = '{"row_count":3}'
        running_program = PROGRAM if self.paused_step == "python_execution" else None
        async with request.measure_step(self.paused_step, program=running_program):
            self.waiting.set()
            await asyncio.Event().wait()
        async for event in super().stream(request):
            yield event


@unittest.skipUnless(DATABASE_URL, "Set TEST_EVAL_DATABASE_URL for the PostgreSQL run checks.")
class RunStepTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_retry_keeps_the_csv_requirement_and_rejects_a_duplicate(self) -> None:
        assert DATABASE_URL is not None
        engine = create_async_engine(DATABASE_URL, hide_parameters=True)
        self.addAsyncCleanup(engine.dispose)
        agent = Conversations(
            async_sessionmaker(engine, expire_on_commit=False), DeterministicProvider()
        )
        initial = await agent.begin(
            SendMessage(
                content="Create an interactive sales dashboard",
                csv_attachment=CsvAttachment(filename="sales.csv", content="amount\n14\n20\n"),
            )
        )

        async def finish_attempt(turn: ActiveTurn) -> RunFinished:
            try:
                async with aclosing(agent.stream(turn)) as events:
                    async for event in events:
                        if isinstance(event, RunFinished):
                            return event
            finally:
                await agent.cleanup(turn)
            raise AssertionError("The run did not finish.")

        with patch(
            "clear_sky.generation.analyze_csv",
            new=AsyncMock(
                side_effect=[
                    CsvAnalysisError("Python failed."),
                    '{"row_count":2}',
                ]
            ),
        ) as analyze:
            failed = await finish_attempt(initial)
            self.assertEqual(failed.type, "failed")
            first, second = await asyncio.gather(
                agent.retry(failed.run_id, RetryRun()),
                agent.retry(failed.run_id, RetryRun()),
                return_exceptions=True,
            )
            attempts = [attempt for attempt in (first, second) if isinstance(attempt, ActiveTurn)]
            errors = [error for error in (first, second) if isinstance(error, HTTPException)]
            (attempt,) = attempts
            self.assertEqual([error.status_code for error in errors], [409])
            finished = await finish_attempt(attempt)
            self.assertEqual(analyze.await_count, 2)

        self.assertEqual(finished.type, "completed")
        self.assertEqual(
            [step.kind for step in finished.run.steps], ["model_request", "python_execution"]
        )
        assert finished.message is not None
        self.assertEqual(finished.message.content, "CSV data rows: 2.")

    async def test_finalization_saves_analysis_after_a_failed_step_write(self) -> None:
        class ResultProvider(DeterministicProvider):
            async def stream(
                self, request: GenerationRequest
            ) -> AsyncGenerator[GenerationEvent, None]:
                async with request.measure_step("python_execution", program=PROGRAM) as step:
                    step.result_json = '{"row_count":3}'
                yield GenerationFinished(text="Counted")

        class FailingStepWrite(Conversations):
            async def record_step(
                self, turn: ActiveTurn, step: RunStep, analysis: CsvAnalysisDetails | None
            ) -> None:
                if analysis and analysis.result_json:
                    failed_write = AsyncMock(side_effect=RuntimeError("Step write failed"))
                    with patch.object(AsyncSession, "execute", failed_write):
                        await super().record_step(turn, step, analysis)
                else:
                    await super().record_step(turn, step, analysis)

        assert DATABASE_URL is not None
        engine = create_async_engine(DATABASE_URL, hide_parameters=True)
        self.addAsyncCleanup(engine.dispose)
        agent = FailingStepWrite(
            async_sessionmaker(engine, expire_on_commit=False), ResultProvider()
        )
        turn = await agent.begin(SendMessage(content="Save the result"))
        try:
            async with aclosing(agent.stream(turn)) as events:
                async for _ in events:
                    pass
        finally:
            await agent.cleanup(turn)
        saved = await agent.read_run(turn.started.run_id)
        self.assertEqual(saved.status, "failed")
        self.assertEqual(saved.steps[-1].status, "completed")
        self.assertEqual(
            saved.csv_analysis, CsvAnalysisDetails(code=PROGRAM.code, result_json='{"row_count":3}')
        )

    async def test_stop_and_restart_keep_already_saved_steps(self) -> None:
        assert DATABASE_URL is not None
        engine = create_async_engine(DATABASE_URL, hide_parameters=True)
        self.addAsyncCleanup(engine.dispose)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        for outcome in ("cancelled", "interrupted"):
            with self.subTest(outcome=outcome):
                provider = WaitingProvider(
                    "python_execution" if outcome == "cancelled" else "html_request"
                )
                agent = Conversations(sessions, provider)
                turn = await agent.begin(SendMessage(content="Test run steps"))

                async def collect(agent: Conversations, turn: ActiveTurn) -> RunFinished:
                    async with aclosing(agent.stream(turn)) as events:
                        async for event in events:
                            if isinstance(event, RunFinished):
                                return event
                    raise AssertionError("The run did not finish.")

                task = asyncio.create_task(collect(agent, turn))
                try:
                    await asyncio.wait_for(provider.waiting.wait(), 5)
                    progress = await agent.read_run(turn.started.run_id)
                    self.assertEqual(progress.steps[-1].status, "running")
                    self.assertTrue(all(step.status == "completed" for step in progress.steps[:-1]))
                    self.assertIsNone(progress.steps[-1].duration_ms)
                    if outcome == "interrupted":
                        await Conversations(sessions, provider).interrupt_previous_runs()
                finally:
                    agent.stop(turn.started.run_id)
                    terminal = await asyncio.wait_for(task, 5)
                    await agent.cleanup(turn)

                saved = await agent.read_run(turn.started.run_id)
                self.assertEqual(terminal.type, outcome)
                self.assertEqual(saved.steps[-1].status, outcome)
                self.assertEqual(saved.steps[:-1], progress.steps[:-1])
                assert saved.csv_analysis is not None
                self.assertEqual(saved.csv_analysis.code, PROGRAM.code)
                self.assertEqual(
                    saved.csv_analysis.result_json,
                    '{"row_count":3}' if outcome == "interrupted" else None,
                )
                self.assertEqual(saved.csv_analysis, progress.csv_analysis)
                self.assertNotIn("csv_analysis", terminal.run.model_dump())
                assert saved.usage is not None and saved.cost is not None
                self.assertEqual(saved.usage.total_tokens, 120)
                self.assertEqual(saved.cost.usd, Decimal("0.00015"))
                self.assertEqual(saved.usage.partial, outcome == "interrupted")
                self.assertEqual(saved.cost.partial, outcome == "interrupted")
                if outcome == "interrupted":
                    self.assertIsNone(saved.steps[-1].duration_ms)
                else:
                    self.assertIsNotNone(saved.steps[-1].duration_ms)
