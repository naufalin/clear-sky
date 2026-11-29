import logging
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from typing import Annotated, Literal
from uuid import UUID

from anyio import CancelScope
from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.sse import EventSourceResponse
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.config import database_url
from clear_sky.generation import DeterministicProvider, GenerationProvider, PromptMessage, Role
from clear_sky.models import Conversation, Message, ModelRun, RunStatus

logger = logging.getLogger(__name__)
engine = create_async_engine(database_url(), hide_parameters=True)
sessions = async_sessionmaker(engine, expire_on_commit=False)
provider: GenerationProvider = DeterministicProvider()


class MessageView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Role
    content: str


class ModelRunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    model: str
    status: RunStatus
    user_message_id: int
    assistant_message_id: int | None


class ConversationView(BaseModel):
    id: UUID
    messages: list[MessageView]
    model_runs: list[ModelRunView]


class SendMessage(BaseModel):
    conversation_id: UUID | None = None
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class RunStarted(BaseModel):
    type: Literal["start"] = "start"
    run_id: UUID
    conversation_id: UUID
    message: MessageView


class TextDelta(BaseModel):
    type: Literal["delta"] = "delta"
    run_id: UUID
    text: str


class RunCompleted(BaseModel):
    type: Literal["completed"] = "completed"
    run_id: UUID
    message: MessageView


class RunFailed(BaseModel):
    type: Literal["failed"] = "failed"
    run_id: UUID


@dataclass(frozen=True)
class PendingTurn:
    started: RunStarted
    history: list[PromptMessage]


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        async with sessions.begin() as session:
            await session.execute(
                update(ModelRun)
                .where(ModelRun.status == "running")
                .values(status="interrupted", finished_at=func.now())
            )
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="Clear Sky", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.get("/api/conversations/{conversation_id}")
async def read_conversation(conversation_id: UUID) -> ConversationView:
    async with sessions() as session:
        # Read messages and model runs from one database snapshot.
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        if await session.get(Conversation, conversation_id) is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        runs = await session.scalars(
            select(ModelRun)
            .where(ModelRun.conversation_id == conversation_id)
            .order_by(ModelRun.user_message_id, ModelRun.started_at)
        )
        messages = await session.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
        return ConversationView(
            id=conversation_id,
            messages=[MessageView.model_validate(message) for message in messages],
            model_runs=[ModelRunView.model_validate(run) for run in runs],
        )


async def begin_turn(body: SendMessage) -> PendingTurn:
    async with sessions.begin() as session:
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
        await session.flush()
        run = ModelRun(
            conversation_id=conversation_id,
            user_message_id=message.id,
            model=provider.model,
            status="running",
        )
        session.add(run)
        await session.flush()
        history = await session.scalars(
            select(Message).where(Message.conversation_id == conversation_id).order_by(Message.id)
        )
        return PendingTurn(
            started=RunStarted(
                run_id=run.id,
                conversation_id=conversation_id,
                message=MessageView.model_validate(message),
            ),
            history=[PromptMessage(item.role, item.content) for item in history],
        )


async def pending_turn(body: SendMessage) -> AsyncIterator[PendingTurn]:
    turn = await begin_turn(body)
    try:
        yield turn
    finally:
        with CancelScope(shield=True):
            async with sessions.begin() as session:
                await session.execute(
                    update(ModelRun)
                    .where(ModelRun.id == turn.started.run_id, ModelRun.status == "running")
                    .values(status="interrupted", finished_at=func.now())
                )


async def complete_turn(started: RunStarted, reply: str) -> MessageView:
    async with sessions.begin() as session:
        message = Message(conversation_id=started.conversation_id, role="assistant", content=reply)
        session.add(message)
        await session.flush()
        await session.execute(
            update(ModelRun)
            .where(ModelRun.id == started.run_id)
            .values(status="completed", assistant_message_id=message.id, finished_at=func.now())
        )
        return MessageView.model_validate(message)


@app.post("/api/conversations/stream", response_class=EventSourceResponse)
async def stream_reply(
    turn: Annotated[PendingTurn, Depends(pending_turn, scope="request")],
) -> AsyncIterator[RunStarted | TextDelta | RunCompleted | RunFailed]:
    started = turn.started
    yield started
    chunks: list[str] = []
    try:
        async with aclosing(provider.stream(turn.history)) as stream:
            async for text in stream:
                chunks.append(text)
                yield TextDelta(run_id=started.run_id, text=text)
        message = await complete_turn(started, "".join(chunks))
    except Exception as exc:
        logger.error("Model run %s failed (%s)", started.run_id, type(exc).__name__)
        async with sessions.begin() as session:
            await session.execute(
                update(ModelRun)
                .where(ModelRun.id == started.run_id, ModelRun.status == "running")
                .values(status="failed", finished_at=func.now())
            )
        yield RunFailed(run_id=started.run_id)
    else:
        yield RunCompleted(run_id=started.run_id, message=message)
