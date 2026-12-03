import asyncio
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from decimal import Decimal
from typing import Literal
from uuid import UUID

from openai import OpenAIError
from pydantic import BaseModel, Field

from clear_sky.conversations import Conversations
from clear_sky.evals.artifact_revision import ArtifactRevisionResult, ArtifactRevisionScorer
from clear_sky.evals.csv_artifact import CsvArtifactResult, check_csv_artifact
from clear_sky.evals.dataset import ArtifactRevisionCase, CsvArtifactCase, Dataset, EvalCase, score
from clear_sky.generation import GenerationRequest, ResponseAuthorizationError
from clear_sky.openai_provider import MAX_OUTPUT_TOKENS, OpenAIProvider
from clear_sky.pricing import standard_cost_ceiling
from clear_sky.schemas import ModelRunView, RunFinished, SendMessage, ToolStarted

ConfigName = Literal["baseline", "candidate"]
AttemptOutcome = Literal[
    "passed", "failed_check", "provider_error", "missing_response", "budget_skipped"
]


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
    csv_artifact_result: CsvArtifactResult | None = None


class SpendBudget:
    def __init__(self, provider: OpenAIProvider, cap: Decimal) -> None:
        if not cap.is_finite() or cap <= 0:
            raise ValueError("Set a positive finite live eval spend limit.")
        self.provider = provider
        self.cap = cap
        self.reserved = Decimal(0)

    async def reserve(self, request: GenerationRequest) -> None:
        await self.reserve_response(
            request.model, lambda: self.provider.count_input_tokens(request)
        )

    async def reserve_response(self, model: str, count_input: Callable[[], Awaitable[int]]) -> None:
        # Keep the full allowance for every admitted request, including failures.
        limit_message = "The next request exceeds the remaining spend limit."
        output_allowance = standard_cost_ceiling(model, 0, MAX_OUTPUT_TOKENS)
        if self.reserved + output_allowance > self.cap:
            raise ResponseAuthorizationError("spend_limit", limit_message)
        try:
            count = await count_input()
        except (OpenAIError, ValueError) as error:
            raise ResponseAuthorizationError(
                "token_count_failed", "Input token count failed."
            ) from error
        allowance = standard_cost_ceiling(model, count, MAX_OUTPUT_TOKENS)
        if self.reserved + allowance > self.cap:
            raise ResponseAuthorizationError("spend_limit", limit_message)
        self.reserved += allowance


def record_authorization_failure(
    attempt: EvalAttempt, error: ResponseAuthorizationError
) -> EvalAttempt:
    attempt.outcome = "budget_skipped" if error.reason == "spend_limit" else "provider_error"
    attempt.detail = str(error)
    return attempt


async def run_case(
    agent: Conversations,
    case: EvalCase,
    configuration: EvalConfiguration,
    repetition: int,
    budget: SpendBudget | None,
) -> EvalAttempt:
    artifact_scorer = (
        ArtifactRevisionScorer(case.expected) if isinstance(case, ArtifactRevisionCase) else None
    )
    csv_result = (
        CsvArtifactResult(expected=case.expected) if isinstance(case, CsvArtifactCase) else None
    )
    attempt = EvalAttempt(
        case_id=case.id,
        tags=case.tags,
        scorer=case.scorer,
        configuration=configuration.name,
        repetition=repetition,
        outcome="missing_response",
        artifact_result=artifact_scorer.result if artifact_scorer is not None else None,
        csv_artifact_result=csv_result,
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
                    csv_attachment=case.csv_attachment
                    if isinstance(case, CsvArtifactCase)
                    else None,
                ),
                authorize=budget.reserve if budget is not None else None,
                authorize_continuation=budget.reserve_response if budget is not None else None,
            )
        except ResponseAuthorizationError as error:
            return record_authorization_failure(attempt, error)
        attempt.conversation_id = turn.started.conversation_id
        terminal = None
        try:
            async with aclosing(agent.stream(turn)) as stream:
                async for event in stream:
                    if isinstance(event, RunFinished):
                        terminal = event
                    elif isinstance(event, ToolStarted) and csv_result is not None:
                        csv_result.tool_actions.append(event.action)
        finally:
            await agent.cleanup(turn)
        run = terminal.run if terminal is not None else await agent.read_run(turn.started.run_id)
        attempt.runs.append(run)
        if turn.authorization_error is not None:
            return record_authorization_failure(attempt, turn.authorization_error)
        if artifact_scorer is not None:
            await artifact_scorer.observe(
                agent, attempt.conversation_id, turn_number, run.assistant_message_id
            )

        empty_reply = turn.result is not None and turn.result.text == ""
        if (
            terminal is not None
            and terminal.type == "failed"
            and (not empty_reply or terminal.run.tool_error)
        ):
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
        elif isinstance(case, CsvArtifactCase):
            assert (
                csv_result is not None
                and attempt.conversation_id is not None
                and terminal is not None
            )
            await check_csv_artifact(
                agent, attempt.conversation_id, terminal.run.assistant_message_id, csv_result
            )
            passed = csv_result.passed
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
