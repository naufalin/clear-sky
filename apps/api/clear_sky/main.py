import asyncio
import os
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from functools import partial
from typing import Annotated
from uuid import UUID

import httpx2
from fastapi import Depends, FastAPI, Query, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse
from fastapi.sse import EventSourceResponse
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.comparisons import Comparisons, ComparisonTurn
from clear_sky.config import database_url, preview_library_hosts
from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.generation import GenerationProvider, ProviderId
from clear_sky.model_discovery import CatalogSource, discover_openai, discover_openrouter
from clear_sky.openai_provider import OpenAIProvider
from clear_sky.openrouter_provider import OPENROUTER_BASE_URL, OpenRouterProvider
from clear_sky.providers import configured_provider
from clear_sky.schemas import (
    CatalogGroup,
    CatalogModel,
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


def create_app(
    provider: GenerationProvider | None = None, *, openrouter_http: httpx2.AsyncClient | None = None
) -> FastAPI:
    library_hosts = preview_library_hosts()
    policy = preview_policy(library_hosts)
    active_provider = (
        configured_provider(library_hosts, discover_models=True) if provider is None else provider
    )
    sources: dict[ProviderId, CatalogSource] = {}
    if isinstance(active_provider, OpenAIProvider) and not active_provider.models:
        sources[active_provider.id] = CatalogSource(
            active_provider, partial(discover_openai, active_provider.client)
        )

    additional_providers: tuple[GenerationProvider, ...] = ()
    openrouter_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    if openrouter_key:
        if openrouter_http is None:
            openrouter_http = httpx2.AsyncClient(timeout=httpx2.Timeout(90, connect=10))
        openrouter = OpenRouterProvider(
            AsyncOpenAI(
                api_key=openrouter_key,
                base_url=OPENROUTER_BASE_URL,
                max_retries=0,
                http_client=openrouter_http,
            ),
            library_hosts=library_hosts,
        )

        def configure_router_models(models: tuple[CatalogModel, ...]) -> None:
            openrouter.tool_models = frozenset(model.id for model in models if model.supports_tools)

        sources[openrouter.id] = CatalogSource(
            openrouter,
            partial(discover_openrouter, openrouter_http, openrouter_key),
            on_refresh=configure_router_models,
        )
        additional_providers = (openrouter,)

    async def refresh_models(provider: GenerationProvider) -> None:
        if (source := sources.get(provider.id)) is not None:
            await source.read()

    engine = create_async_engine(database_url(), hide_parameters=True)
    conversations = Conversations(
        async_sessionmaker(engine, expire_on_commit=False),
        active_provider,
        additional_providers=additional_providers,
        refresh_models=refresh_models,
    )
    comparisons = Comparisons(conversations)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with AsyncExitStack() as stack:
            stack.push_async_callback(engine.dispose)
            for item in conversations.providers.values():
                stack.push_async_callback(item.close)
            await conversations.interrupt_previous_runs()
            yield

    async def catalog_group(provider: GenerationProvider) -> CatalogGroup:
        if (source := sources.get(provider.id)) is not None:
            return await source.read()
        models = tuple(
            CatalogModel(
                id=model,
                name=model,
                supports_tools=provider.supports_tools_for(model),
                supports_reasoning=bool(provider.reasoning_options(model)),
            )
            for model in provider.models
        )
        return CatalogGroup(
            provider_id=provider.id,
            provider=provider.name,
            status="ready",
            selectable=True,
            tools_enabled=any(model.supports_tools is True for model in models),
            models=models,
        )

    app = FastAPI(title="Clear Sky", lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])

    @app.get("/api/models")
    async def list_models(response: Response) -> ModelCatalog:
        response.headers["Cache-Control"] = "no-store"
        groups = tuple(
            await asyncio.gather(*(catalog_group(p) for p in conversations.providers.values()))
        )
        models = tuple(model.id for model in groups[0].models)
        reasoning = {}
        for model in models:
            if options := active_provider.reasoning_options(model):
                configured = active_provider.settings_for(model).get("reasoning_effort")
                default = next((option for option in options if option == configured), None)
                reasoning[model] = ReasoningOptions(efforts=options, default=default)
        return ModelCatalog(
            provider_id=active_provider.id,
            provider=active_provider.name,
            models=models,
            reasoning=reasoning,
            groups=groups,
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
