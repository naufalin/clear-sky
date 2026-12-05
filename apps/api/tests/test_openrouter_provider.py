import json
import unittest
from unittest.mock import AsyncMock, patch

from httpx2 import AsyncClient, MockTransport, Request, Response
from openai import AsyncOpenAI

from clear_sky.csv_analysis import CSV_TOOL_NAME, CsvAttachment
from clear_sky.generation import GenerationFinished, GenerationRequest, PromptMessage
from clear_sky.openrouter_provider import OPENROUTER_BASE_URL, OpenRouterProvider


class OpenRouterToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_does_not_run_incomplete_or_parallel_csv_calls(self) -> None:
        async def check(finish_reason: str, indices: tuple[int, ...]) -> None:
            def send(request: Request) -> Response:
                self.assertEqual(request.url.path, "/api/v1/chat/completions")
                body = json.loads(request.content)
                self.assertEqual(body["tool_choice"]["function"]["name"], CSV_TOOL_NAME)
                for message in body["messages"]:
                    self.assertNotIn("amount\n42", message["content"])
                calls = [
                    {
                        "index": index,
                        "id": f"call_{index}",
                        "type": "function",
                        "function": {
                            "name": CSV_TOOL_NAME,
                            "arguments": '{"code":"print(42)","result_use":"reply"}',
                        },
                    }
                    for index in indices
                ]
                chunk = {
                    "id": "stream",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": "vendor/tools",
                    "choices": [
                        {"index": 0, "delta": {"tool_calls": calls}, "finish_reason": finish_reason}
                    ],
                }
                return Response(
                    200,
                    headers={"Content-Type": "text/event-stream"},
                    text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n",
                )

            async with AsyncOpenAI(
                api_key="test",
                base_url=OPENROUTER_BASE_URL,
                http_client=AsyncClient(transport=MockTransport(send)),
            ) as client:
                provider = OpenRouterProvider(client)
                provider.tool_models = frozenset({"vendor/tools"})
                request = GenerationRequest(
                    model="vendor/tools",
                    system_prompt=None,
                    messages=(PromptMessage(role="user", content="Read the CSV"),),
                    csv_file=CsvAttachment(filename="input.csv", content="amount\n42\n"),
                    require_csv=True,
                )
                with patch("clear_sky.agent_tools.analyze_csv", new=AsyncMock()) as analyze:
                    events = [event async for event in provider.stream(request)]
                    analyze.assert_not_awaited()
                result = events[-1]
                self.assertIsInstance(result, GenerationFinished)
                assert isinstance(result, GenerationFinished)
                self.assertIsNotNone(result.csv_error)

        for finish_reason, indices in (("length", (0,)), ("tool_calls", (0, 1))):
            with self.subTest(finish_reason=finish_reason, indices=indices):
                await check(finish_reason, indices)
