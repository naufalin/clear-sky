import asyncio
import math
import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from datetime import UTC, datetime
from functools import partial
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Annotated
from urllib.parse import quote, urlsplit
from uuid import UUID

import httpx2
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.sse import EventSourceResponse
from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.accounts import normalize_username
from clear_sky.auth import Authentication, Login, PrivateApiCache, SignedIn, current_account
from clear_sky.comparisons import Comparisons, ComparisonTurn
from clear_sky.config import daily_request_limit, database_url, preview_library_hosts, public_origin
from clear_sky.conversations import ActiveTurn, Conversations
from clear_sky.file_export import FILE_MEDIA_TYPES
from clear_sky.generation import GenerationProvider, ProviderId
from clear_sky.mcp_client import McpClient, McpTool
from clear_sky.mcp_settings import McpServerView, McpSettings, SaveMcpServer, TestMcpConnection
from clear_sky.model_discovery import CatalogSource, discover_openai, discover_openrouter
from clear_sky.openai_provider import OpenAIProvider
from clear_sky.openrouter_provider import OPENROUTER_BASE_URL, OpenRouterProvider
from clear_sky.provider_settings import (
    ProviderSettings,
    ProviderSettingsView,
    ProviderView,
    SaveProvider,
    TestProvider,
    discover_chat_models,
)
from clear_sky.provider_settings import (
    catalog as custom_catalog,
)
from clear_sky.providers import configured_provider
from clear_sky.request_quota import DailyLimitReached, ProviderUsage, RequestQuota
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

User = Annotated[SignedIn, Depends(current_account)]


