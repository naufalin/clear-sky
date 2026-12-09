import logging
import re
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from time import monotonic
from typing import Literal
from uuid import UUID

from anyio import CancelScope, create_memory_object_stream, create_task_group
from fastapi import HTTPException
from openai import OpenAIError
from pydantic import JsonValue
from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased, defer, load_only, undefer

from clear_sky.artifact_tool import (
    CLARIFICATION,
    FILE_ANSWER,
    HTML_TOOL_NAME,
    REVISE_TOOL_NAME,
    ArtifactReference,
    FileRevisionSource,
    HtmlArtifactInput,
    HtmlRevisionInput,
    RevisionSource,
    file_revision_candidates,
    is_revision_request,
    named_revision_target,
    normalized_words,
)
from clear_sky.csv_analysis import CsvAnalysisDetails, CsvAttachment, validate_json_result
from clear_sky.file_export import FILE_LABELS, FileExport, file_format_for_name, file_tool_format
from clear_sky.generation import (
    PROVIDER_REQUEST_STEPS,
    AuthorizeResponse,
    CsvContinuation,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationMetrics,
    GenerationProvider,
    GenerationReasoningSummary,
    GenerationRequest,
    GenerationStarted,
    GenerationToolStarted,
    PromptMessage,
    ProviderId,
    ResponseAuthorizationError,
    RunCost,
    RunStep,
    TokenUsage,
    ToolAction,
    combined_cost,
    combined_usage,
    requested_file_format,
)
from clear_sky.mcp_client import BoundMcpTool
from clear_sky.mcp_settings import McpSettings
from clear_sky.models import (
    MAX_CONVERSATION_TITLE_LENGTH,
    Artifact,
    ArtifactVersion,
    Comparison,
    Conversation,
    ConversationCsv,
    Message,
    ModelRun,
)
from clear_sky.provider_http import provider_failure
from clear_sky.request_quota import DailyLimitReached, RequestQuota
from clear_sky.schemas import (
    ArtifactVersionView,
    ConversationSummary,
    ConversationView,
    CsvFileView,
    MessageView,
    ModelRunRecord,
    ModelRunView,
    ReplyEvent,
    RetryRun,
    RunFinished,
    RunReasoningSummary,
    RunStarted,
    RunStepsChanged,
    SendMessage,
    TextDelta,
    ToolStarted,
)

logger = logging.getLogger("uvicorn.error").getChild("clear_sky")
Outcome = Literal["completed", "failed", "cancelled", "interrupted"]
ARTIFACT_ERROR = "Could not create the HTML artifact."
REVISION_ERROR = "Could not revise the HTML artifact."
ARTIFACT_OUTPUT_LIMIT = (
    "The artifact reached the output limit. Ask for a smaller page in a follow-up."
)


class RevisionConflict(ValueError):
    pass


def csv_retry_result(run: ModelRun) -> tuple[CsvContinuation, CsvAnalysisDetails] | None:
    from_retry = isinstance((run.settings or {}).get("csv_result_run_id"), str)
    kinds = {step.get("kind") for step in run.steps if isinstance(step.get("kind"), str)}
    if run.csv_analysis is None or not (from_retry or kinds & {"html_request", "summary_request"}):
        return None
    try:
        analysis = CsvAnalysisDetails.model_validate(run.csv_analysis)
        if analysis.result_json is None:
            return None
        validate_json_result(analysis.result_json)
    except (ValueError, RecursionError):
        return None
    return (
        CsvContinuation(
            "summary" if "summary_request" in kinds else "artifact", analysis.result_json
        ),
        analysis,
    )


def artifact_versions_for(conversation_id: UUID) -> Select[ArtifactVersion]:
    return (
        select(ArtifactVersion)
        .join(Artifact, ArtifactVersion.artifact_id == Artifact.id)
        .options(defer(ArtifactVersion.html))
        .where(Artifact.conversation_id == conversation_id)
        .order_by(ArtifactVersion.created_at, ArtifactVersion.id)
    )


async def artifact_references(
    session: AsyncSession, conversation_id: UUID
) -> tuple[ArtifactReference, ...]:
    candidate = aliased(ArtifactVersion)
    latest = (
        select(func.max(candidate.version))
        .where(candidate.artifact_id == ArtifactVersion.artifact_id)
        .correlate(ArtifactVersion)
        .scalar_subquery()
    )
    versions = await session.scalars(
        artifact_versions_for(conversation_id).where(ArtifactVersion.version == latest)
    )
    return tuple(
        ArtifactReference(
            version.artifact_id,
            version.id,
            version.version,
            version.title,
            version.filename,
            version.message_id,
        )
        for version in versions
    )


async def save_artifact_version(
    session: AsyncSession,
    conversation_id: UUID,
    message_id: int,
    change: HtmlArtifactInput | FileExport,
    revision: ArtifactReference | None,
) -> ArtifactVersionView:
    if revision is not None:
        if not (
            isinstance(change, HtmlRevisionInput)
            and revision.filename is None
            or isinstance(change, FileExport)
            and revision.filename is not None
        ):
            raise RevisionConflict()
        if isinstance(change, HtmlRevisionInput) and change.artifact_id != revision.artifact_id:
            raise RevisionConflict()
        artifact = await session.scalar(
            select(Artifact)
            .where(Artifact.id == revision.artifact_id, Artifact.conversation_id == conversation_id)
            .with_for_update()
        )
        if artifact is None:
            raise RevisionConflict()
        latest = await session.scalar(
            select(ArtifactVersion.id)
            .where(ArtifactVersion.artifact_id == artifact.id)
            .order_by(ArtifactVersion.version.desc())
            .limit(1)
        )
        if latest != revision.version_id:
            raise RevisionConflict()
        version_number = revision.version + 1
    else:
        if isinstance(change, HtmlRevisionInput):
            raise RevisionConflict()
        artifact = Artifact(conversation_id=conversation_id)
        session.add(artifact)
        await session.flush()
        version_number = 1

    version = ArtifactVersion(
        artifact_id=artifact.id,
        message_id=message_id,
        version=version_number,
        title=change.filename if isinstance(change, FileExport) else change.title,
        html=change.html if isinstance(change, HtmlArtifactInput) else None,
        filename=change.filename if isinstance(change, FileExport) else None,
        file_content=change.data if isinstance(change, FileExport) else None,
    )
    session.add(version)
    await session.flush()
    return ArtifactVersionView.model_validate(version)


