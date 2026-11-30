import logging
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import UTC, datetime
from time import monotonic
from typing import Literal
from uuid import UUID

from anyio import CancelScope
from fastapi import HTTPException
from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import defer

from clear_sky.artifact_tool import HTML_TOOL_NAME, HtmlArtifactInput
from clear_sky.generation import (
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationProvider,
    GenerationRequest,
    GenerationStarted,
    PromptMessage,
)
from clear_sky.models import Artifact, ArtifactVersion, Conversation, Message, ModelRun
from clear_sky.schemas import (
    ArtifactVersionView,
    ConversationView,
    MessageView,
    ModelRunRecord,
    ModelRunView,
    ReplyEvent,
    RunFinished,
    RunStarted,
    SendMessage,
    TextDelta,
)

logger = logging.getLogger("uvicorn.error").getChild("clear_sky")
Outcome = Literal["completed", "failed", "cancelled", "interrupted"]
ARTIFACT_ERROR = "Could not create the HTML artifact."


def artifact_versions_for(conversation_id: UUID) -> Select[ArtifactVersion]:
    return (
        select(ArtifactVersion)
        .join(Artifact, ArtifactVersion.artifact_id == Artifact.id)
        .options(defer(ArtifactVersion.html))
        .where(Artifact.conversation_id == conversation_id)
        .order_by(ArtifactVersion.created_at, ArtifactVersion.id)
    )


@dataclass
class ActiveTurn:
    started: RunStarted
    request: GenerationRequest
    stop_requested: bool = False
    accepting_stop: bool = True
    provider_scope: CancelScope | None = None
    started_at: float | None = None
    first_text_ms: int | None = None
    resolved_model: str | None = None
    result: GenerationFinished | None = None
    artifact: HtmlArtifactInput | None = None
    tool_error: str | None = None
    settled: bool = False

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


