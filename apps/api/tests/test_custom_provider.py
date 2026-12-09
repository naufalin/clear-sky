import json
import os
import unittest
from collections.abc import Callable
from unittest.mock import patch

import httpx2

from clear_sky.custom_chat_provider import CustomChatProvider
from clear_sky.generation import (
    CsvContinuation,
    GenerationFinished,
    GenerationRequest,
    PromptMessage,
)

MODEL = "fixture-chat"


def sse_chunk(**fields: object) -> str:
    data = {"id": "run", "object": "chat.completion.chunk", "created": 0, "model": MODEL, **fields}
    return "data: " + json.dumps(data) + "\r\n\r\n"


class CustomChatProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_summary_retry_sends_saved_csv_result_using_only_the_selected_key(self) -> None:
        def respond(request: httpx2.Request) -> httpx2.Response:
            self.assertEqual(request.headers["Authorization"], "Bearer selected-key")
            self.assertNotIn("X-Other-Key", request.headers)
            messages = json.loads(request.content)["messages"]
            self.assertIn('{"total":42}', messages[-2]["content"])
            return httpx2.Response(
                200,
                text=sse_chunk(
                    choices=[
                        {
                            "index": 0,
                            "delta": {"content": "The total is 42."},
                            "finish_reason": "stop",
                        }
                    ]
                )
                + "data: [DONE]\r\n\r\n",
            )

        request = GenerationRequest(
            model=MODEL,
            system_prompt=None,
            messages=(PromptMessage(role="user", content="What is the total?"),),
            csv_continuation=CsvContinuation("summary", '{"total":42}'),
        )
        with patch.dict(os.environ, {"OPENAI_CUSTOM_HEADERS": "X-Other-Key: unrelated"}):
            result = await self.finish(respond, request)
        self.assertEqual(result.text, "The total is 42.")

    async def test_fails_when_the_stream_closes_before_done(self) -> None:
        def respond(_: httpx2.Request) -> httpx2.Response:
            return httpx2.Response(
                200,
                text=sse_chunk(
                    choices=[
                        {
                            "index": 0,
                            "delta": {"content": "Partial reply."},
                            "finish_reason": "stop",
                        }
                    ]
                ),
            )

        request = GenerationRequest(
            model=MODEL, system_prompt=None, messages=(PromptMessage(role="user", content="Hello"),)
        )
        result = await self.finish(respond, request)
        self.assertIsNone(result.text)
        self.assertIsNotNone(result.provider_error)

    async def finish(
        self, respond: Callable[[httpx2.Request], httpx2.Response], request: GenerationRequest
    ) -> GenerationFinished:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as http:
            provider = CustomChatProvider(
                http,
                base_url="https://models.example.test/v1",
                key="selected-key",
                provider_id="custom-0123456789abcdef0123456789abcdef",
                name="Fixture provider",
                models=(MODEL,),
            )
            async for event in provider.stream(request):
                if isinstance(event, GenerationFinished):
                    return event
        self.fail("Expected a terminal generation event.")
