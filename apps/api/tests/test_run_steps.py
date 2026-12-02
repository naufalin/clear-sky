import asyncio
import os
import unittest
from collections.abc import AsyncGenerator
from contextlib import aclosing
from decimal import Decimal

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.conversations import Conversations
from clear_sky.generation import DeterministicProvider, GenerationEvent, GenerationRequest, RunCost, RunStepKind, TokenUsage
from clear_sky.schemas import RunFinished, SendMessage

DATABASE_URL = os.environ.get("TEST_EVAL_DATABASE_URL")


class WaitingProvider(DeterministicProvider):
    def __init__(self, paused_step: RunStepKind) -> None:
        self.waiting = asyncio.Event()
        self.paused_step = paused_step

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        async with request.measure_step("model_request") as step:
            step.usage = TokenUsage(input_tokens=100, output_tokens=20, total_tokens=120)
            step.cost = RunCost(usd=Decimal("0.00015"), kind="estimated")
        if self.paused_step == "html_request":
            async with request.measure_step("python_execution"):
                pass
        async with request.measure_step(self.paused_step):
            self.waiting.set()
            await asyncio.Event().wait()
        async for event in super().stream(request):
            yield event


@unittest.skipUnless(DATABASE_URL, "Set TEST_EVAL_DATABASE_URL for the PostgreSQL run checks.")
class RunStepTests(unittest.IsolatedAsyncioTestCase):
    async def test_stop_and_restart_keep_already_saved_steps(self) -> None:
        assert DATABASE_URL is not None
        engine = create_async_engine(DATABASE_URL, hide_parameters=True)
        self.addAsyncCleanup(engine.dispose)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        for outcome in ("cancelled", "interrupted"):
            with self.subTest(outcome=outcome):
                provider = WaitingProvider("python_execution" if outcome == "cancelled" else "html_request")
                agent = Conversations(sessions, provider)
                turn = await agent.begin(SendMessage(content="Test run steps"))

                async def collect() -> RunFinished:
                    async with aclosing(agent.stream(turn)) as events:
                        async for event in events:
                            if isinstance(event, RunFinished):
                                return event
                    raise AssertionError("The run did not finish.")

                task = asyncio.create_task(collect())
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
                assert saved.usage is not None and saved.cost is not None
                self.assertEqual(saved.usage.total_tokens, 120)
                self.assertEqual(saved.cost.usd, Decimal("0.00015"))
                self.assertEqual(saved.usage.partial, outcome == "interrupted")
                self.assertEqual(saved.cost.partial, outcome == "interrupted")
                if outcome == "interrupted":
                    self.assertIsNone(saved.steps[-1].duration_ms)
                else:
                    self.assertIsNotNone(saved.steps[-1].duration_ms)
