import logging
import os
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse
from fastapi.sse import EventSourceResponse
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.config import database_url, openai_models
from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.generation import DeterministicProvider, GenerationProvider
from clear_sky.openai_provider import OpenAIProvider
from clear_sky.schemas import ConversationView, ModelCatalog, ModelRunRecord, ReplyEvent, SendMessage


# The response policy also protects the HTML when opened outside the app's iframe.
PREVIEW_POLICY = "; ".join((
    "sandbox allow-scripts",
    "default-src 'none'",
    "script-src 'unsafe-inline'",
    "style-src 'unsafe-inline'",
    "img-src data: blob:",
    "font-src data:",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors 'self'",
))


def configured_provider() -> GenerationProvider:
    name = os.environ.get("CLEAR_SKY_PROVIDER", "deterministic")
    if name == "deterministic":
        return DeterministicProvider()
    if name != "openai":
        raise ValueError("Set CLEAR_SKY_PROVIDER to deterministic or openai.")
    key = os.environ.get("OPENAI_API_KEY")
    if not key:
        raise ValueError("Set OPENAI_API_KEY to use the OpenAI provider.")
    models = openai_models()
    logging.getLogger("openai").setLevel(logging.WARNING)
    return OpenAIProvider(
        AsyncOpenAI(api_key=key, base_url="https://api.openai.com/v1", max_retries=0), models
    )


def create_app(provider: GenerationProvider) -> FastAPI:
    engine = create_async_engine(database_url(), hide_parameters=True)
    conversations = Conversations(async_sessionmaker(engine, expire_on_commit=False), provider)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            await conversations.interrupt_previous_runs()
            yield
        finally:
            try:
                await provider.close()
            finally:
                await engine.dispose()

    app = FastAPI(title="Clear Sky", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/api/models")
    async def list_models() -> ModelCatalog:
        return ModelCatalog(provider=provider.name, models=provider.models)

    @app.get("/api/conversations/{conversation_id}")
    async def read_conversation(conversation_id: UUID) -> ConversationView:
        return await conversations.read(conversation_id)

    @app.get(
        "/api/conversations/{conversation_id}/artifact-versions/{version_id}/preview",
        response_class=HTMLResponse,
    )
    async def preview_artifact(conversation_id: UUID, version_id: UUID) -> HTMLResponse:
        html = await conversations.read_artifact_html(conversation_id, version_id)
        return HTMLResponse(
            html,
            headers={
                "Content-Security-Policy": PREVIEW_POLICY,
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/model-runs/{run_id}")
    async def read_run(run_id: UUID) -> ModelRunRecord:
        return await conversations.read_run(run_id)

    @app.post("/api/model-runs/{run_id}/cancel", status_code=202)
    async def cancel_run(run_id: UUID) -> Response:
        conversations.stop(run_id)
        return Response(status_code=202)

    async def pending_turn(body: SendMessage) -> AsyncIterator[ActiveTurn]:
        turn = await conversations.begin(body)
        try:
            yield turn
        finally:
            await conversations.cleanup(turn)

    @app.post("/api/conversations/stream", response_class=EventSourceResponse)
    async def stream_reply(
        turn: Annotated[ActiveTurn, Depends(pending_turn, scope="request")],
    ) -> AsyncIterator[ReplyEvent]:
        async with aclosing(conversations.stream(turn)) as stream:
            async for event in stream:
                yield event

    return app


app = create_app(configured_provider())
