import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Literal

import httpx2
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel

from clear_sky.generation import GenerationProvider
from clear_sky.openai_provider import REASONING_OPTIONS
from clear_sky.openrouter_provider import OPENROUTER_BASE_URL
from clear_sky.schemas import CatalogGroup, CatalogModel

CATALOG_TTL = 300
RETRY_TTL = 30
REQUEST_TIMEOUT = 4
OPENROUTER_MODELS_URL = f"{OPENROUTER_BASE_URL}/models/user"
logger = logging.getLogger(__name__)


class CatalogSource:
    def __init__(
        self,
        provider: GenerationProvider,
        fetch: Callable[[], Awaitable[tuple[CatalogModel, ...]]],
        *,
        on_refresh: Callable[[tuple[CatalogModel, ...]], None] | None = None,
    ) -> None:
        self.provider = provider
        self.fetch = fetch
        self.on_refresh = on_refresh
        self.models: tuple[CatalogModel, ...] = ()
        self.status: Literal["ready", "stale", "unavailable"] = "unavailable"
        self.expires = 0.0
        self.lock = asyncio.Lock()

    async def read(self) -> CatalogGroup:
        loop = asyncio.get_running_loop()
        async with self.lock:
            if loop.time() >= self.expires:
                try:
                    async with asyncio.timeout(REQUEST_TIMEOUT):
                        self.models = await self.fetch()
                except (OpenAIError, httpx2.HTTPError, TimeoutError, ValueError) as error:
                    logger.warning(
                        "%s model discovery failed (%s)", self.provider.name, type(error).__name__
                    )
                    self.status = "stale" if self.status != "unavailable" else "unavailable"
                    self.expires = loop.time() + RETRY_TTL
                else:
                    self.provider.models = tuple(model.id for model in self.models)
                    if self.on_refresh is not None:
                        self.on_refresh(self.models)
                    self.status = "ready"
                    self.expires = loop.time() + CATALOG_TTL
            return CatalogGroup(
                provider_id=self.provider.id,
                provider=self.provider.name,
                selectable=bool(self.models),
                tools_enabled=any(
                    self.provider.supports_tools_for(model.id) for model in self.models
                ),
                status=self.status,
                models=self.models,
            )


async def discover_openai(client: AsyncOpenAI) -> tuple[CatalogModel, ...]:
    today = datetime.now(UTC).date().isoformat()
    available = {
        model.id
        async for model in client.models.list()
        if model.shutdown_date is None or model.shutdown_date > today
    }
    # The list endpoint does not report Responses API or function calling support.
    ordered = ("gpt-6-luna", *(model for model in REASONING_OPTIONS if model != "gpt-6-luna"))
    return tuple(
        CatalogModel(
            id=model,
            name=model,
            supports_tools=True,
            supports_reasoning=True,
            supports_responses=True,
        )
        for model in ordered
        if model in available
    )


class OpenRouterArchitecture(BaseModel):
    input_modalities: list[str] | None = None
    output_modalities: list[str] | None = None


class OpenRouterModel(BaseModel):
    id: str
    name: str
    supported_parameters: list[str] | None = None
    endpoints: list[str] | None = None
    architecture: OpenRouterArchitecture | None = None

    def supports_text_chat(self) -> bool:
        if self.endpoints is not None and "/api/v1/chat/completions" not in self.endpoints:
            return False
        if self.architecture is None:
            return True
        return all(
            modalities is None or "text" in modalities
            for modalities in (
                self.architecture.input_modalities,
                self.architecture.output_modalities,
            )
        )


class OpenRouterModels(BaseModel):
    data: list[OpenRouterModel]


async def discover_openrouter(client: httpx2.AsyncClient, key: str) -> tuple[CatalogModel, ...]:
    response = await client.get(OPENROUTER_MODELS_URL, headers={"Authorization": f"Bearer {key}"})
    response.raise_for_status()
    catalog = OpenRouterModels.model_validate_json(response.content)
    models: dict[str, CatalogModel] = {}
    for model in catalog.data:
        if not 0 < len(model.id) <= 128 or not model.supports_text_chat():
            continue
        parameters = model.supported_parameters
        models[model.id] = CatalogModel(
            id=model.id,
            name=model.name,
            supports_tools=(
                {"tools", "tool_choice"}.issubset(parameters) if parameters is not None else None
            ),
            supports_reasoning=(
                any(parameter in parameters for parameter in ("reasoning", "include_reasoning"))
                if parameters is not None
                else None
            ),
            supports_responses=(
                "/api/v1/responses" in model.endpoints if model.endpoints is not None else None
            ),
        )
    return tuple(sorted(models.values(), key=lambda model: (model.name.casefold(), model.id)))