@dataclass
class ActiveTurn:
    started: RunStarted
    request: GenerationRequest
    provider: GenerationProvider
    stop_requested: bool = False
    accepting_stop: bool = True
    provider_scope: CancelScope | None = None
    started_at: float | None = None
    first_text_ms: int | None = None
    resolved_model: str | None = None
    result: GenerationFinished | None = None
    artifact: HtmlArtifactInput | FileExport | None = None
    tool_error: str | None = None
    provider_error: str | None = None
    authorization_error: ResponseAuthorizationError | None = None
    settled: bool = False
    steps: list[RunStep] = field(default_factory=list)
    step_started_at: float | None = None
    pending_csv_analysis: CsvAnalysisDetails | None = None

    def step_records(self) -> list[dict[str, JsonValue]]:
        return [step.model_dump(mode="json") for step in self.steps]

    def mark_artifact_action(self, action: Literal["create", "revise"]) -> bool:
        if not self.steps or self.steps[-1].kind != "model_request":
            return False
        self.steps[-1] = self.steps[-1].model_copy(update={"artifact_action": action})
        return True

    def step_metrics(self) -> tuple[TokenUsage | None, RunCost | None]:
        requests = [step for step in self.steps if step.kind in PROVIDER_REQUEST_STEPS]
        if not requests:
            return None, None
        first, *remaining = requests
        usage, cost = first.usage, first.cost
        for step in remaining:
            usage = combined_usage(usage, step.usage)
            cost = combined_cost(cost, step.cost)
        return usage, cost

    def finish_open_step(self, outcome: Outcome) -> None:
        if self.steps and self.steps[-1].status == "running":
            started_at = self.step_started_at
            duration_ms = (
                round((monotonic() - started_at) * 1000) if started_at is not None else None
            )
            self.steps[-1] = self.steps[-1].model_copy(
                update={"status": outcome, "duration_ms": duration_ms}
            )
            self.step_started_at = None

    def elapsed_ms(self) -> int | None:
        if self.started_at is None:
            return None
        return round((monotonic() - self.started_at) * 1000)

    def stop(self) -> None:
        if self.accepting_stop:
            self.stop_requested = True
            if self.provider_scope is not None:
                self.provider_scope.cancel()

    async def next_event(
        self, stream: AsyncGenerator[GenerationEvent, None]
    ) -> GenerationEvent | None:
        if not self.stop_requested:
            with CancelScope() as scope:
                self.provider_scope = scope
                try:
                    return await anext(stream, None)
                finally:
                    self.provider_scope = None
        return None


def ask_for_artifact_target(turn: ActiveTurn, result: GenerationFinished) -> None:
    turn.result = replace(result, text=CLARIFICATION)


def accept_tool_result(turn: ActiveTurn, result: GenerationFinished) -> None:
    if result.csv_error is not None:
        turn.tool_error = result.csv_error
        return
    request = turn.request
    if (file := result.file_export) is not None:
        if request.revision_requested and (
            request.file_revision is None or request.file_revision.file.format != file.format
        ):
            turn.tool_error = "The revised file must use the selected artifact's format."
        else:
            turn.artifact = file
        return
    if (
        request.revision_requested
        and request.revision_target is None
        and not result.tool_failed
        and (result.text or result.tool_calls)
        and all(call.name == HTML_TOOL_NAME for call in result.tool_calls)
    ):
        ask_for_artifact_target(turn, result)
        return
    if result.tool_failed:
        if result.output_limit_reached:
            turn.tool_error = ARTIFACT_OUTPUT_LIMIT
        else:
            turn.tool_error = REVISION_ERROR if turn.request.revision else ARTIFACT_ERROR
        return
    if not result.tool_calls:
        return

    error = ARTIFACT_ERROR
    try:
        (call,) = result.tool_calls
        source = request.revision
        if call.name == HTML_TOOL_NAME:
            if request.revision_requested:
                error = REVISION_ERROR
                raise RevisionConflict()
            turn.artifact = HtmlArtifactInput.model_validate_json(call.arguments)
        elif call.name == REVISE_TOOL_NAME:
            error = REVISION_ERROR
            change = HtmlRevisionInput.model_validate_json(call.arguments)
            if not any(
                item.artifact_id == change.artifact_id and not item.filename
                for item in request.artifacts
            ):
                raise RevisionConflict()
            if source is None:
                ask_for_artifact_target(turn, result)
            elif source.artifact.artifact_id != change.artifact_id:
                raise RevisionConflict()
            else:
                turn.artifact = change
        else:
            raise ValueError("Unexpected tool.")
    except ValueError:
        logger.warning("Model run %s invalid HTML tool call", turn.started.run_id)
        turn.tool_error = error


