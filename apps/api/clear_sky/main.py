from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, Query, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.sse import EventSourceResponse
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.comparisons import Comparisons, ComparisonTurn
from clear_sky.config import database_url, preview_library_hosts
from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.generation import GenerationProvider
from clear_sky.providers import configured_provider
from clear_sky.schemas import (
    ComparisonEvent,
    ComparisonSummary,
    ComparisonView,
    ConversationSummary,
    ConversationView,
    ModelCatalog,
    ModelRunRecord,
    ReasoningOptions,
    RenameConversation,
    ReplyEvent,
    RetryRun,
    SendComparison,
    SendMessage,
)


def preview_policy(library_hosts: tuple[str, ...]) -> str:
    sources = " ".join(f"https://{host}" for host in library_hosts)
    # The response policy also protects direct opens outside the iframe.
    return "; ".join(
        (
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
        )
    )


def create_app(provider: GenerationProvider | None = None) -> FastAPI:
    library_hosts = preview_library_hosts()
    policy = preview_policy(library_hosts)
    active_provider = configured_provider(library_hosts) if provider is None else provider
    engine = create_async_engine(database_url(), hide_parameters=True)
    conversations = Conversations(
        async_sessionmaker(engine, expire_on_commit=False), active_provider
    )
    comparisons = Comparisons(conversations)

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
        reasoning = {}
        for model in active_provider.models:
            if options := active_provider.reasoning_options(model):
                configured = active_provider.settings_for(model).get("reasoning_effort")
                default = next((option for option in options if option == configured), None)
                reasoning[model] = ReasoningOptions(efforts=options, default=default)
        return ModelCatalog(
            provider=active_provider.name, models=active_provider.models, reasoning=reasoning
        )

    @app.get("/api/conversations")
    async def list_conversations(
        q: Annotated[str, Query(max_length=200)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ConversationSummary]:
        return await conversations.list_conversations(q.strip(), limit, offset)

    @app.get("/api/conversations/{conversation_id}")
    async def read_conversation(conversation_id: UUID) -> ConversationView:
        return await conversations.read(conversation_id)

    @app.patch("/api/conversations/{conversation_id}")
    async def rename_conversation(
        conversation_id: UUID, body: RenameConversation
    ) -> ConversationSummary:
        return await conversations.rename(conversation_id, body.title)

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

    @app.get(
        "/api/conversations/{conversation_id}/artifact-versions/{version_id}/source",
        response_class=PlainTextResponse,
    )
    async def artifact_source(conversation_id: UUID, version_id: UUID) -> PlainTextResponse:
        html = await conversations.read_artifact_html(conversation_id, version_id)
        return PlainTextResponse(
            html, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        )

    @app.get("/api/model-runs/{run_id}")
    async def read_run(run_id: UUID, response: Response) -> ModelRunRecord:
        response.headers["Cache-Control"] = "no-store"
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

    async def pending_retry(run_id: UUID, body: RetryRun) -> AsyncIterator[ActiveTurn]:
        turn = await conversations.retry(run_id, body)
        try:
            yield turn
        finally:
            await conversations.cleanup(turn)

    @app.post("/api/model-runs/{run_id}/retry", response_class=EventSourceResponse)
    async def retry_reply(
        turn: Annotated[ActiveTurn, Depends(pending_retry, scope="request")],
    ) -> AsyncIterator[ReplyEvent]:
        async with aclosing(conversations.stream(turn)) as stream:
            async for event in stream:
                yield event

    @app.post("/api/conversations/stream", response_class=EventSourceResponse)
    async def stream_reply(
        turn: Annotated[ActiveTurn, Depends(pending_turn, scope="request")],
    ) -> AsyncIterator[ReplyEvent]:
        async with aclosing(conversations.stream(turn)) as stream:
            async for event in stream:
                yield event

    @app.get("/api/comparisons")
    async def list_comparisons(
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ComparisonSummary]:
        return await comparisons.list(limit, offset)

    @app.get("/api/comparisons/{comparison_id}")
    async def read_comparison(comparison_id: UUID) -> ComparisonView:
        return await comparisons.read(comparison_id)

    async def pending_comparison(body: SendComparison) -> AsyncIterator[ComparisonTurn]:
        turn = await comparisons.begin(body)
        try:
            yield turn
        finally:
            await comparisons.cleanup(turn)

    @app.post("/api/comparisons/stream", response_class=EventSourceResponse)
    async def stream_comparison(
        turn: Annotated[ComparisonTurn, Depends(pending_comparison, scope="request")],
    ) -> AsyncIterator[ComparisonEvent]:
        async with aclosing(comparisons.stream(turn)) as stream:
            async for event in stream:
                yield event

    return app


app = create_app()
