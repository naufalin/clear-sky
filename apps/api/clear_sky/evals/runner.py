import asyncio
from contextlib import aclosing
from decimal import Decimal
from typing import Literal
from uuid import UUID

from openai import OpenAIError
from pydantic import BaseModel, Field

from clear_sky.conversations import Conversations
from clear_sky.evals.artifact_revision import ArtifactRevisionResult, ArtifactRevisionScorer
from clear_sky.evals.dataset import ArtifactRevisionCase, Dataset, EvalCase, score
from clear_sky.generation import GenerationRequest
from clear_sky.openai_provider import MAX_OUTPUT_TOKENS, OpenAIProvider
from clear_sky.pricing import STANDARD_RATES
from clear_sky.schemas import ModelRunView, RunFinished, SendMessage

ConfigName = Literal["baseline", "candidate"]
AttemptOutcome = Literal["passed", "failed_check", "provider_error", "missing_response", "budget_skipped"]


class EvalConfiguration(BaseModel):
    name: ConfigName
    model: str
    system_prompt: str | None


class EvalAttempt(BaseModel):
    case_id: str
    tags: tuple[str, ...]
    scorer: str
    configuration: ConfigName
    repetition: int
    conversation_id: UUID | None = None
    outcome: AttemptOutcome
    answer: str | None = None
    detail: str | None = None
    runs: list[ModelRunView] = Field(default_factory=list)
    artifact_result: ArtifactRevisionResult | None = None


class TokenCountFailed(Exception):
    pass


class SpendLimitReached(Exception):
    pass


class SpendBudget:
    def __init__(self, provider: OpenAIProvider, cap: Decimal) -> None:
        if not cap.is_finite() or cap <= 0:
            raise ValueError("Set a positive finite live eval spend limit.")
        self.provider = provider
        self.cap = cap
        self.reserved = Decimal(0)

    async def reserve(self, request: GenerationRequest) -> None:
        input_rate, _, output_rate = STANDARD_RATES[request.model]
        # Keep the full allowance for every admitted request, including failures.
        output_allowance = MAX_OUTPUT_TOKENS * output_rate / 1_000_000
        if self.reserved + output_allowance > self.cap:
            raise SpendLimitReached
        try:
            count = await self.provider.count_input_tokens(request)
        except (OpenAIError, ValueError) as error:
            raise TokenCountFailed from error
        allowance = output_allowance + count * input_rate / 1_000_000
        if self.reserved + allowance > self.cap:
            raise SpendLimitReached
        self.reserved += allowance


async def run_case(
    agent: Conversations,
    case: EvalCase,
    configuration: EvalConfiguration,
    repetition: int,
    budget: SpendBudget | None,
) -> EvalAttempt:
    artifact_scorer = ArtifactRevisionScorer(case.expected) if isinstance(case, ArtifactRevisionCase) else None
    attempt = EvalAttempt(
        case_id=case.id,
        tags=case.tags,
        scorer=case.scorer,
        configuration=configuration.name,
        repetition=repetition,
        outcome="missing_response",
        artifact_result=artifact_scorer.result if artifact_scorer is not None else None,
    )
    for turn_number, message in enumerate(case.messages, start=1):
        attempt.answer = None
        try:
            turn = await agent.begin(
                SendMessage(
                    conversation_id=attempt.conversation_id,
                    content=message.content,
                    model=configuration.model,
                    system_prompt=configuration.system_prompt,
                ),
                authorize=budget.reserve if budget is not None else None,
            )
        except TokenCountFailed:
            attempt.outcome = "provider_error"
            attempt.detail = "Input token count failed."
            return attempt
        except SpendLimitReached:
            attempt.outcome = "budget_skipped"
            attempt.detail = "The next request exceeds the remaining spend limit."
            return attempt
        attempt.conversation_id = turn.started.conversation_id
        terminal = None
        try:
            async with aclosing(agent.stream(turn)) as stream:
                async for event in stream:
                    if isinstance(event, RunFinished):
                        terminal = event
        finally:
            await agent.cleanup(turn)
        run = terminal.run if terminal is not None else await agent.read_run(turn.started.run_id)
        attempt.runs.append(run)
        if artifact_scorer is not None:
            await artifact_scorer.observe(agent, attempt.conversation_id, turn_number, run.assistant_message_id)

        empty_reply = turn.result is not None and turn.result.text == ""
        if terminal is not None and terminal.type == "failed" and (not empty_reply or terminal.run.tool_error):
            attempt.outcome = "provider_error"
            attempt.detail = "The model run failed."
            return attempt
        if terminal is None or terminal.message is None or not terminal.message.content.strip():
            attempt.detail = "The model run ended without a reply."
            return attempt
        attempt.answer = terminal.message.content

    if attempt.answer is not None:
        if isinstance(case, ArtifactRevisionCase):
            assert artifact_scorer is not None
            passed = artifact_scorer.result.passed
        else:
            passed = score(case, attempt.answer)
        attempt.outcome = "passed" if passed else "failed_check"
    return attempt


async def run_dataset(
    agent: Conversations,
    dataset: Dataset,
    configurations: tuple[EvalConfiguration, EvalConfiguration],
    *,
    repetitions: int,
    concurrency: int,
    budget: SpendBudget | None = None,
) -> list[EvalAttempt]:
    if repetitions < 1 or concurrency < 1:
        raise ValueError("Use positive values for repetitions and concurrency.")
    limiter = asyncio.Semaphore(concurrency)

    async def run_limited(
        case: EvalCase, configuration: EvalConfiguration, repetition: int
    ) -> EvalAttempt:
        async with limiter:
            return await run_case(agent, case, configuration, repetition, budget)

    async with asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(run_limited(case, configuration, repetition))
            for case in dataset.cases
            for repetition in range(1, repetitions + 1)
            for configuration in configurations
        ]
    return [task.result() for task in tasks]