def owned_conversation(conversation_id: UUID, owner_id: UUID | None) -> Select[Conversation]:
    return select(Conversation).where(
        Conversation.id == conversation_id, Conversation.owner_id == owner_id
    )


def owned_run(run_id: UUID, owner_id: UUID | None) -> Select[ModelRun]:
    return (
        select(ModelRun)
        .join(Conversation)
        .where(ModelRun.id == run_id, Conversation.owner_id == owner_id)
    )


def owned_comparisons(owner_id: UUID | None) -> Select[Comparison]:
    lanes = select(Conversation.id).where(Conversation.owner_id == owner_id)
    return select(Comparison).where(Comparison.left_id.in_(lanes), Comparison.right_id.in_(lanes))


class Conversations:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        provider: GenerationProvider,
        *,
        additional_providers: tuple[GenerationProvider, ...] = (),
        refresh_models: Callable[[GenerationProvider], Awaitable[None]] | None = None,
        quota: RequestQuota | None = None,
        custom_provider: Callable[[AsyncSession, ProviderId], Awaitable[GenerationProvider | None]]
        | None = None,
        mcp_settings: McpSettings | None = None,
    ) -> None:
        self.sessions = sessions
        self.provider = provider
        self.providers = {item.id: item for item in (provider, *additional_providers)}
        self.refresh_models = refresh_models
        self.custom_provider = custom_provider
        self.mcp_settings = mcp_settings
        self.quota = quota
        self.active: dict[UUID, ActiveTurn] = {}

    async def select_provider(
        self, session: AsyncSession, provider_id: ProviderId | None
    ) -> GenerationProvider:
        if provider_id is None:
            return self.provider
        if (provider := self.providers.get(provider_id)) is not None:
            return provider
        if self.custom_provider is not None:
            custom = await self.custom_provider(session, provider_id)
            if custom is not None:
                return custom
        raise HTTPException(status_code=422, detail="Select a configured provider.")

    async def interrupt_previous_runs(self) -> None:
        async with self.sessions.begin() as session:
            runs = await session.scalars(
                select(ModelRun)
                .options(load_only(ModelRun.id, ModelRun.steps))
                .where(ModelRun.status == "running")
                .with_for_update()
            )
            finished_at = datetime.now(UTC)
            for run in runs:
                if self.quota is not None:
                    await self.quota.release(session, run.id)
                run.status = "interrupted"
                run.finished_at = finished_at
                run.steps = [
                    {**step, "status": "interrupted"} if step.get("status") == "running" else step
                    for step in run.steps
                ]

    async def list_conversations(
        self, query: str, limit: int, offset: int, *, owner_id: UUID | None = None
    ) -> list[ConversationSummary]:
        comparison_lane = (
            select(Comparison.id)
            .where(
                or_(Comparison.left_id == Conversation.id, Comparison.right_id == Conversation.id)
            )
            .exists()
        )
        statement = (
            select(Conversation)
            .where(Conversation.owner_id == owner_id, ~comparison_lane)
            .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        )
        if query:
            matching_message = (
                select(Message.id)
                .where(
                    Message.conversation_id == Conversation.id,
                    Message.content.icontains(query, autoescape=True),
                )
                .exists()
            )
            statement = statement.where(
                or_(Conversation.title.icontains(query, autoescape=True), matching_message)
            )
        async with self.sessions() as session:
            rows = await session.scalars(statement.limit(limit).offset(offset))
            return [ConversationSummary.model_validate(conversation) for conversation in rows]

    async def rename(
        self, conversation_id: UUID, title: str, *, owner_id: UUID | None = None
    ) -> ConversationSummary:
        async with self.sessions.begin() as session:
            conversation = await session.scalar(
                owned_conversation(conversation_id, owner_id).with_for_update()
            )
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            conversation.title = title
            return ConversationSummary.model_validate(conversation)

    async def read(
        self, conversation_id: UUID, *, owner_id: UUID | None = None
    ) -> ConversationView:
        async with self.sessions() as session:
            # Read messages and model runs from the same database snapshot.
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            conversation = await session.scalar(owned_conversation(conversation_id, owner_id))
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            runs = await session.scalars(
                select(ModelRun)
                .options(defer(ModelRun.input_messages))
                .where(ModelRun.conversation_id == conversation_id)
                .order_by(ModelRun.user_message_id, ModelRun.started_at, ModelRun.id)
            )
            messages = await session.scalars(
                select(Message)
                .where(Message.conversation_id == conversation_id)
                .order_by(Message.id)
            )
            versions = await session.scalars(artifact_versions_for(conversation_id))
            csv_metadata = (
                await session.execute(
                    select(ConversationCsv.filename, ConversationCsv.size_bytes).where(
                        ConversationCsv.conversation_id == conversation_id
                    )
                )
            ).one_or_none()
            attachments: dict[int, list[ArtifactVersionView]] = {}
            for version in versions:
                attachments.setdefault(version.message_id, []).append(
                    ArtifactVersionView.model_validate(version)
                )
            return ConversationView(
                id=conversation_id,
                title=conversation.title,
                updated_at=conversation.updated_at,
                csv_file=CsvFileView.model_validate(csv_metadata)
                if csv_metadata is not None
                else None,
                messages=[
                    MessageView(
                        id=message.id,
                        role=message.role,
                        content=message.content,
                        artifacts=attachments.get(message.id, []),
                    )
                    for message in messages
                ],
                model_runs=[ModelRunView.model_validate(run) for run in runs],
            )

    async def read_artifact_html(
        self, conversation_id: UUID, version_id: UUID, *, owner_id: UUID | None = None
    ) -> str:
        async with self.sessions() as session:
            html = await session.scalar(
                select(ArtifactVersion.html)
                .join(Artifact, ArtifactVersion.artifact_id == Artifact.id)
                .join(Conversation, Artifact.conversation_id == Conversation.id)
                .where(
                    ArtifactVersion.id == version_id,
                    Conversation.id == conversation_id,
                    Conversation.owner_id == owner_id,
                )
            )
            if html is None:
                raise HTTPException(status_code=404, detail="Artifact version not found.")
            return html

    async def read_artifact_file(
        self, conversation_id: UUID, version_id: UUID, *, owner_id: UUID
    ) -> FileExport:
        async with self.sessions() as session:
            row = (
                await session.execute(
                    select(ArtifactVersion.filename, ArtifactVersion.file_content)
                    .join(Artifact, ArtifactVersion.artifact_id == Artifact.id)
                    .join(Conversation, Artifact.conversation_id == Conversation.id)
                    .where(
                        ArtifactVersion.id == version_id,
                        Conversation.id == conversation_id,
                        Conversation.owner_id == owner_id,
                    )
                )
            ).one_or_none()
        if row is None or row.filename is None or row.file_content is None:
            raise HTTPException(status_code=404, detail="Artifact file not found.")
        return FileExport(row.filename, row.file_content)

    async def read_run(self, run_id: UUID, *, owner_id: UUID | None = None) -> ModelRunRecord:
        async with self.sessions() as session:
            run = await session.scalar(
                owned_run(run_id, owner_id).options(undefer(ModelRun.csv_analysis))
            )
            if run is None:
                raise HTTPException(status_code=404, detail="Model run not found.")
            return ModelRunRecord.model_validate(run)

    async def retry(
        self,
        run_id: UUID,
        options: RetryRun,
        *,
        owner_id: UUID | None = None,
        allow_mcp: bool = False,
    ) -> ActiveTurn:
        async with self.sessions.begin() as session:
            run = await session.scalar(owned_run(run_id, owner_id))
            if run is None:
                raise HTTPException(status_code=404, detail="Model run not found.")
            if run.comparison_turn_id is not None:
                if options.model_fields_set:
                    raise HTTPException(
                        status_code=422, detail="Retry a comparison lane with its saved settings."
                    )
                comparison = await session.scalar(
                    owned_comparisons(owner_id)
                    .where(
                        or_(
                            Comparison.left_id == run.conversation_id,
                            Comparison.right_id == run.conversation_id,
                        )
                    )
                    .with_for_update()
                )
                if comparison is None:
                    raise HTTPException(status_code=404, detail="Comparison not found.")
                running = await session.scalar(
                    select(ModelRun.id)
                    .where(
                        ModelRun.conversation_id.in_((comparison.left_id, comparison.right_id)),
                        ModelRun.status == "running",
                    )
                    .limit(1)
                )
                if running is not None:
                    raise HTTPException(status_code=409, detail="Wait for both lanes to finish.")
                comparison.updated_at = datetime.now(UTC)
            message = await session.get(Message, run.user_message_id)
            assert message is not None
            settings = run.settings or {}
            target_id = None
            if isinstance(source_version := settings.get("revision_source_version_id"), str):
                target_id = await session.scalar(
                    select(ArtifactVersion.artifact_id)
                    .join(Artifact, ArtifactVersion.artifact_id == Artifact.id)
                    .where(
                        ArtifactVersion.id == UUID(source_version),
                        Artifact.conversation_id == run.conversation_id,
                    )
                )
                if target_id is None:
                    raise HTTPException(
                        status_code=409, detail="The original artifact is unavailable."
                    )

            saved_provider = run.provider or self.provider.id
            provider = await self.select_provider(session, options.provider or saved_provider)
            same_provider = provider.id == saved_provider
            model = run.model if options.model is None and same_provider else options.model
            effort = options.reasoning_effort
            if (
                options.model is None
                and same_provider
                and "reasoning_effort" not in options.model_fields_set
            ):
                effort = next(
                    (
                        choice
                        for choice in provider.reasoning_options(run.model)
                        if choice == settings.get("reasoning_effort")
                    ),
                    None,
                )
            saved_server = settings.get("mcp_server_id")
            body = SendMessage(
                conversation_id=run.conversation_id,
                content=message.content,
                model=model,
                provider=provider.id,
                system_prompt=run.system_prompt,
                revision_artifact_id=target_id,
                reasoning_effort=effort,
                mcp_server_id=UUID(saved_server) if isinstance(saved_server, str) else None,
            )
            turn = await self.prepare_turn(
                session,
                body,
                owner_id=owner_id,
                allow_mcp=allow_mcp,
                retry_run_id=run_id,
                comparison_turn_id=run.comparison_turn_id,
            )
        self.register(turn)
        return turn

    async def begin(
        self,
        body: SendMessage,
        *,
        owner_id: UUID | None = None,
        allow_mcp: bool = False,
        authorize: Callable[[GenerationRequest], Awaitable[None]] | None = None,
        authorize_continuation: AuthorizeResponse | None = None,
        retry_run_id: UUID | None = None,
    ) -> ActiveTurn:
        async with self.sessions.begin() as session:
            turn = await self.prepare_turn(
                session,
                body,
                owner_id=owner_id,
                allow_mcp=allow_mcp,
                authorize=authorize,
                authorize_continuation=authorize_continuation,
                retry_run_id=retry_run_id,
            )
        self.register(turn)
        return turn

    async def prepare_turn(
        self,
        session: AsyncSession,
        body: SendMessage,
        *,
        owner_id: UUID | None = None,
        allow_mcp: bool = False,
        authorize: Callable[[GenerationRequest], Awaitable[None]] | None = None,
        authorize_continuation: AuthorizeResponse | None = None,
        retry_run_id: UUID | None = None,
        comparison_turn_id: UUID | None = None,
    ) -> ActiveTurn:
        provider = await self.select_provider(session, body.provider)
        if self.refresh_models is not None and (
            not provider.models or (body.model is not None and body.model not in provider.models)
        ):
            await self.refresh_models(provider)
        models = provider.models
        if not models:
            raise HTTPException(status_code=503, detail="No runnable models are available.")
        model = models[0] if body.model is None else body.model
        if model not in models:
            raise HTTPException(status_code=422, detail="Select a configured model.")
        if (
            body.reasoning_effort is not None
            and body.reasoning_effort not in provider.reasoning_options(model)
        ):
            raise HTTPException(
                status_code=422, detail="Select a reasoning effort supported by this model."
            )

        conversation_id = body.conversation_id
        conversation: Conversation | None
        retry_message: Message | None = None
        saved_analysis = None
        csv_continuation = None
        csv_result_run_id = None
        retry_requires_csv = False
        retry_source_version = None
        if conversation_id is None:
            first_line = body.content.partition("\n")[0]
            title = " ".join(first_line.split())[:MAX_CONVERSATION_TITLE_LENGTH].rstrip()
            conversation = Conversation(title=title or "New conversation", owner_id=owner_id)
            session.add(conversation)
            await session.flush()
            conversation_id = conversation.id
        else:
            conversation = await session.scalar(
                owned_conversation(conversation_id, owner_id).with_for_update()
            )
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            running = await session.scalar(
                select(ModelRun.id).where(
                    ModelRun.conversation_id == conversation_id, ModelRun.status == "running"
                )
            )
            if running is not None:
                raise HTTPException(status_code=409, detail="Wait for the current reply.")
            if retry_run_id is not None:
                latest = await session.scalar(
                    select(ModelRun)
                    .options(undefer(ModelRun.csv_analysis))
                    .where(ModelRun.conversation_id == conversation_id)
                    .order_by(
                        ModelRun.user_message_id.desc(),
                        ModelRun.started_at.desc(),
                        ModelRun.id.desc(),
                    )
                    .limit(1)
                )
                if latest is None or latest.id != retry_run_id or latest.status != "failed":
                    raise HTTPException(
                        status_code=409, detail="Only the latest failed turn can be retried."
                    )
                retry_message = await session.get(Message, latest.user_message_id)
                assert retry_message is not None
                previous_settings = latest.settings or {}
                retry_source_version = previous_settings.get("revision_source_version_id")
                retry_requires_csv = previous_settings.get("require_csv") is True or any(
                    step.get("kind") == "python_execution" for step in latest.steps
                )
                if (
                    body.revision_artifact_id is None
                    and (saved_result := csv_retry_result(latest)) is not None
                ):
                    csv_continuation, saved_analysis = saved_result
                    previous_source = previous_settings.get("csv_result_run_id")
                    csv_result_run_id = (
                        previous_source if isinstance(previous_source, str) else str(latest.id)
                    )

        history_query = (
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
        if retry_message is not None:
            history_query = history_query.where(Message.id < retry_message.id)
        history = list(await session.scalars(history_query))

        artifacts = await artifact_references(session, conversation_id)
        saved_csv = await session.get(ConversationCsv, conversation_id)
        require_csv = (
            body.csv_attachment is not None
            or retry_requires_csv
            or (
                saved_csv is not None
                and (
                    re.search(
                        r"\b(?:csv|(?:attached|uploaded) (?:file|data|table))\b",
                        body.content,
                        re.IGNORECASE,
                    )
                    is not None
                    or saved_csv.filename.casefold() in body.content.casefold()
                )
            )
        )
        target = None
        revision_requested = body.revision_artifact_id is not None
        export_format = None if revision_requested else requested_file_format(body.content)
        if revision_requested:
            target = next(
                (item for item in artifacts if item.artifact_id == body.revision_artifact_id),
                None,
            )
            if target is None:
                raise HTTPException(
                    status_code=404, detail="Artifact not found in this conversation."
                )
        elif (
            artifacts
            and body.csv_attachment is None
            and export_format is None
            and saved_analysis is None
        ):
            named = named_revision_target(body.content, artifacts)
            last_reply = history[-1] if history and history[-1].role == "assistant" else None
            if last_reply is not None and last_reply.content == CLARIFICATION:
                target = named_revision_target(body.content, artifacts, clarification=True)
                if target is None and FILE_ANSWER.fullmatch(normalized_words(body.content)):
                    choices = file_revision_candidates(body.content, artifacts, last_reply_id=None)
                    if choices and len(choices) == 1:
                        target = choices[0]
                revision_requested = target is not None
            if not revision_requested and is_revision_request(
                body.content, named_target=named is not None
            ):
                refers_to_attachment = saved_csv is not None and (
                    re.search(r"\b(?:attached|uploaded)\b", body.content, re.IGNORECASE) is not None
                    or saved_csv.filename.casefold() in body.content.casefold()
                )
                if not refers_to_attachment:
                    choices = file_revision_candidates(
                        body.content, artifacts, last_reply_id=last_reply.id if last_reply else None
                    )
                    if named is not None and named.filename:
                        revision_requested, target = True, named
                    elif named is None and choices is not None:
                        revision_requested = True
                        target = choices[0] if len(choices) == 1 else None
                    elif not require_csv:
                        revision_requested, target = True, named

        if target is not None and target.filename:
            target_format = file_format_for_name(target.filename)
            if target_format in ("docx", "pdf", "pptx"):
                raise HTTPException(
                    status_code=422,
                    detail=f"{FILE_LABELS[target_format]}s support generation only.",
                )

        if isinstance(retry_source_version, str) and (
            target is None or str(target.version_id) != retry_source_version
        ):
            raise HTTPException(
                status_code=409, detail="The artifact has a newer version. Select Revise again."
            )

        tools_enabled = provider.supports_tools_for(model)
        summary_retry = csv_continuation is not None and csv_continuation.kind == "summary"
        if summary_retry and provider.id == "deterministic":
            raise HTTPException(
                status_code=422, detail="Select a remote model to summarize the CSV results."
            )
        if not tools_enabled:
            if export_format is not None:
                raise HTTPException(
                    status_code=422,
                    detail=f"Select a model that supports {FILE_LABELS[export_format]} generation.",
                )
            if not summary_retry and (require_csv or saved_analysis is not None):
                raise HTTPException(
                    status_code=422, detail="Select a model that supports CSV analysis."
                )
            if revision_requested:
                raise HTTPException(
                    status_code=422, detail="Select a model that supports artifact revisions."
                )

        source = None
        file_revision = None
        settings = provider.settings_for(model, body.reasoning_effort)
        bindings: tuple[BoundMcpTool, ...] = ()
        call_mcp = None
        if body.mcp_server_id is not None:
            mcp_settings = self.mcp_settings
            if not allow_mcp or owner_id is None or mcp_settings is None:
                raise HTTPException(403, "Only the owner can use MCP servers.")
            if not tools_enabled or provider.id == "deterministic":
                raise HTTPException(422, "Select a remote model that supports tools.")
            bindings, url, token = await mcp_settings.binding(session, body.mcp_server_id, owner_id)
            client = mcp_settings.client

            async def execute_mcp(tool: BoundMcpTool, args: dict[str, JsonValue]) -> str:
                return await client.call(url, token, tool.tool, args)

            call_mcp = execute_mcp
            settings["mcp_server_id"] = str(body.mcp_server_id)
        if csv_result_run_id is not None:
            settings["csv_result_run_id"] = csv_result_run_id
        if target is not None:
            if target.filename:
                data = await session.scalar(
                    select(ArtifactVersion.file_content).where(
                        ArtifactVersion.id == target.version_id
                    )
                )
                assert data is not None
                file_revision = FileRevisionSource(target, FileExport(target.filename, data))
            else:
                html = await session.scalar(
                    select(ArtifactVersion.html).where(ArtifactVersion.id == target.version_id)
                )
                assert html is not None
                source = RevisionSource(target, html)
            settings["revision_source_version_id"] = str(target.version_id)

        if body.csv_attachment is not None:
            if saved_csv is not None:
                raise HTTPException(
                    status_code=409, detail="This conversation already has a CSV file."
                )
            if revision_requested:
                raise HTTPException(status_code=422, detail="Attach the CSV in a separate message.")
            saved_csv = ConversationCsv(
                conversation_id=conversation_id,
                filename=body.csv_attachment.filename,
                size_bytes=body.csv_attachment.size_bytes,
                content=body.csv_attachment.content,
            )
            session.add(saved_csv)
        csv_input = None
        if tools_enabled and saved_csv is not None and not revision_requested:
            settings["csv_filename"] = saved_csv.filename
            if require_csv:
                settings["require_csv"] = True
            if saved_analysis is None:
                csv_input = body.csv_attachment or CsvAttachment(
                    filename=saved_csv.filename, content=saved_csv.content
                )

        inputs = tuple(PromptMessage(role=item.role, content=item.content) for item in history)
        request = GenerationRequest(
            model=model,
            system_prompt=body.system_prompt,
            messages=(*inputs, PromptMessage(role="user", content=body.content)),
            artifacts=artifacts,
            revision=source,
            file_revision=file_revision,
            revision_requested=revision_requested,
            reasoning_effort=body.reasoning_effort,
            include_reasoning_summary=owner_id is not None,
            csv_file=csv_input,
            require_csv=require_csv and csv_input is not None,
            csv_continuation=csv_continuation,
            authorize_continuation=authorize_continuation,
            tools_enabled=tools_enabled,
            mcp_tools=bindings,
            call_mcp=call_mcp,
        )
        if authorize is not None:
            await authorize(request)
        if body.conversation_id is not None:
            conversation.updated_at = datetime.now(UTC)

        message = retry_message
        if message is None:
            message = Message(conversation_id=conversation_id, role="user", content=body.content)
            session.add(message)
            await session.flush()
        run = ModelRun(
            conversation_id=conversation_id,
            user_message_id=message.id,
            comparison_turn_id=comparison_turn_id,
            model=model,
            provider=provider.id,
            system_prompt=body.system_prompt,
            input_messages=[item.model_dump() for item in request.messages],
            settings=settings,
            status="running",
            csv_analysis=saved_analysis.model_dump(mode="json")
            if saved_analysis is not None
            else None,
        )
        session.add(run)
        await session.flush()
        if self.quota is not None and owner_id is not None and provider.id != "deterministic":
            await self.quota.reserve(session, owner_id, run.id)
            request = replace(
                request, before_provider_request=partial(self.quota.dispatch, owner_id, run.id)
            )
        turn = ActiveTurn(
            started=RunStarted(
                run_id=run.id,
                conversation_id=conversation_id,
                message=MessageView.model_validate(message),
                run=ModelRunView.model_validate(run),
                csv_file=CsvFileView.model_validate(saved_csv) if saved_csv is not None else None,
            ),
            request=request,
            provider=provider,
        )
        return turn

    def register(self, turn: ActiveTurn) -> None:
        self.active[turn.started.run_id] = turn
        logger.info("Model run %s started", turn.started.run_id)

    def stop(self, run_id: UUID) -> None:
        if (turn := self.active.get(run_id)) is not None:
            turn.stop()

    async def cancel(self, run_id: UUID, *, owner_id: UUID) -> None:
        async with self.sessions() as session:
            visible = await session.scalar(select(owned_run(run_id, owner_id).exists()))
            if not visible:
                raise HTTPException(status_code=404, detail="Model run not found.")
        self.stop(run_id)

    async def record_step(
        self, turn: ActiveTurn, step: RunStep, analysis: CsvAnalysisDetails | None
    ) -> None:
        if step.status == "running":
            turn.steps.append(step)
        else:
            previous = turn.steps[-1]
            turn.steps[-1] = step.model_copy(
                update={
                    "artifact_action": previous.artifact_action,
                    "reasoning_summary": previous.reasoning_summary,
                }
            )
            turn.step_started_at = None
        if analysis is not None:
            turn.pending_csv_analysis = analysis
        await self.persist_steps(turn, analysis)
        if step.status == "running":
            turn.step_started_at = monotonic()
            if len(turn.steps) == 1 and step.kind in PROVIDER_REQUEST_STEPS:
                turn.started_at = turn.step_started_at

    async def persist_steps(
        self, turn: ActiveTurn, analysis: CsvAnalysisDetails | None = None
    ) -> None:
        usage, cost = turn.step_metrics()
        with CancelScope(shield=True):
            async with self.sessions.begin() as session:
                statement = (
                    update(ModelRun)
                    .where(ModelRun.id == turn.started.run_id, ModelRun.status == "running")
                    .values(
                        steps=turn.step_records(),
                        usage=usage.model_dump(mode="json") if usage else None,
                        cost=cost.model_dump(mode="json") if cost else None,
                    )
                )
                if analysis is not None:
                    statement = statement.values(csv_analysis=analysis.model_dump(mode="json"))
                await session.execute(statement)
            if analysis is not None:
                turn.pending_csv_analysis = None

    async def cleanup(self, turn: ActiveTurn) -> None:
        with CancelScope(shield=True):
            try:
                if not turn.settled:
                    await self.finish(turn, "cancelled" if turn.stop_requested else "interrupted")
            finally:
                self.active.pop(turn.started.run_id, None)

    async def finish(self, turn: ActiveTurn, outcome: Outcome) -> RunFinished:
        turn.accepting_stop = False
        turn.finish_open_step(outcome)
        started = turn.started
        reply = None
        async with self.sessions() as session, session.begin():
            run = await session.get(ModelRun, started.run_id, with_for_update=True)
            assert run is not None
            if run.status == "running":
                if self.quota is not None and turn.request.before_provider_request is not None:
                    await self.quota.release(session, run.id)
                if outcome == "completed":
                    assert turn.result is not None
                    content = turn.result.text
                    if isinstance(turn.artifact, FileExport):
                        action = "Revised" if turn.request.file_revision is not None else "Created"
                        content = f"{action} {turn.artifact.filename}."
                    elif not content and turn.artifact is not None:
                        action = (
                            "Revised" if isinstance(turn.artifact, HtmlRevisionInput) else "Created"
                        )
                        content = f"{action} {turn.artifact.title}."
                    assert content is not None
                    message = Message(
                        conversation_id=started.conversation_id,
                        role="assistant",
                        content=content,
                    )
                    session.add(message)
                    await session.flush()
                    run.assistant_message_id = message.id
                    reply = MessageView.model_validate(message)
                    if turn.artifact is not None:
                        reply.artifacts.append(
                            await save_artifact_version(
                                session,
                                started.conversation_id,
                                message.id,
                                turn.artifact,
                                turn.request.revision_target,
                            )
                        )
                run.status = outcome
                run.tool_error = turn.tool_error if outcome == "failed" else None
                run.provider_error = turn.provider_error if outcome == "failed" else None
                run.resolved_model = turn.resolved_model
                run.first_text_ms = turn.first_text_ms
                run.total_latency_ms = turn.elapsed_ms()
                run.steps = turn.step_records()
                if (analysis := turn.pending_csv_analysis) is not None:
                    run.csv_analysis = analysis.model_dump(mode="json")
                usage, cost = turn.step_metrics()
                if turn.result is not None:
                    usage = usage or turn.result.usage
                    cost = cost or turn.result.cost
                run.usage = usage.model_dump(mode="json") if usage else None
                run.cost = cost.model_dump(mode="json") if cost else None
                run.finished_at = datetime.now(UTC)
            elif run.status == "completed":
                # A retry can see a commit whose acknowledgement was lost.
                assert run.assistant_message_id is not None
                saved = await session.get(Message, run.assistant_message_id)
                assert saved is not None
                reply = MessageView.model_validate(saved)
                versions = await session.scalars(
                    artifact_versions_for(started.conversation_id).where(
                        ArtifactVersion.message_id == saved.id
                    )
                )
                reply.artifacts.extend(
                    ArtifactVersionView.model_validate(version) for version in versions
                )
            details = ModelRunView.model_validate(run)

        turn.settled = True
        logger.info("Model run %s %s", started.run_id, details.status)
        assert details.status != "running"
        return RunFinished(type=details.status, run_id=started.run_id, run=details, message=reply)

    async def live_stream(self, turn: ActiveTurn) -> AsyncGenerator[ReplyEvent, None]:
        # Step writes can happen while the provider is still waiting for the next event.
        send, receive = create_memory_object_stream[ReplyEvent](16)

        async def publish_steps(event: RunStepsChanged) -> None:
            await send.send(event)

        async def forward() -> None:
            async with send, aclosing(self.stream(turn, publish_steps=publish_steps)) as events:
                async for event in events:
                    await send.send(event)

        async with receive, create_task_group() as tasks:
            tasks.start_soon(forward)
            try:
                async for event in receive:
                    yield event
            finally:
                tasks.cancel_scope.cancel()

    async def stream(
        self,
        turn: ActiveTurn,
        *,
        publish_steps: Callable[[RunStepsChanged], Awaitable[None]] | None = None,
    ) -> AsyncGenerator[ReplyEvent, None]:
        started = turn.started
        yield started
        turn.started_at = monotonic()
        outcome: Outcome = "interrupted"
        tool_action: ToolAction | None = None

        async def publish_activity() -> None:
            if publish_steps is not None:
                await publish_steps(RunStepsChanged(run_id=started.run_id, steps=turn.steps.copy()))

        async def record_step(step: RunStep, analysis: CsvAnalysisDetails | None) -> None:
            await self.record_step(turn, step, analysis)
            await publish_activity()

        provider_stream = turn.provider.stream(replace(turn.request, record_step=record_step))
        try:
            try:
                while (event := await turn.next_event(provider_stream)) is not None:
                    if isinstance(event, GenerationStarted):
                        turn.resolved_model = event.resolved_model
                    elif isinstance(event, GenerationDelta):
                        if event.text:
                            if turn.first_text_ms is None:
                                turn.first_text_ms = turn.elapsed_ms()
                            yield TextDelta(run_id=started.run_id, text=event.text)
                    elif isinstance(event, GenerationReasoningSummary):
                        if turn.steps and turn.steps[-1].kind in PROVIDER_REQUEST_STEPS:
                            step = turn.steps[-1]
                            turn.steps[-1] = step.model_copy(
                                update={"reasoning_summary": event.text}
                            )
                            yield RunReasoningSummary(
                                run_id=started.run_id,
                                step_index=len(turn.steps) - 1,
                                text=event.text,
                            )
                    elif isinstance(event, GenerationToolStarted):
                        if tool_action != event.action:
                            tool_action = event.action
                            if tool_action in ("create", "revise") and turn.mark_artifact_action(
                                tool_action
                            ):
                                await self.persist_steps(turn)
                                await publish_activity()
                            yield ToolStarted(run_id=started.run_id, action=tool_action)
                    elif isinstance(event, GenerationMetrics):
                        turn.result = GenerationFinished(
                            text=None, usage=event.usage, cost=event.cost
                        )
                    else:
                        turn.result = event
                        turn.provider_error = event.provider_error
                        turn.resolved_model = event.resolved_model or turn.resolved_model
                        accept_tool_result(turn, event)
                        if isinstance(turn.artifact, HtmlArtifactInput) and tool_action is None:
                            tool_action = (
                                "revise"
                                if isinstance(turn.artifact, HtmlRevisionInput)
                                else "create"
                            )
                            turn.mark_artifact_action(tool_action)
                            yield ToolStarted(run_id=started.run_id, action=tool_action)
                        assert turn.result is not None
                        if (
                            turn.tool_error is None
                            and turn.provider_error is None
                            and (turn.result.text or turn.artifact is not None)
                        ):
                            outcome = "completed"
                        else:
                            outcome = "failed"
                        if outcome == "completed" and event.text and turn.first_text_ms is None:
                            turn.first_text_ms = turn.elapsed_ms()
                        break
            finally:
                with CancelScope(shield=True):
                    await provider_stream.aclose()
        except ResponseAuthorizationError as error:
            turn.authorization_error = error
            turn.tool_error = str(error)
            outcome = "failed"
        except DailyLimitReached as error:
            turn.tool_error = str(error)
            outcome = "failed"
        except Exception as exc:  # noqa: BLE001
            # Record failures from any provider. Log only the exception type.
            logger.warning("Model run %s provider error (%s)", started.run_id, type(exc).__name__)
            if isinstance(exc, OpenAIError):
                turn.provider_error = provider_failure(exc)
            if tool_action is not None and turn.tool_error is None:
                if tool_action == "summarize_csv":
                    turn.tool_error = (
                        "Could not summarize the CSV results. Retry to use the saved analysis."
                    )
                elif tool_action == "analyze_csv":
                    turn.tool_error = "The provider did not complete the CSV reply."
                elif (file_format := file_tool_format(tool_action)) is not None:
                    turn.tool_error = f"Could not complete {FILE_LABELS[file_format]} generation."
                else:
                    turn.tool_error = REVISION_ERROR if tool_action == "revise" else ARTIFACT_ERROR
            outcome = "failed"

        if turn.stop_requested:
            outcome = "cancelled"
        with CancelScope(shield=True):
            try:
                finished = await self.finish(turn, outcome)
            except (SQLAlchemyError, RevisionConflict) as exc:
                if outcome != "completed" or turn.artifact is None:
                    raise
                logger.warning(
                    "Model run %s artifact save error (%s)", started.run_id, type(exc).__name__
                )
                if isinstance(turn.artifact, FileExport):
                    turn.tool_error = f"Could not save the {FILE_LABELS[turn.artifact.format]}."
                else:
                    turn.tool_error = (
                        REVISION_ERROR
                        if isinstance(turn.artifact, HtmlRevisionInput)
                        else ARTIFACT_ERROR
                    )
                finished = await self.finish(turn, "failed")
        yield finished