def require_owner(user: User) -> None:
    if not user.is_owner:
        raise HTTPException(403, "Only the owner can manage these settings.")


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
    provider: GenerationProvider | None = None,
    *,
    openrouter_http: httpx2.AsyncClient | None = None,
    custom_http: httpx2.AsyncClient | None = None,
    mcp_transport: httpx2.AsyncBaseTransport | None = None,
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
            openrouter.reasoning_models = frozenset(
                model.id for model in models if model.supports_reasoning
            )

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
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    if custom_http is None:
        custom_http = httpx2.AsyncClient(
            timeout=httpx2.Timeout(90, connect=10),
            follow_redirects=False,
            trust_env=False,
            cookies=CookieJar(policy=DefaultCookiePolicy(allowed_domains=[])),
        )
    subq_key = os.environ.get("SUBQ_API_KEY", "").strip()
    settings = ProviderSettings(sessions, custom_http, subq_key, library_hosts=library_hosts)
    mcp_settings = McpSettings(sessions, McpClient(mcp_transport), settings.cipher)
    if subq_key:
        subq = settings.subq()
        subq_provider = settings.chat_provider(subq, subq_key)
        sources[subq.id] = CatalogSource(
            subq_provider, partial(discover_chat_models, custom_http, subq.base_url, subq_key)
        )
        additional_providers += (subq_provider,)

    quota = RequestQuota(sessions, daily_request_limit())
    conversations = Conversations(
        sessions,
        active_provider,
        additional_providers=additional_providers,
        refresh_models=refresh_models,
        quota=quota,
        custom_provider=settings.runnable,
        mcp_settings=mcp_settings,
    )
    comparisons = Comparisons(conversations)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
        async with AsyncExitStack() as stack:
            stack.push_async_callback(engine.dispose)
            stack.push_async_callback(settings.http.aclose)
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
    origin = public_origin()
    trusted_host = urlsplit(origin).hostname if origin else None
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=[trusted_host] if trusted_host else ["127.0.0.1", "localhost"],
    )
    app.add_middleware(PrivateApiCache)
    owner_username = os.environ.get("CLEAR_SKY_OWNER_USERNAME", "").strip()
    auth = Authentication(
        sessions, origin, normalize_username(owner_username) if owner_username else None
    )
    app.state.auth = auth
    api = APIRouter(prefix="/api", dependencies=[Depends(current_account)])

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError) -> Response:
        if request.url.path.startswith("/api/provider-settings"):
            return JSONResponse({"detail": "Check the provider settings."}, status_code=422)
        if request.url.path.startswith("/api/mcp-servers"):
            return JSONResponse({"detail": "Check the MCP server settings."}, status_code=422)
        return await request_validation_exception_handler(request, error)

    @app.exception_handler(DailyLimitReached)
    async def daily_limit_reached(_: Request, error: DailyLimitReached) -> JSONResponse:
        seconds = max(1, math.ceil((error.resets_at - datetime.now(UTC)).total_seconds()))
        return JSONResponse(
            {"detail": str(error)}, status_code=429, headers={"Retry-After": str(seconds)}
        )

    @app.post("/api/session")
    async def login(body: Login, request: Request, response: Response) -> SignedIn:
        return await auth.login(body, request, response)

    @app.get("/api/session")
    async def read_session(user: User) -> SignedIn:
        return user

    @app.delete("/api/session", status_code=204, response_class=Response)
    async def logout(request: Request, response: Response) -> None:
        await auth.logout(request, response)

    @api.get("/usage")
    async def read_usage(user: User) -> ProviderUsage:
        return await quota.read(user.id)

    @api.get("/provider-settings", dependencies=[Depends(require_owner)])
    async def list_provider_settings() -> ProviderSettingsView:
        managed = [settings.subq()] if subq_key else []
        return ProviderSettingsView(
            can_save=settings.cipher is not None,
            providers=managed + await settings.saved(),
        )

    @api.post("/provider-settings/test", dependencies=[Depends(require_owner)])
    async def test_provider_settings(body: TestProvider) -> tuple[CatalogModel, ...]:
        return await settings.test(body)

    @api.post("/provider-settings", status_code=201, dependencies=[Depends(require_owner)])
    async def add_provider(body: SaveProvider) -> ProviderView:
        return await settings.save(body)

    @api.put("/provider-settings/{connection_id}", dependencies=[Depends(require_owner)])
    async def edit_provider(connection_id: UUID, body: SaveProvider) -> ProviderView:
        return await settings.save(body, connection_id)

    @api.get("/mcp-servers", dependencies=[Depends(require_owner)])
    async def list_mcp_servers(user: User) -> list[McpServerView]:
        return await mcp_settings.servers(user.id)

    @api.post("/mcp-servers/test", dependencies=[Depends(require_owner)])
    async def test_mcp_server(body: TestMcpConnection, user: User) -> list[McpTool]:
        return await mcp_settings.test(body, user.id)

    @api.post("/mcp-servers", status_code=201, dependencies=[Depends(require_owner)])
    async def add_mcp_server(body: SaveMcpServer, user: User) -> McpServerView:
        return await mcp_settings.save(body, user.id)

    @api.put("/mcp-servers/{server_id}", dependencies=[Depends(require_owner)])
    async def edit_mcp_server(server_id: UUID, body: SaveMcpServer, user: User) -> McpServerView:
        return await mcp_settings.save(body, user.id, server_id)

    @api.get("/models")
    async def list_models(response: Response) -> ModelCatalog:
        response.headers["Cache-Control"] = "no-store"
        groups = tuple(
            await asyncio.gather(*(catalog_group(p) for p in conversations.providers.values()))
        )
        if settings.cipher is not None:
            groups += tuple(
                custom_catalog(item, selectable=True)
                for item in await settings.saved()
                if item.enabled and urlsplit(item.base_url).hostname in settings.hosts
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

    @api.get("/conversations")
    async def list_conversations(
        user: User,
        q: Annotated[str, Query(max_length=200)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ConversationSummary]:
        return await conversations.list_conversations(q.strip(), limit, offset, owner_id=user.id)

    @api.get("/conversations/{conversation_id}")
    async def read_conversation(conversation_id: UUID, user: User) -> ConversationView:
        return await conversations.read(conversation_id, owner_id=user.id)

    @api.patch("/conversations/{conversation_id}")
    async def rename_conversation(
        conversation_id: UUID, body: RenameConversation, user: User
    ) -> ConversationSummary:
        return await conversations.rename(conversation_id, body.title, owner_id=user.id)

    @api.get(
        "/conversations/{conversation_id}/artifact-versions/{version_id}/preview",
        response_class=HTMLResponse,
    )
    async def preview_artifact(conversation_id: UUID, version_id: UUID, user: User) -> HTMLResponse:
        html = await conversations.read_artifact_html(conversation_id, version_id, owner_id=user.id)
        return HTMLResponse(
            html,
            headers={
                "Content-Security-Policy": policy,
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @api.get(
        "/conversations/{conversation_id}/artifact-versions/{version_id}/source",
        response_class=PlainTextResponse,
    )
    async def artifact_source(
        conversation_id: UUID, version_id: UUID, user: User
    ) -> PlainTextResponse:
        html = await conversations.read_artifact_html(conversation_id, version_id, owner_id=user.id)
        return PlainTextResponse(
            html, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        )

    @api.get("/conversations/{conversation_id}/artifact-versions/{version_id}/download")
    async def download_artifact(conversation_id: UUID, version_id: UUID, user: User) -> Response:
        file = await conversations.read_artifact_file(conversation_id, version_id, owner_id=user.id)
        filename = quote(file.filename, safe="")
        suffix = file.format
        return Response(
            file.data,
            media_type=FILE_MEDIA_TYPES[suffix],
            headers={
                "Content-Disposition": f"attachment; filename=download.{suffix}; filename*=UTF-8''{filename}",
                "Cache-Control": "private, no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @api.get("/model-runs/{run_id}")
    async def read_run(run_id: UUID, response: Response, user: User) -> ModelRunRecord:
        response.headers["Cache-Control"] = "no-store"
        return await conversations.read_run(run_id, owner_id=user.id)

    @api.post("/model-runs/{run_id}/cancel", status_code=202)
    async def cancel_run(run_id: UUID, user: User) -> Response:
        await conversations.cancel(run_id, owner_id=user.id)
        return Response(status_code=202)

    async def pending_turn(body: SendMessage, user: User) -> AsyncIterator[ActiveTurn]:
        turn = await conversations.begin(body, owner_id=user.id, allow_mcp=user.is_owner)
        try:
            yield turn
        finally:
            await conversations.cleanup(turn)

    async def pending_retry(run_id: UUID, body: RetryRun, user: User) -> AsyncIterator[ActiveTurn]:
        turn = await conversations.retry(run_id, body, owner_id=user.id, allow_mcp=user.is_owner)
        try:
            yield turn
        finally:
            await conversations.cleanup(turn)

    @api.post("/model-runs/{run_id}/retry", response_class=EventSourceResponse)
    async def retry_reply(
        turn: Annotated[ActiveTurn, Depends(pending_retry, scope="request")],
    ) -> AsyncIterator[ReplyEvent]:
        async with aclosing(conversations.live_stream(turn)) as stream:
            async for event in stream:
                yield event

    @api.post("/conversations/stream", response_class=EventSourceResponse)
    async def stream_reply(
        turn: Annotated[ActiveTurn, Depends(pending_turn, scope="request")],
    ) -> AsyncIterator[ReplyEvent]:
        async with aclosing(conversations.live_stream(turn)) as stream:
            async for event in stream:
                yield event

    @api.get("/comparisons")
    async def list_comparisons(
        user: User,
        limit: Annotated[int, Query(ge=1, le=100)] = 30,
        offset: Annotated[int, Query(ge=0)] = 0,
    ) -> list[ComparisonSummary]:
        return await comparisons.list(limit, offset, owner_id=user.id)

    @api.get("/comparisons/{comparison_id}")
    async def read_comparison(comparison_id: UUID, user: User) -> ComparisonView:
        return await comparisons.read(comparison_id, owner_id=user.id)

    async def pending_comparison(body: SendComparison, user: User) -> AsyncIterator[ComparisonTurn]:
        turn = await comparisons.begin(body, owner_id=user.id, allow_mcp=user.is_owner)
        try:
            yield turn
        finally:
            await comparisons.cleanup(turn)

    @api.post("/comparisons/stream", response_class=EventSourceResponse)
    async def stream_comparison(
        turn: Annotated[ComparisonTurn, Depends(pending_comparison, scope="request")],
    ) -> AsyncIterator[ComparisonEvent]:
        async with aclosing(comparisons.stream(turn)) as stream:
            async for event in stream:
                yield event

    app.include_router(api)
    return app


app = create_app()