class Conversations:
    def __init__(
        self, sessions: async_sessionmaker[AsyncSession], provider: GenerationProvider
    ) -> None:
        self.sessions = sessions
        self.provider = provider
        self.active: dict[UUID, ActiveTurn] = {}

    async def interrupt_previous_runs(self) -> None:
        async with self.sessions.begin() as session:
            await session.execute(
                update(ModelRun)
                .where(ModelRun.status == "running")
                .values(status="interrupted", finished_at=func.now())
            )

    async def read(self, conversation_id: UUID) -> ConversationView:
        async with self.sessions() as session:
            # Read messages and model runs from the same database snapshot.
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
            if await session.get(Conversation, conversation_id) is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            runs = await session.scalars(
                select(ModelRun)
                .options(defer(ModelRun.input_messages))
                .where(ModelRun.conversation_id == conversation_id)
                .order_by(ModelRun.user_message_id, ModelRun.started_at)
            )
            messages = await session.scalars(
                select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
            )
            versions = await session.scalars(artifact_versions_for(conversation_id))
            attachments: dict[int, list[ArtifactVersionView]] = {}
            for version in versions:
                attachments.setdefault(version.message_id, []).append(
                    ArtifactVersionView.model_validate(version)
                )
            return ConversationView(
                id=conversation_id,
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

    async def read_artifact_html(self, conversation_id: UUID, version_id: UUID) -> str:
        async with self.sessions() as session:
            html = await session.scalar(
                select(ArtifactVersion.html)
                .join(Artifact, ArtifactVersion.artifact_id == Artifact.id)
                .where(ArtifactVersion.id == version_id, Artifact.conversation_id == conversation_id)
            )
            if html is None:
                raise HTTPException(status_code=404, detail="Artifact version not found.")
            return html

    async def read_run(self, run_id: UUID) -> ModelRunRecord:
        async with self.sessions() as session:
            run = await session.get(ModelRun, run_id)
            if run is None:
                raise HTTPException(status_code=404, detail="Model run not found.")
            return ModelRunRecord.model_validate(run)

    async def begin(self, body: SendMessage) -> ActiveTurn:
        model = self.provider.models[0] if body.model is None else body.model
        if model not in self.provider.models:
            raise HTTPException(status_code=422, detail="Select a configured model.")

        async with self.sessions.begin() as session:
            conversation_id = body.conversation_id
            if conversation_id is None:
                conversation = Conversation()
                session.add(conversation)
                await session.flush()
                conversation_id = conversation.id
            else:
                if await session.get(Conversation, conversation_id, with_for_update=True) is None:
                    raise HTTPException(status_code=404, detail="Conversation not found.")
                running = await session.scalar(
                    select(ModelRun.id).where(
                        ModelRun.conversation_id == conversation_id, ModelRun.status == "running"
                    )
                )
                if running is not None:
                    raise HTTPException(status_code=409, detail="Wait for the current reply.")

            message = Message(conversation_id=conversation_id, role="user", content=body.content)
            session.add(message)
            history = await session.scalars(
                select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
            )
            inputs = tuple(PromptMessage(role=item.role, content=item.content) for item in history)
            run = ModelRun(
                conversation_id=conversation_id,
                user_message_id=message.id,
                model=model,
                system_prompt=body.system_prompt,
                input_messages=[item.model_dump() for item in inputs],
                settings=dict(self.provider.settings),
                status="running",
            )
            session.add(run)
            await session.flush()
            turn = ActiveTurn(
                started=RunStarted(
                    run_id=run.id,
                    conversation_id=conversation_id,
                    message=MessageView.model_validate(message),
                    run=ModelRunView.model_validate(run),
                ),
                request=GenerationRequest(model=model, system_prompt=body.system_prompt, messages=inputs),
            )

        self.active[turn.started.run_id] = turn
        logger.info("Model run %s started", turn.started.run_id)
        return turn

    def stop(self, run_id: UUID) -> None:
        if (turn := self.active.get(run_id)) is not None:
            turn.stop()

    async def cleanup(self, turn: ActiveTurn) -> None:
        with CancelScope(shield=True):
            try:
                if not turn.settled:
                    await self.finish(turn, "cancelled" if turn.stop_requested else "interrupted")
            finally:
                self.active.pop(turn.started.run_id, None)

    async def finish(self, turn: ActiveTurn, outcome: Outcome) -> RunFinished:
        turn.accepting_stop = False
        started = turn.started
        reply = None
        async with self.sessions() as session, session.begin():
            run = await session.get(ModelRun, started.run_id, with_for_update=True)
            assert run is not None
            if run.status == "running":
                if outcome == "completed":
                    assert turn.result is not None
                    content = turn.result.text
                    if not content and turn.artifact is not None:
                        content = f"Created {turn.artifact.title}."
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
                        artifact = Artifact(conversation_id=started.conversation_id)
                        session.add(artifact)
                        await session.flush()
                        version = ArtifactVersion(
                            artifact_id=artifact.id,
                            message_id=message.id,
                            version=1,
                            title=turn.artifact.title,
                            html=turn.artifact.html,
                        )
                        session.add(version)
                        await session.flush()
                        reply.artifacts.append(ArtifactVersionView.model_validate(version))
                run.status = outcome
                run.tool_error = turn.tool_error if outcome == "failed" else None
                run.resolved_model = turn.resolved_model
                run.first_text_ms = turn.first_text_ms
                run.total_latency_ms = turn.elapsed_ms()
                if turn.result is not None:
                    run.usage = turn.result.usage.model_dump(mode="json") if turn.result.usage else None
                    run.cost = turn.result.cost.model_dump(mode="json") if turn.result.cost else None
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
                reply.artifacts.extend(ArtifactVersionView.model_validate(version) for version in versions)
            details = ModelRunView.model_validate(run)

        turn.settled = True
        logger.info("Model run %s %s", started.run_id, details.status)
        assert details.status != "running"
        return RunFinished(type=details.status, run_id=started.run_id, run=details, message=reply)

    async def stream(self, turn: ActiveTurn) -> AsyncGenerator[ReplyEvent, None]:
        started = turn.started
        yield started
        turn.started_at = monotonic()
        outcome: Outcome = "interrupted"
        provider_stream = self.provider.stream(turn.request)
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
                    else:
                        turn.result = event
                        turn.resolved_model = event.resolved_model or turn.resolved_model
                        if event.tool_failed:
                            turn.tool_error = ARTIFACT_ERROR
                        elif event.tool_calls:
                            try:
                                call, = event.tool_calls
                                if call.name != HTML_TOOL_NAME:
                                    raise ValueError("Unexpected tool.")
                                turn.artifact = HtmlArtifactInput.model_validate_json(call.arguments)
                            except ValueError:
                                logger.warning("Model run %s invalid HTML tool call", started.run_id)
                                turn.tool_error = ARTIFACT_ERROR
                        if turn.tool_error is None and (event.text or turn.artifact is not None):
                            outcome = "completed"
                        else:
                            outcome = "failed"
                        if outcome == "completed" and event.text and turn.first_text_ms is None:
                            turn.first_text_ms = turn.elapsed_ms()
                        break
            finally:
                with CancelScope(shield=True):
                    await provider_stream.aclose()
        except Exception as exc:
            logger.warning("Model run %s provider error (%s)", started.run_id, type(exc).__name__)
            outcome = "failed"

        if turn.stop_requested:
            outcome = "cancelled"
        with CancelScope(shield=True):
            try:
                finished = await self.finish(turn, outcome)
            except SQLAlchemyError as exc:
                if outcome != "completed" or turn.artifact is None:
                    raise
                logger.warning("Model run %s artifact save error (%s)", started.run_id, type(exc).__name__)
                turn.tool_error = ARTIFACT_ERROR
                finished = await self.finish(turn, "failed")
        yield finished
