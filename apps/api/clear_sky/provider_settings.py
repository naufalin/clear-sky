import asyncio
import os
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx2
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from clear_sky.config import DEFAULT_PREVIEW_LIBRARY_HOSTS, DNS_LABEL
from clear_sky.custom_chat_provider import SUBQ_BASE_URL, SUBQ_DEFAULT_MODEL, CustomChatProvider
from clear_sky.generation import ProviderId
from clear_sky.models import CustomProviderConnection
from clear_sky.schemas import CatalogGroup, CatalogModel

MODEL_ID_PATTERN = r"^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,127}$"
MAX_CATALOG_BYTES = 2 * 1024 * 1024
ModelId = Annotated[str, StringConstraints(strip_whitespace=True, pattern=MODEL_ID_PATTERN)]
BaseUrl = Annotated[str, StringConstraints(strip_whitespace=True, max_length=512)]


class EndpointInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_url: BaseUrl
    api_key: SecretStr | None = None


class TestProvider(EndpointInput):
    connection_id: UUID | None = None


class SaveProvider(EndpointInput):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    models: Annotated[list[ModelId], Field(min_length=1, max_length=100)]
    tool_models: Annotated[list[ModelId], Field(max_length=100)] | None = None
    enabled: bool = True


class ProviderView(BaseModel):
    id: ProviderId
    name: str
    base_url: str
    models: list[str]
    tool_models: list[str]
    enabled: bool
    key_source: Literal["environment", "saved"]


class ProviderSettingsView(BaseModel):
    can_save: bool
    providers: list[ProviderView]


class DiscoveredModel(BaseModel):
    id: str
    name: str | None = None


class DiscoveredModels(BaseModel):
    data: list[DiscoveredModel]


def view(connection: CustomProviderConnection) -> ProviderView:
    return ProviderView(
        id=f"custom-{connection.id.hex}",
        name=connection.name,
        base_url=connection.base_url,
        models=connection.models,
        tool_models=connection.tool_models,
        enabled=connection.enabled,
        key_source="saved",
    )


def catalog(group: ProviderView, *, selectable: bool) -> CatalogGroup:
    return CatalogGroup(
        provider_id=group.id,
        provider=group.name,
        status="ready" if selectable else "unavailable",
        selectable=selectable,
        tools_enabled=bool(group.tool_models),
        models=tuple(
            CatalogModel(id=model, name=model, supports_tools=model in group.tool_models)
            for model in group.models
        ),
    )


async def discover_chat_models(
    http: httpx2.AsyncClient, base_url: str, key: str
) -> tuple[CatalogModel, ...]:
    async with asyncio.timeout(8):
        body = bytearray()
        async with http.stream(
            "GET", f"{base_url}/models", headers={"Authorization": f"Bearer {key}"}
        ) as response:
            response.raise_for_status()
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > MAX_CATALOG_BYTES:
                    raise ValueError("Provider catalog exceeded the byte limit.")
                body.extend(chunk)
        items = DiscoveredModels.model_validate_json(body).data
    models: dict[str, CatalogModel] = {}
    for item in items:
        if not re.fullmatch(MODEL_ID_PATTERN, item.id):
            continue
        if base_url == SUBQ_BASE_URL and not item.id.startswith("subq-savant-"):
            continue
        models[item.id] = CatalogModel(
            id=item.id, name=(item.name or item.id)[:128], supports_tools=base_url == SUBQ_BASE_URL
        )
    if base_url == SUBQ_BASE_URL and models:
        models = {
            SUBQ_DEFAULT_MODEL: CatalogModel(
                id=SUBQ_DEFAULT_MODEL, name=SUBQ_DEFAULT_MODEL, supports_tools=True
            ),
            **models,
        }
    return tuple(models.values())


