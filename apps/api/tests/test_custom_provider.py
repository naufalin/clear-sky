import json
import os
import unittest
from collections.abc import Callable
from unittest.mock import patch

import httpx2

from clear_sky.csv_analysis import CsvAttachment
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
    async def test_can_ask_for_source_data_before_using_an_optional_file_tool(self) -> None:
        def respond(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            self.assertEqual(body["tool_choice"], "auto")
            self.assertEqual([tool["function"]["name"] for tool in body["tools"]], ["generate_csv"])
            return httpx2.Response(
                200,
                text=sse_chunk(
                    choices=[
                        {
                            "index": 0,
                            "delta": {"content": "Please attach your sales data."},
                            "finish_reason": "stop",
                        }
                    ]
                )
                + "data: [DONE]\r\n\r\n",
            )

        request = GenerationRequest(
            model=MODEL,
            system_prompt=None,
            messages=(PromptMessage(role="user", content="Generate a CSV from my sales data."),),
        )
        result = await self.finish(respond, request, tools=True)
        self.assertEqual(result.text, "Please attach your sales data.")
        self.assertFalse(result.tool_failed)

    async def test_rejects_an_unoffered_tool_for_file_generation(self) -> None:
        def respond(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            self.assertEqual(body["tool_choice"], "auto")
            self.assertEqual([tool["function"]["name"] for tool in body["tools"]], ["generate_csv"])
            return httpx2.Response(
                200,
                text=sse_chunk(
                    choices=[
                        {
                            "index": 0,
                            "delta": {
                                "tool_calls": [
                                    {
                                        "index": 0,
                                        "function": {
                                            "name": "create_html_artifact",
                                            "arguments": "{}",
                                        },
                                    }
                                ]
                            },
                            "finish_reason": "tool_calls",
                        }
                    ]
                )
                + "data: [DONE]\r\n\r\n",
            )

        request = GenerationRequest(
            model=MODEL,
            system_prompt=None,
            messages=(PromptMessage(role="user", content="Generate a sample CSV."),),
        )
        result = await self.finish(respond, request, tools=True)
        self.assertTrue(result.tool_failed)
        self.assertFalse(result.tool_calls)
        self.assertIsNone(result.file_export)

    async def test_requests_the_csv_tool_without_named_tool_choice(self) -> None:
        def respond(request: httpx2.Request) -> httpx2.Response:
            body = json.loads(request.content)
            self.assertEqual(body["tool_choice"], "auto")
            self.assertEqual([tool["function"]["name"] for tool in body["tools"]], ["analyze_csv"])
            self.assertNotIn("LocalOnly", request.content.decode())
            return httpx2.Response(
                200,
                text=sse_chunk(
                    choices=[
                        {
                            "index": 0,
                            "delta": {"content": "I analyzed the CSV."},
                            "finish_reason": "stop",
                        }
                    ]
                )
                + "data: [DONE]\r\n\r\n",
            )

        request = GenerationRequest(
            model=MODEL,
            system_prompt=None,
            require_csv=True,
            csv_file=CsvAttachment(filename="test.csv", content="value\nLocalOnly\n"),
            messages=(PromptMessage(role="user", content="Count the rows"),),
        )
        result = await self.finish(respond, request, tools=True)
        self.assertIsNone(result.text)
        self.assertIn("valid CSV tool request", result.csv_error or "")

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
        self,
        respond: Callable[[httpx2.Request], httpx2.Response],
        request: GenerationRequest,
        *,
        tools: bool = False,
    ) -> GenerationFinished:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(respond)) as http:
            provider = CustomChatProvider(
                http,
                base_url="https://models.example.test/v1",
                key="selected-key",
                provider_id="custom-0123456789abcdef0123456789abcdef",
                name="Fixture provider",
                models=(MODEL,),
                tool_models=frozenset({MODEL}) if tools else frozenset(),
            )
            async for event in provider.stream(request):
                if isinstance(event, GenerationFinished):
                    return event
        self.fail("Expected a terminal generation event.")
