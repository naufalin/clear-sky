import asyncio
import os
import unittest
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from httpx2 import ASGITransport, AsyncClient, MockTransport, Request, Response
from openai import AsyncOpenAI

from clear_sky.auth import SignedIn, current_account
from clear_sky.generation import DeterministicProvider
from clear_sky.main import create_app
from clear_sky.model_discovery import CatalogSource, discover_openrouter
from clear_sky.openai_provider import OpenAIProvider
from clear_sky.schemas import CatalogModel


class ModelDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_openai_models_become_selectable_even_when_openrouter_fails(self) -> None:
        def list_models(request: Request) -> Response:
            self.assertEqual((request.method, request.url.path), ("GET", "/v1/models"))
            records = (
                ("gpt-5.4-mini", None),
                ("gpt-6-luna", None),
                ("gpt-6-luna", None),
                ("gpt-5.4-nano", "2026-01-01"),
                ("text-embedding-3-small", None),
            )
            return Response(
                200,
                json={
                    "object": "list",
                    "data": [
                        {
                            "id": model,
                            "object": "model",
                            "created": 0,
                            "owned_by": "openai",
                            "shutdown_date": date,
                        }
                        for model, date in records
                    ],
                },
            )

        async with AsyncOpenAI(
            api_key="test-openai",
            http_client=AsyncClient(transport=MockTransport(list_models)),
        ) as client:
            provider = OpenAIProvider(client, ())
            with (
                patch.dict(os.environ, {"OPENROUTER_API_KEY": "test-router"}),
                patch(
                    "clear_sky.main.discover_openrouter", new=AsyncMock(side_effect=TimeoutError)
                ),
            ):
                app = create_app(provider)
                app.dependency_overrides[current_account] = lambda: SignedIn(
                    id=uuid4(), username="catalog-test"
                )
            async with AsyncClient(
                transport=ASGITransport(app), base_url="http://localhost"
            ) as api:
                with self.assertLogs("clear_sky.model_discovery", level="WARNING"):
                    response = await api.get("/api/models")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        self.assertEqual(provider.models, ("gpt-6-luna", "gpt-5.4-mini"))
        data = response.json()
        self.assertEqual(data["models"], list(provider.models))
        self.assertEqual(data["reasoning"]["gpt-6-luna"]["default"], "low")
        self.assertEqual(
            [(group["provider"], group["status"], group["selectable"]) for group in data["groups"]],
            [("OpenAI", "ready", True), ("OpenRouter", "unavailable", False)],
        )
        self.assertEqual(data["groups"][0]["models"][0]["id"], "gpt-6-luna")

    async def test_openrouter_uses_account_catalog_and_reports_capabilities(self) -> None:
        def list_models(request: Request) -> Response:
            self.assertEqual(str(request.url), "https://openrouter.ai/api/v1/models/user")
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.headers["Authorization"], "Bearer test-router")
            return Response(
                200,
                json={
                    "data": [
                        {
                            "id": "vendor/z",
                            "name": "Zeta",
                            "supported_parameters": ["tools", "tool_choice", "reasoning"],
                            "endpoints": ["/api/v1/chat/completions", "/api/v1/responses"],
                        },
                        {"id": "vendor/a", "name": "Alpha"},
                        {
                            "id": "vendor/image",
                            "name": "Image only",
                            "endpoints": ["/api/v1/images/generations"],
                        },
                        {
                            "id": "vendor/audio",
                            "name": "Audio input only",
                            "endpoints": ["/api/v1/chat/completions"],
                            "architecture": {
                                "input_modalities": ["audio"],
                                "output_modalities": ["text"],
                            },
                        },
                    ]
                },
            )

        async with AsyncClient(transport=MockTransport(list_models)) as client:
            models = await discover_openrouter(client, "test-router")
        self.assertEqual(
            models,
            (
                CatalogModel(id="vendor/a", name="Alpha"),
                CatalogModel(
                    id="vendor/z",
                    name="Zeta",
                    supports_tools=True,
                    supports_reasoning=True,
                    supports_responses=True,
                ),
            ),
        )

    async def test_concurrent_reads_share_a_refresh_and_failure_keeps_last_list(self) -> None:
        released = asyncio.Event()
        model = CatalogModel(id="vendor/model", name="Model")
        attempts = 0

        async def fetch() -> tuple[CatalogModel, ...]:
            nonlocal attempts
            attempts += 1
            if attempts == 2:
                raise TimeoutError
            await released.wait()
            return (model,)

        provider = DeterministicProvider()
        source = CatalogSource(provider, fetch)
        first = asyncio.create_task(source.read())
        second = asyncio.create_task(source.read())
        released.set()
        ready, cached = await asyncio.gather(first, second)
        self.assertEqual(ready, cached)
        self.assertEqual(ready.status, "ready")
        self.assertEqual(attempts, 1)

        source.expires = 0
        with self.assertLogs("clear_sky.model_discovery", level="WARNING"):
            stale = await source.read()
        self.assertEqual(stale.status, "stale")
        self.assertEqual(stale.models, (model,))
        self.assertEqual(await source.read(), stale)
        self.assertEqual(provider.models, ("vendor/model",))
        self.assertEqual(attempts, 2)
