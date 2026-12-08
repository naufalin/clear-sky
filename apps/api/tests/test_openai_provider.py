import asyncio
import json
import unittest
from collections.abc import AsyncIterator
from dataclasses import replace
from decimal import Decimal
from typing import Any
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from anyio import CancelScope, create_task_group
from httpx2 import AsyncByteStream, AsyncClient, MockTransport, Request, Response
from openai import AsyncOpenAI

from clear_sky.agent_tools import FILE_TOOLS, html_tool
from clear_sky.artifact_tool import (
    CSV_RESULT_MARKER,
    HTML_TOOL_NAME,
    REVISE_TOOL_NAME,
    ArtifactReference,
    RevisionSource,
)
from clear_sky.csv_analysis import (
    CSV_TOOL_NAME,
    CsvAnalysisDetails,
    CsvAnalysisError,
    CsvAttachment,
    CsvProgram,
)
from clear_sky.file_export import FILE_TOOL_NAMES, FileExport, FileExportProgram, FileFormat
from clear_sky.generation import (
    FILE_GENERATORS,
    CsvContinuation,
    GenerationDelta,
    GenerationFinished,
    GenerationReasoningSummary,
    GenerationRequest,
    GenerationStarted,
    GenerationToolCall,
    GenerationToolStarted,
    PromptMessage,
    RunStep,
    TokenUsage,
)
from clear_sky.openai_provider import MAX_OUTPUT_TOKENS, OpenAIProvider
from clear_sky.pricing import (
    STANDARD_RATES_DATE,
    STANDARD_RATES_SOURCE,
    estimate_openai_cost,
    standard_cost_ceiling,
)

MODEL = "gpt-5.4-mini"
SNAPSHOT = "gpt-5.4-mini-2026-03-17"


class ResponsesWire(AsyncByteStream):
    def __init__(self, events: list[dict[str, Any]]) -> None:
        self.events = events
        self.closed = False

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for event in self.events:
            yield f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()

    async def aclose(self) -> None:
        self.closed = True


class StalledResponsesWire(ResponsesWire):
    def __init__(self, events: list[dict[str, Any]]) -> None:
        super().__init__(events)
        self.waiting = asyncio.Event()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in super().__aiter__():
            yield chunk
        self.waiting.set()
        await asyncio.Event().wait()

    async def aclose(self) -> None:
        await asyncio.sleep(0)
        await super().aclose()


def completion(**updates: Any) -> dict[str, Any]:
    return {
        "id": "resp_example",
        "object": "response",
        "created_at": 0,
        "status": "completed",
        "model": SNAPSHOT,
        "service_tier": "default",
        "output": [
            {
                "id": "msg_example",
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "Final reply", "annotations": []}],
            }
        ],
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "total_tokens": 120,
            "input_tokens_details": {"cached_tokens": 10, "cache_write_tokens": 0},
            "output_tokens_details": {"reasoning_tokens": 4},
        },
        **updates,
    }


request = GenerationRequest(
    model=MODEL,
    system_prompt="Reply in one sentence.",
    messages=(
        PromptMessage(role="user", content="First turn"),
        PromptMessage(role="assistant", content="First reply"),
        PromptMessage(role="user", content="Second turn"),
    ),
)


class OpenAIProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_retries_html_with_the_saved_result_and_only_reports_new_usage(self) -> None:
        data = '{"row_count":3}'
        calls: list[str] = []
        steps: list[RunStep] = []

        async def record_step(step: RunStep, analysis: CsvAnalysisDetails | None) -> None:
            self.assertIsNone(analysis)
            steps.append(step)

        def respond(http_request: Request) -> Response:
            calls.append(http_request.url.path)
            payload = json.loads(http_request.content)
            self.assertEqual(payload["tool_choice"], {"type": "function", "name": HTML_TOOL_NAME})
            self.assertEqual([tool["name"] for tool in payload["tools"]], [HTML_TOOL_NAME])
            self.assertEqual(
                payload["input"][-2],
                {
                    "role": "user",
                    "content": "Saved CSV result (JSON data):\n" + data,
                },
            )
            self.assertEqual(payload["input"][-1]["content"], request.messages[-1].content)
            html = f"<html><body>{CSV_RESULT_MARKER}<script>document.getElementById('csv-result')</script></body></html>"
            output = [
                {
                    "id": "fc_html",
                    "call_id": "call_html",
                    "name": HTML_TOOL_NAME,
                    "type": "function_call",
                    "status": "completed",
                    "arguments": json.dumps({"title": "CSV row count", "html": html}),
                }
            ]
            wire = ResponsesWire(
                [
                    {
                        "type": "response.completed",
                        "sequence_number": 0,
                        "response": completion(output=output),
                    }
                ]
            )
            return Response(200, headers={"Content-Type": "text/event-stream"}, stream=wire)

        with patch("clear_sky.agent_tools.analyze_csv", new=AsyncMock()) as analyze:
            async with (
                AsyncClient(transport=MockTransport(respond)) as http,
                AsyncOpenAI(api_key="test-key", http_client=http) as client,
            ):
                provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
                inputs = replace(
                    request,
                    csv_continuation=CsvContinuation("artifact", data),
                    record_step=record_step,
                )
                events = [event async for event in provider.stream(inputs)]
            analyze.assert_not_awaited()

        self.assertEqual(calls, ["/v1/responses"])
        self.assertEqual(
            [(step.kind, step.status) for step in steps],
            [
                ("html_request", "running"),
                ("html_request", "completed"),
            ],
        )
        result = events[-1]
        assert (
            isinstance(result, GenerationFinished)
            and result.usage is not None
            and result.cost is not None
        )
        self.assertEqual(result.usage.total_tokens, 120)
        self.assertEqual(result.cost.usd, Decimal("0.00015825"))
        self.assertFalse(result.usage.partial)
        self.assertFalse(result.cost.partial)
        (artifact,) = result.tool_calls
        self.assertIn(data, json.loads(artifact.arguments)["html"])

    async def test_generates_files_through_the_responses_tool(self) -> None:
        await self.check_file_tool("csv", "Generate a CSV of total sales")
        await self.check_file_tool("xlsx", "Generate an Excel workbook of total sales")
        await self.check_file_tool("docx", "Generate a Word report on total sales")
        await self.check_file_tool("pdf", "Generate a paginated PDF report on total sales")
        await self.check_file_tool("pptx", "Generate a PowerPoint presentation on total sales")

    async def check_file_tool(self, file_format: FileFormat, prompt: str) -> None:
        source = CsvAttachment(filename="sales.csv", content="region,amount\nLocalOnlyValue,12\n")
        program = FileExportProgram(
            filename=f"totals.{file_format}", code="print('example program')"
        )
        exported = FileExport(program.filename, b"completed file content")
        tool = FILE_TOOL_NAMES[file_format]
        call = {
            "type": "function_call",
            "id": "fc_export",
            "call_id": "call_export",
            "name": tool,
            "status": "completed",
            "arguments": program.model_dump_json(),
        }

        def respond(http_request: Request) -> Response:
            payload = json.loads(http_request.content)
            self.assertEqual(payload["tool_choice"]["name"], tool)
            self.assertEqual([item["name"] for item in payload["tools"]], [tool])
            self.assertNotIn("LocalOnlyValue", http_request.content.decode())
            wire = ResponsesWire(
                [{"type": "response.completed", "response": completion(output=[call])}]
            )
            return Response(200, headers={"content-type": "text/event-stream"}, stream=wire)

        async with AsyncClient(transport=MockTransport(respond)) as http:
            provider = OpenAIProvider(AsyncOpenAI(api_key="test-key", http_client=http), (MODEL,))
            export_request = replace(
                request,
                messages=(PromptMessage(role="user", content=prompt),),
                csv_file=source,
                require_csv=True,
            )
            generate = AsyncMock(return_value=exported)
            with patch.dict(FILE_GENERATORS, {file_format: generate}):
                events = [event async for event in provider.stream(export_request)]
            generate.assert_awaited_once_with(source, program, source=None)
            await provider.close()
        self.assertIn(GenerationToolStarted(tool), events)
        terminal = events[-1]
        assert isinstance(terminal, GenerationFinished)
        self.assertEqual(terminal.file_export, exported)

    async def test_builds_an_artifact_from_the_csv_result_in_the_same_turn(self) -> None:
        file = CsvAttachment(filename="sales.csv", content="region,amount\nLocalOnlyValue,34\n")
        data = {"West": 34, "label": "</script><b>Label</b>"}
        code = "print('computed data')"
        call = {
            "type": "function_call",
            "id": "fc_csv",
            "call_id": "call_csv",
            "name": CSV_TOOL_NAME,
            "status": "completed",
            "arguments": json.dumps({"code": code, "result_use": "reply"}),
        }
        reasoning = {
            "type": "reasoning",
            "id": "rs_mock",
            "summary": [],
            "encrypted_content": "opaque",
        }
        artifact = {
            "title": "Totals by region",
            "html": (
                f"<html><body>{CSV_RESULT_MARKER}<output></output><script>"
                "const data = JSON.parse(document.getElementById('csv-result').textContent);"
                "document.querySelector('output').textContent = data.West;"
                "</script></body></html>"
            ),
        }
        artifact_call = {
            "type": "function_call",
            "id": "fc_html",
            "call_id": "call_html",
            "name": HTML_TOOL_NAME,
            "status": "completed",
            "arguments": json.dumps(artifact),
        }
        payloads: list[dict[str, Any]] = []
        recorded: list[RunStep] = []
        analyses: list[CsvAnalysisDetails] = []

        async def record_step(step: RunStep, analysis: CsvAnalysisDetails | None) -> None:
            recorded.append(step)
            if analysis is not None:
                analyses.append(analysis)

        def respond(http_request: Request) -> Response:
            payload = json.loads(http_request.content)
            self.assertFalse(payload["store"])
            self.assertNotIn("LocalOnlyValue", http_request.content.decode())
            payloads.append(payload)
            if len(payloads) == 1:
                self.assertEqual(payload["tool_choice"]["name"], CSV_TOOL_NAME)
                output = [reasoning, call]
            else:
                self.assertEqual(payload["tool_choice"]["name"], HTML_TOOL_NAME)
                self.assertEqual(payload["tools"], payloads[0]["tools"])
                self.assertEqual(payload["input"][-3:-1], [reasoning, call])
                tool_output = payload["input"][-1]
                self.assertEqual(tool_output["type"], "function_call_output")
                self.assertEqual(tool_output["call_id"], "call_csv")
                self.assertEqual(json.loads(tool_output["output"]), data)
                output = [artifact_call]
            wire = ResponsesWire(
                [
                    {
                        "type": "response.completed",
                        "sequence_number": 0,
                        "response": completion(output=output),
                    }
                ]
            )
            return Response(200, headers={"Content-Type": "text/event-stream"}, stream=wire)

        with patch(
            "clear_sky.agent_tools.analyze_csv", new=AsyncMock(return_value=json.dumps(data))
        ) as analyze:
            async with (
                AsyncClient(transport=MockTransport(respond)) as http,
                AsyncOpenAI(api_key="test-key", http_client=http) as client,
            ):
                provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
                message = PromptMessage(
                    role="user",
                    content="Show totals in an interactive page from the attached file.",
                )
                inputs = replace(
                    request,
                    messages=(message,),
                    csv_file=file,
                    require_csv=True,
                    record_step=record_step,
                )
                events = [event async for event in provider.stream(inputs)]
            analyze.assert_awaited_once_with(file, CsvProgram(code=code))

        self.assertEqual(len(payloads), 2)
        self.assertEqual(
            [event.action for event in events if isinstance(event, GenerationToolStarted)],
            ["analyze_csv", "create"],
        )
        result = events[-1]
        assert isinstance(result, GenerationFinished)
        (tool_call,) = result.tool_calls
        self.assertEqual(tool_call.name, HTML_TOOL_NAME)
        saved = json.loads(tool_call.arguments)
        embedded = (
            saved["html"]
            .split('<script type="application/json" id="csv-result">')[1]
            .split("</script>", 1)[0]
        )
        self.assertEqual(json.loads(embedded), data)
        self.assertNotIn(CSV_RESULT_MARKER, saved["html"])
        self.assertNotIn("<b>Label</b>", saved["html"])
        assert result.usage is not None and result.cost is not None
        self.assertEqual(result.usage.total_tokens, 240)
        self.assertEqual(result.cost.usd, Decimal("0.00031650"))
        self.assertEqual(
            [(step.kind, step.status) for step in recorded],
            [
                (kind, status)
                for kind in ("model_request", "python_execution", "html_request")
                for status in ("running", "completed")
            ],
        )
        first, python, last = recorded[1::2]
        for step in (first, last):
            assert step.usage is not None and step.cost is not None
            self.assertEqual(step.usage.total_tokens, 120)
            self.assertEqual(step.cost.usd, Decimal("0.00015825"))
        self.assertIsNone(python.usage)
        self.assertIsNone(python.cost)
        self.assertEqual(
            analyses,
            [
                CsvAnalysisDetails(code=code),
                CsvAnalysisDetails(code=code, result_json=payloads[1]["input"][-1]["output"]),
            ],
        )

    async def test_failed_csv_artifact_keeps_reported_metrics_without_an_artifact(self) -> None:
        file = CsvAttachment(filename="sales.csv", content="amount\n34\n")
        call = {
            "type": "function_call",
            "id": "fc_csv",
            "call_id": "call_csv",
            "name": CSV_TOOL_NAME,
            "status": "completed",
            "arguments": json.dumps({"code": "print(34)", "result_use": "artifact"}),
        }
        for sandbox_fails in (True, False):
            with self.subTest(sandbox_fails=sandbox_fails):
                sent: list[str] = []

                def respond(http_request: Request, tool_calls: list[str] = sent) -> Response:
                    action = json.loads(http_request.content)["tool_choice"]["name"]
                    tool_calls.append(action)
                    if action == HTML_TOOL_NAME:
                        return Response(
                            400, json={"error": {"message": "Request failed", "type": "test_error"}}
                        )
                    wire = ResponsesWire(
                        [
                            {
                                "type": "response.completed",
                                "sequence_number": 0,
                                "response": completion(output=[call]),
                            }
                        ]
                    )
                    return Response(200, headers={"Content-Type": "text/event-stream"}, stream=wire)

                error = CsvAnalysisError("CSV analysis timed out.") if sandbox_fails else None
                with patch(
                    "clear_sky.agent_tools.analyze_csv",
                    new=AsyncMock(return_value='{"West":34}', side_effect=error),
                ):
                    async with (
                        AsyncClient(transport=MockTransport(respond)) as http,
                        AsyncOpenAI(api_key="test-key", http_client=http) as client,
                    ):
                        provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
                        inputs = replace(request, csv_file=file, require_csv=True)
                        result = [event async for event in provider.stream(inputs)][-1]
                assert isinstance(result, GenerationFinished)
                self.assertIsNone(result.text)
                self.assertEqual(result.tool_calls, ())
                assert result.usage is not None and result.cost is not None
                self.assertEqual(result.usage.total_tokens, 120)
                self.assertEqual(result.cost.usd, Decimal("0.00015825"))
                if sandbox_fails:
                    self.assertEqual(sent, [CSV_TOOL_NAME])
                    self.assertEqual(result.csv_error, str(error))
                    self.assertFalse(result.usage.partial)
                    self.assertFalse(result.cost.partial)
                else:
                    self.assertEqual(sent, [CSV_TOOL_NAME, HTML_TOOL_NAME])
                    self.assertTrue(result.tool_failed)
                    self.assertTrue(result.usage.partial)
                    self.assertTrue(result.cost.partial)

    async def test_csv_analysis_streams_a_summary_and_records_both_requests(self) -> None:
        csv_file = CsvAttachment(filename="local.csv", content="region,amount\nLocalOnlyValue,34\n")
        output = '{"mean": 0.123456789012345678901, "large": 1e400}'
        code = f"print({output!r})"
        call = {
            "type": "function_call",
            "id": "fc_csv",
            "call_id": "call_csv",
            "name": CSV_TOOL_NAME,
            "arguments": json.dumps({"code": code}),
            "status": "completed",
        }
        payloads: list[dict[str, Any]] = []
        analyses: list[CsvAnalysisDetails] = []
        steps: list[RunStep] = []

        async def record_step(step: RunStep, analysis: CsvAnalysisDetails | None) -> None:
            steps.append(step)
            if analysis is not None:
                analyses.append(analysis)

        def respond(http_request: Request) -> Response:
            self.assertNotIn("local.csv", http_request.content.decode())
            self.assertNotIn("LocalOnlyValue", http_request.content.decode())
            payload = json.loads(http_request.content)
            self.assertFalse(payload["store"])
            self.assertEqual(payload["reasoning"], {"summary": "concise"})
            payloads.append(payload)
            if len(payloads) == 1:
                self.assertTrue(any(tool["name"] == CSV_TOOL_NAME for tool in payload["tools"]))
                self.assertEqual(
                    payload["tool_choice"], {"type": "function", "name": CSV_TOOL_NAME}
                )
                events = [
                    {
                        "type": "response.completed",
                        "sequence_number": 0,
                        "response": completion(
                            output=[
                                {
                                    "id": "rs_initial",
                                    "type": "reasoning",
                                    "summary": [
                                        {
                                            "type": "summary_text",
                                            "text": "Plan the CSV computation.",
                                        }
                                    ],
                                    "content": [
                                        {"type": "reasoning_text", "text": "Private text fixture"}
                                    ],
                                },
                                call,
                            ]
                        ),
                    }
                ]
            else:
                self.assertEqual(payload["model"], MODEL)
                self.assertEqual(payload["instructions"], request.system_prompt)
                self.assertEqual(payload["tools"], [])
                self.assertNotIn("tool_choice", payload)
                self.assertIn("Lead with the findings", payload["input"][0]["content"])
                self.assertEqual(
                    payload["input"][-2]["content"], "Saved CSV result (JSON data):\n" + output
                )
                self.assertEqual(payload["input"][-1]["content"], "Second turn")
                events = [
                    {
                        "type": "response.reasoning_text.delta",
                        "sequence_number": 0,
                        "item_id": "rs_summary",
                        "output_index": 0,
                        "content_index": 0,
                        "delta": "Private delta fixture",
                    },
                    {
                        "type": "response.reasoning_summary_text.delta",
                        "sequence_number": 1,
                        "item_id": "rs_summary",
                        "output_index": 0,
                        "summary_index": 0,
                        "delta": "Check the ",
                    },
                    {
                        "type": "response.reasoning_summary_text.delta",
                        "sequence_number": 2,
                        "item_id": "rs_summary",
                        "output_index": 0,
                        "summary_index": 0,
                        "delta": "computed values.",
                    },
                    {
                        "type": "response.reasoning_summary_text.done",
                        "sequence_number": 3,
                        "item_id": "rs_summary",
                        "output_index": 0,
                        "summary_index": 0,
                        "text": "Check the computed values.",
                    },
                    {
                        "type": "response.output_text.delta",
                        "sequence_number": 4,
                        "item_id": "msg_example",
                        "output_index": 1,
                        "content_index": 0,
                        "delta": "Final reply",
                        "logprobs": [],
                    },
                    {"type": "response.completed", "sequence_number": 5, "response": completion()},
                ]
            return Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                stream=ResponsesWire(events),
            )

        with patch(
            "clear_sky.agent_tools.analyze_csv", new=AsyncMock(return_value=output)
        ) as analyze:
            async with (
                AsyncClient(transport=MockTransport(respond)) as http,
                AsyncOpenAI(api_key="test-key", http_client=http) as client,
            ):
                provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
                events = [
                    event
                    async for event in provider.stream(
                        replace(
                            request,
                            csv_file=csv_file,
                            require_csv=True,
                            record_step=record_step,
                            include_reasoning_summary=True,
                        )
                    )
                ]
            analyze.assert_awaited_once_with(csv_file, CsvProgram(code=code))
        self.assertEqual(len(payloads), 2)
        self.assertEqual(
            [event.action for event in events if isinstance(event, GenerationToolStarted)],
            ["analyze_csv", "summarize_csv"],
        )
        self.assertEqual(
            [event.text for event in events if isinstance(event, GenerationDelta)], ["Final reply"]
        )
        self.assertEqual(
            [event.text for event in events if isinstance(event, GenerationReasoningSummary)],
            ["Plan the CSV computation.", "Check the", "Check the computed values."],
        )
        result = events[-1]
        assert isinstance(result, GenerationFinished)
        self.assertEqual(result.text, "Final reply")
        self.assertEqual(
            [step.kind for step in steps if step.status == "completed"],
            ["model_request", "python_execution", "summary_request"],
        )
        self.assertEqual(analyses[-1], CsvAnalysisDetails(code=code, result_json=output))
        assert result.usage is not None and result.cost is not None
        self.assertEqual(result.usage.total_tokens, 240)
        self.assertEqual(result.cost.usd, Decimal("0.00031650"))

    async def test_csv_analysis_requires_reported_tool_call(self) -> None:
        wire = ResponsesWire(
            [{"type": "response.completed", "sequence_number": 0, "response": completion()}]
        )
        transport = MockTransport(
            lambda _: Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                stream=wire,
            )
        )
        csv_file = CsvAttachment(filename="sales.csv", content="amount\n34\n")
        recorded: list[RunStep] = []

        async def record_step(step: RunStep, analysis: CsvAnalysisDetails | None) -> None:
            recorded.append(step)
            self.assertIsNone(analysis)

        async with (
            AsyncClient(transport=transport) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            events = [
                event
                async for event in provider.stream(
                    replace(request, csv_file=csv_file, require_csv=True, record_step=record_step)
                )
            ]

        self.assertEqual(len(events), 1)
        result = events[0]
        assert isinstance(result, GenerationFinished)
        self.assertIsNone(result.text)
        self.assertEqual(result.csv_error, "The model did not finish a valid CSV tool request.")
        self.assertEqual(
            [(step.kind, step.status) for step in recorded],
            [
                ("model_request", "running"),
                ("model_request", "failed"),
            ],
        )

    async def test_luna_uses_and_records_low_reasoning_for_count_and_generation(self) -> None:
        luna = "gpt-6-luna"
        seen: list[str] = []
        wire = ResponsesWire(
            [
                {
                    "type": "response.completed",
                    "sequence_number": 0,
                    "response": completion(model=luna),
                }
            ]
        )

        async def respond(http_request: Request) -> Response:
            self.assertEqual(json.loads(http_request.content)["reasoning"], {"effort": "low"})
            seen.append(http_request.url.path)
            if http_request.url.path.endswith("/input_tokens"):
                return Response(200, json={"object": "response.input_tokens", "input_tokens": 100})
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, luna))
            luna_request = replace(request, model=luna)
            with_summary = replace(luna_request, include_reasoning_summary=True)
            self.assertEqual(
                provider.request_input(with_summary)["reasoning"],
                {"effort": "low", "summary": "concise"},
            )
            self.assertEqual(
                provider.request_input(replace(with_summary, reasoning_effort="none"))["reasoning"],
                {"effort": "none"},
            )
            self.assertNotIn(
                "reasoning", provider.request_input(replace(with_summary, model="gpt-4.1"))
            )
            self.assertEqual(await provider.count_input_tokens(luna_request), 100)
            result = [event async for event in provider.stream(luna_request)][-1]
            self.assertEqual(provider.settings_for(luna)["reasoning_effort"], "low")
            self.assertNotIn("reasoning_effort", provider.settings_for(MODEL))

        self.assertEqual(seen, ["/v1/responses/input_tokens", "/v1/responses"])
        assert isinstance(result, GenerationFinished)
        self.assertEqual(result.resolved_model, luna)
        assert result.cost is not None
        self.assertEqual(result.cost.usd, Decimal("0.0000191"))

    async def test_sends_settings_and_normalizes_the_completed_stream(self) -> None:
        hosts = ("cdn.jsdelivr.net", "library-assets.example.test")
        wire = ResponsesWire(
            [
                {
                    "type": "response.created",
                    "sequence_number": 0,
                    "response": completion(status="in_progress"),
                },
                {
                    "type": "response.output_text.delta",
                    "sequence_number": 1,
                    "item_id": "msg_example",
                    "output_index": 0,
                    "content_index": 0,
                    "delta": "Partial reply",
                },
                {"type": "response.completed", "sequence_number": 2, "response": completion()},
            ]
        )

        async def respond(http_request: Request) -> Response:
            self.assertEqual(http_request.url.path, "/v1/responses")
            self.assertEqual(http_request.headers["Authorization"], "Bearer test-key")
            body = json.loads(http_request.content)
            description = body["tools"][0]["description"]
            self.assertIn("https://cdn.jsdelivr.net", description)
            self.assertIn("https://library-assets.example.test", description)
            self.assertIn("embed all data", description)
            self.assertIn("small sample dataset", description)
            self.assertEqual(
                body,
                {
                    "model": MODEL,
                    "instructions": request.system_prompt,
                    "input": [message.model_dump() for message in request.messages],
                    "max_output_tokens": MAX_OUTPUT_TOKENS,
                    "store": False,
                    "service_tier": "default",
                    "tools": [html_tool(hosts), *FILE_TOOLS.values()],
                    "parallel_tool_calls": False,
                    "stream": True,
                },
            )
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"), library_hosts=hosts)
            events = [event async for event in provider.stream(request)]

        self.assertEqual(
            events[:2], [GenerationStarted(SNAPSHOT), GenerationDelta("Partial reply")]
        )
        result = events[-1]
        assert isinstance(result, GenerationFinished)
        self.assertEqual(result.text, "Final reply")
        self.assertEqual(
            result.usage,
            TokenUsage(
                input_tokens=100,
                output_tokens=20,
                total_tokens=120,
                cached_input_tokens=10,
            ),
        )
        assert result.cost is not None
        self.assertEqual(result.cost.usd, Decimal("0.00015825"))
        self.assertEqual(result.cost.kind, "estimated")
        self.assertEqual(result.cost.source, STANDARD_RATES_SOURCE)
        self.assertEqual(result.cost.rate_date, STANDARD_RATES_DATE)
        self.assertTrue(wire.closed)

    async def test_normalizes_a_completed_html_tool_call(self) -> None:
        arguments = json.dumps({"title": "Example page", "html": "<p>Example</p>"})
        tool_call = {
            "type": "function_call",
            "id": "fc_example",
            "call_id": "call_example",
            "name": HTML_TOOL_NAME,
            "arguments": arguments,
            "status": "completed",
        }
        wire = ResponsesWire(
            [
                {
                    "type": "response.output_item.added",
                    "sequence_number": 0,
                    "output_index": 0,
                    "item": {**tool_call, "arguments": "", "status": "in_progress"},
                },
                {
                    "type": "response.completed",
                    "sequence_number": 1,
                    "response": completion(output=[tool_call]),
                },
            ]
        )

        async def respond(_: Request) -> Response:
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            events = [event async for event in provider.stream(request)]

        self.assertEqual(len(events), 2)
        self.assertEqual(events[0], GenerationToolStarted("create"))
        result = events[1]
        assert isinstance(result, GenerationFinished)
        self.assertEqual(result.text, "")
        self.assertEqual(result.tool_calls, (GenerationToolCall(HTML_TOOL_NAME, arguments),))
        self.assertTrue(wire.closed)

    async def test_revision_sends_the_selected_source_and_keeps_the_user_prompt(self) -> None:
        dashboard = ArtifactReference(uuid4(), uuid4(), 1, "Sales dashboard")
        calculator = ArtifactReference(uuid4(), uuid4(), 1, "Calculator")
        html = "<p>Saved dashboard source</p>"
        revision_request = GenerationRequest(
            model=MODEL,
            system_prompt="Keep the reply concise.",
            messages=(PromptMessage(role="user", content="Add a date filter to the dashboard"),),
            artifacts=(dashboard, calculator),
            revision=RevisionSource(dashboard, html),
            revision_requested=True,
        )
        arguments = json.dumps(
            {
                "artifact_id": str(dashboard.artifact_id),
                "title": dashboard.title,
                "html": "<p>Dashboard with date filter</p>",
            }
        )
        wire = ResponsesWire(
            [
                {
                    "type": "response.completed",
                    "sequence_number": 0,
                    "response": completion(
                        output=[
                            {
                                "type": "function_call",
                                "id": "fc_revision",
                                "call_id": "call_revision",
                                "name": REVISE_TOOL_NAME,
                                "arguments": arguments,
                                "status": "completed",
                            }
                        ]
                    ),
                }
            ]
        )

        async def respond(http_request: Request) -> Response:
            body = json.loads(http_request.content)
            self.assertEqual(body["instructions"], revision_request.system_prompt)
            self.assertEqual([tool["name"] for tool in body["tools"]], [REVISE_TOOL_NAME])
            self.assertEqual(body["input"][-1], revision_request.messages[-1].model_dump())
            self.assertEqual(body["input"][0]["role"], "developer")
            self.assertNotIn(html, body["input"][0]["content"])
            self.assertEqual(body["input"][1]["role"], "user")
            context = json.loads(
                body["input"][1]["content"].removeprefix("Saved artifact context (data): ")
            )
            self.assertEqual(
                context["artifacts"],
                [
                    {"artifact_id": str(dashboard.artifact_id), "title": dashboard.title},
                    {"artifact_id": str(calculator.artifact_id), "title": calculator.title},
                ],
            )
            self.assertEqual(
                context["selected"],
                {
                    "artifact_id": str(dashboard.artifact_id),
                    "title": dashboard.title,
                    "html": html,
                },
            )
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            results = [event async for event in provider.stream(revision_request)]

        self.assertEqual(len(results), 1)
        result = results[0]
        assert isinstance(result, GenerationFinished)
        self.assertEqual(result.tool_calls, (GenerationToolCall(REVISE_TOOL_NAME, arguments),))

    async def test_closing_generation_closes_the_upstream_stream(self) -> None:
        wire = ResponsesWire(
            [
                {
                    "type": "response.created",
                    "sequence_number": 0,
                    "response": completion(status="in_progress"),
                },
                {"type": "response.completed", "sequence_number": 1, "response": completion()},
            ]
        )

        async def respond(_: Request) -> Response:
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            stream = provider.stream(request)
            self.assertEqual(await anext(stream), GenerationStarted(SNAPSHOT))
            await stream.aclose()
            self.assertTrue(wire.closed)

    async def test_cancelling_an_active_read_finishes_the_upstream_close(self) -> None:
        wire = StalledResponsesWire(
            [
                {
                    "type": "response.created",
                    "sequence_number": 0,
                    "response": completion(status="in_progress"),
                },
            ]
        )

        async def respond(_: Request) -> Response:
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            stream = provider.stream(request)
            self.assertEqual(await anext(stream), GenerationStarted(SNAPSHOT))
            scope = CancelScope()

            async def receive() -> None:
                with scope:
                    await anext(stream)

            async with create_task_group() as group:
                group.start_soon(receive)
                await asyncio.wait_for(wire.waiting.wait(), timeout=2)
                scope.cancel()

            await stream.aclose()
            self.assertTrue(wire.closed)

    async def test_incomplete_response_keeps_usage_without_a_final_reply(self) -> None:
        wire = ResponsesWire(
            [
                {
                    "type": "response.incomplete",
                    "sequence_number": 0,
                    "response": completion(status="incomplete"),
                }
            ]
        )

        async def respond(_: Request) -> Response:
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            events = [event async for event in provider.stream(request)]

        self.assertEqual(len(events), 1)
        result = events[0]
        assert isinstance(result, GenerationFinished)
        self.assertIsNone(result.text)
        self.assertEqual(result.resolved_model, SNAPSHOT)
        self.assertIsNotNone(result.usage)

    async def test_incomplete_html_tool_call_is_a_failure_without_executable_arguments(
        self,
    ) -> None:
        tool_call = {
            "type": "function_call",
            "id": "fc_incomplete",
            "call_id": "call_incomplete",
            "name": HTML_TOOL_NAME,
            "arguments": '{"title":',
            "status": "incomplete",
        }
        wire = ResponsesWire(
            [
                {
                    "type": "response.incomplete",
                    "sequence_number": 0,
                    "response": completion(
                        status="incomplete",
                        output=[tool_call],
                        incomplete_details={"reason": "max_output_tokens"},
                    ),
                }
            ]
        )

        async def respond(_: Request) -> Response:
            return Response(200, stream=wire, headers={"Content-Type": "text/event-stream"})

        async with (
            AsyncClient(transport=MockTransport(respond)) as http,
            AsyncOpenAI(api_key="test-key", http_client=http) as client,
        ):
            provider = OpenAIProvider(client, (MODEL, "gpt-5.4-nano"))
            events = [event async for event in provider.stream(request)]

        self.assertEqual(len(events), 1)
        result = events[0]
        assert isinstance(result, GenerationFinished)
        self.assertTrue(result.tool_failed)
        self.assertTrue(result.output_limit_reached)
        self.assertEqual(result.tool_calls, ())
        self.assertIsNone(result.text)

    def test_unknown_rates_and_incomplete_usage_produce_no_cost(self) -> None:
        usage = TokenUsage(
            input_tokens=100, output_tokens=20, total_tokens=120, cached_input_tokens=0
        )
        self.assertIsNone(estimate_openai_cost("another-model", usage, "default", 0))
        self.assertIsNone(estimate_openai_cost(MODEL, usage, "priority", 0))
        self.assertIsNone(estimate_openai_cost(MODEL, usage, "default", 2))
        self.assertIsNone(
            estimate_openai_cost(
                MODEL, usage.model_copy(update={"cached_input_tokens": None}), "default", 0
            )
        )

    def test_prices_short_requests_for_all_configured_gpt6_models(self) -> None:
        usage = TokenUsage(
            input_tokens=216, output_tokens=22, total_tokens=238, cached_input_tokens=0
        )
        for model, amount in (
            ("gpt-6-luna", "0.0000326"),
            ("gpt-6.1-terra", "0.000326"),
            ("gpt-6.2-sol", "0.000652"),
            ("gpt-6.2-astra", "0.002608"),
        ):
            with self.subTest(model=model):
                cost = estimate_openai_cost(model, usage, "default", 0)
                assert cost is not None
                self.assertEqual(cost.usd, Decimal(amount))

    def test_charges_cache_reads_and_writes_once(self) -> None:
        usage = TokenUsage(
            input_tokens=12_000, output_tokens=22, total_tokens=12_022, cached_input_tokens=4_000
        )
        cost = estimate_openai_cost(
            "gpt-6-luna",
            usage,
            "default",
            7_000,
            write_30m_tokens=3_000,
            write_12h_tokens=4_000,
        )
        assert cost is not None
        self.assertEqual(cost.usd, Decimal("0.001526"))
        self.assertIsNone(estimate_openai_cost("gpt-6-luna", usage, "default", 7_000))

    def test_uses_long_context_rates_for_estimates_and_spend_ceiling(self) -> None:
        usage = TokenUsage(
            input_tokens=272_001, output_tokens=22, total_tokens=272_023, cached_input_tokens=0
        )
        cost = estimate_openai_cost("gpt-6-luna", usage, "default", 0)
        assert cost is not None
        self.assertEqual(cost.usd, Decimal("0.0544167"))
        self.assertEqual(
            standard_cost_ceiling("gpt-6-luna", usage.input_tokens, 22), Decimal("0.136017")
        )