class ProviderSettings:
    def __init__(
        self,
        sessions: async_sessionmaker[AsyncSession],
        http: httpx2.AsyncClient,
        subq_key: str,
        *,
        library_hosts: tuple[str, ...] = DEFAULT_PREVIEW_LIBRARY_HOSTS,
    ) -> None:
        self.sessions = sessions
        self.http = http
        self.subq_key = subq_key
        self.library_hosts = library_hosts
        self.hosts = {"api.subq.ai"}
        for host in os.environ.get("CLEAR_SKY_PROVIDER_HOSTS", "").lower().split(","):
            host = host.strip()
            if not host:
                continue
            parts = host.split(".")
            if (
                len(host) > 253
                or len(parts) < 2
                or parts[-1].isdigit()
                or not all(DNS_LABEL.fullmatch(part) for part in parts)
            ):
                raise ValueError("Use comma-separated DNS names in CLEAR_SKY_PROVIDER_HOSTS.")
            self.hosts.add(host)
        configured_key = os.environ.get("CLEAR_SKY_PROVIDER_ENCRYPTION_KEY", "").strip()
        try:
            self.cipher = Fernet(configured_key) if configured_key else None
        except ValueError:
            raise ValueError(
                "Set a valid Fernet key in CLEAR_SKY_PROVIDER_ENCRYPTION_KEY."
            ) from None

    def base_url(self, value: str) -> str:
        value = value.rstrip("/")
        # Only deployment-approved HTTPS origins. Reject redirects in the HTTP client.
        url = (
            urlsplit(value)
            if re.fullmatch(r"https://[a-zA-Z0-9.-]+(?::443)?(?:/[a-zA-Z0-9_.~-]+)*", value)
            else None
        )
        if (
            url is None
            or url.hostname not in self.hosts
            or {".", ".."}.intersection(url.path.split("/"))
        ):
            raise HTTPException(
                422, "Use an HTTPS base URL on a host listed in CLEAR_SKY_PROVIDER_HOSTS."
            )
        return f"https://{url.hostname}{url.path}"

    def key(self, body: EndpointInput, current: CustomProviderConnection | None) -> str:
        if body.api_key is not None:
            value = body.api_key.get_secret_value().strip()
            if re.fullmatch(r"[!-~]{1,2048}", value):
                return value
            raise HTTPException(422, "Enter a valid API key.")
        if current is None or self.base_url(body.base_url) != current.base_url:
            raise HTTPException(422, "Enter an API key for this base URL.")
        return self.decrypt(current)

    def decrypt(self, connection: CustomProviderConnection) -> str:
        if self.cipher is not None:
            try:
                return self.cipher.decrypt(connection.encrypted_key).decode()
            except InvalidToken:
                pass
        raise HTTPException(503, "Could not read the saved provider key. Check the encryption key.")

    def chat_provider(self, item: ProviderView, key: str) -> CustomChatProvider:
        return CustomChatProvider(
            self.http,
            base_url=item.base_url,
            key=key,
            provider_id=item.id,
            name=item.name,
            models=tuple(item.models),
            tool_models=frozenset(item.tool_models),
            library_hosts=self.library_hosts,
        )

    def subq(self) -> ProviderView:
        return ProviderView(
            id="subq",
            name="SubQ",
            base_url=SUBQ_BASE_URL,
            models=[SUBQ_DEFAULT_MODEL],
            tool_models=[SUBQ_DEFAULT_MODEL],
            enabled=bool(self.subq_key),
            key_source="environment",
        )

    async def saved(self) -> list[ProviderView]:
        async with self.sessions() as session:
            return [
                view(item)
                for item in await session.scalars(
                    select(CustomProviderConnection).order_by(
                        CustomProviderConnection.name, CustomProviderConnection.id
                    )
                )
            ]

    async def runnable(
        self, session: AsyncSession, provider_id: ProviderId
    ) -> CustomChatProvider | None:
        if not provider_id.startswith("custom-"):
            return None
        item = await session.get(CustomProviderConnection, UUID(hex=provider_id[7:]))
        if item is None or not item.enabled:
            return None
        self.base_url(item.base_url)
        return self.chat_provider(view(item), self.decrypt(item))

    async def test(self, body: TestProvider) -> tuple[CatalogModel, ...]:
        base_url = self.base_url(body.base_url)
        async with self.sessions() as session:
            current = (
                await session.get(CustomProviderConnection, body.connection_id)
                if body.connection_id
                else None
            )
            if body.connection_id and current is None:
                raise HTTPException(404, "Provider not found.")
            key = self.key(body, current)
        try:
            return await discover_chat_models(self.http, base_url, key)
        except httpx2.HTTPStatusError as exc:
            if exc.response.status_code in (404, 405, 501):
                raise HTTPException(
                    422, "Model discovery is unavailable. Enter a model ID."
                ) from None
            raise HTTPException(
                422, f"The provider returned HTTP {exc.response.status_code}."
            ) from None
        except (httpx2.HTTPError, TimeoutError, ValueError):
            raise HTTPException(422, "Could not read the provider model list.") from None

    async def save(self, body: SaveProvider, connection_id: UUID | None = None) -> ProviderView:
        if self.cipher is None:
            raise HTTPException(503, "Set CLEAR_SKY_PROVIDER_ENCRYPTION_KEY to save providers.")
        base_url = self.base_url(body.base_url)
        models = list(dict.fromkeys(body.models))
        if base_url == SUBQ_BASE_URL and any(
            not model.startswith("subq-savant-") for model in models
        ):
            raise HTTPException(422, "Use a SubQ Savant model for chat.")
        async with self.sessions.begin() as session:
            if connection_id is None:
                item = CustomProviderConnection(id=uuid4())
                current = None
            else:
                item = await session.get(
                    CustomProviderConnection, connection_id, with_for_update=True
                )
                if item is None:
                    raise HTTPException(404, "Provider not found.")
                current = item
            tool_models = body.tool_models
            if tool_models is None:
                tool_models = (
                    [model for model in current.tool_models if model in models]
                    if current is not None and current.base_url == base_url
                    else []
                )
            if not set(tool_models).issubset(models):
                raise HTTPException(422, "Enable tools only for selected models.")
            item.tool_models = list(dict.fromkeys(tool_models))
            item.encrypted_key = self.cipher.encrypt(self.key(body, current).encode())
            item.name, item.base_url, item.models, item.enabled = (
                body.name,
                base_url,
                models,
                body.enabled,
            )
            if current is None:
                session.add(item)
        return view(item)
