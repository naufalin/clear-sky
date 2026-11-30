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

from clear_sky.config import database_url, openai_models, preview_library_hosts
from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.generation import DeterministicProvider, GenerationProvider
from clear_sky.openai_provider import OpenAIProvider
from clear_sky.schemas import ConversationView, ModelCatalog, ModelRunRecord, ReplyEvent, SendMessage


def preview_policy(library_hosts: tuple[str, ...]) -> str:
    sources = " ".join(f"https://{host}" for host in library_hosts)
    # The response policy also protects direct opens outside the iframe.
    return "; ".join((
        "sandbox allow-scripts",
        "default-src 'none'",
        f"script-src 'unsafe-inline' {sources}",
        f"style-src 'unsafe-inline' {sources}",
        "connect-src 'none'",
        "worker-src 'none'",
        "img-src data: blob:",
        "font-src data:",
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'self'",
    ))


def configured_provider(library_hosts: tuple[str, ...]) -> GenerationProvider:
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
        AsyncOpenAI(api_key=key, base_url="https://api.openai.com/v1", max_retries=0),
        models,
        library_hosts=library_hosts,
    )


def create_app(provider: GenerationProvider | None = None) -> FastAPI:
    library_hosts = preview_library_hosts()
    policy = preview_policy(library_hosts)
    active_provider = configured_provider(library_hosts) if provider is None else provider
    engine = create_async_engine(database_url(), hide_parameters=True)
    conversations = Conversations(async_sessionmaker(engine, expire_on_commit=False), active_provider)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            await conversations.interrupt_previous_runs()
            yield
        finally:
            try:
                await active_provider.close()
            finally:
                await engine.dispose()

    app = FastAPI(title="Clear Sky", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/api/models")
    async def list_models() -> ModelCatalog:
        return ModelCatalog(provider=active_provider.name, models=active_provider.models)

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
                "Content-Security-Policy": policy,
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


app = create_app()
