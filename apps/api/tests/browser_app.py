import asyncio
import json
from collections.abc import AsyncGenerator
from decimal import Decimal

from httpx2 import AsyncClient, MockTransport, Request, Response

from clear_sky.artifact_tool import (
    CSV_RESULT_MARKER,
    HTML_TOOL_NAME,
    REVISE_TOOL_NAME,
    HtmlArtifactInput,
)
from clear_sky.csv_analysis import CSV_TOOL_NAME
from clear_sky.docx_export import DEMO_DOCX_EXPORT
from clear_sky.file_export import FILE_TOOL_NAMES
from clear_sky.generation import (
    DEMO_XLSX_EDIT,
    DEMO_XLSX_EXPORT,
    DeterministicProvider,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationReasoningSummary,
    GenerationRequest,
    GenerationToolCall,
    GenerationToolStarted,
    ReasoningEffort,
    RunCost,
    TokenUsage,
)
from clear_sky.main import create_app
from clear_sky.pdf_export import DEMO_PDF_EXPORT, INVALID_REPORT
from clear_sky.pptx_export import DEMO_PPTX_EXPORT, INVALID_PRESENTATION
from clear_sky.pricing import STANDARD_RATES_DATE, STANDARD_RATES_SOURCE
from tests.mcp_fixture import LEARN_QUERY, LEARN_SOURCE, LEARN_TOOL, MCP_TEST_TOKEN, learn_response

MCP_RETRY_PREFIX = "Check MCP lane retry "
failed_mcp_queries: set[str] = set()

ISOLATION_ARTIFACT = HtmlArtifactInput(
    title="Isolation check",
    html="""<!doctype html>
<meta charset="utf-8">
<title>Isolation check</title>
<p id="origin"></p><p id="parent"></p><p id="storage"></p><p id="requests"></p>
<script>
  document.querySelector("#origin").textContent = "Origin: " + window.origin;
  function check(selector, probe, blocked) {
    try {
      probe();
      document.querySelector(selector).textContent = "Unexpected access";
    } catch {
      document.querySelector(selector).textContent = blocked;
    }
  }
  check("#parent", () => parent.document.body, "Parent document blocked");
  check("#storage", () => localStorage.length, "Storage blocked");
  fetch("/api/models").then(
    () => document.querySelector("#requests").textContent = "Unexpected API access",
    () => document.querySelector("#requests").textContent = "API fetch blocked",
  );
</script>""",
)


LIBRARY_ARTIFACT = HtmlArtifactInput(
    title="Hosted libraries",
    html="""<!doctype html>
<meta charset="utf-8">
<title>Hosted libraries</title>
<link rel="stylesheet" href="https://library-assets.example.test/fixture.css">
<input type="date" aria-label="Date" value="2026-11-30">
<button type="button">Format date</button>
<p id="result"></p><p id="scope"></p><p id="requests"></p>
<script src="https://cdn.jsdelivr.net/npm/dayjs@1.11.13/dayjs.min.js"></script>
<script src="https://library-assets.example.test/formatter.js"></script>
<script src="https://unlisted.library-assets.example.test/formatter.js"></script>
<script>
  const result = document.querySelector("#result");
  document.querySelector("button").addEventListener("click", () => {
    const date = document.querySelector("input").value;
    result.textContent = formatLabel(dayjs(date).format("DD MMM YYYY"));
  });
  try {
    parent.document.querySelector("[role=log]");
    document.querySelector("#scope").textContent = "Unexpected conversation access";
  } catch {
    document.querySelector("#scope").textContent = "Conversation blocked";
  }
  document.querySelector("#result").textContent =
    globalThis.unlistedLoaded ? "Unexpected script loaded" : "Unlisted script blocked";
  fetch("https://cdn.jsdelivr.net/npm/dayjs@1.11.13/package.json").then(
    () => document.querySelector("#requests").textContent = "Unexpected data access",
    () => document.querySelector("#requests").textContent = "Live data blocked",
  );
</script>""",
)


class BrowserProvider(DeterministicProvider):
    models = (
        *DeterministicProvider.models,
        "test-failure",
        "test-interruption",
        "test-stall",
        "test-closure",
        "test-priced",
        "test-artifact-failure",
        "test-isolation",
        "test-libraries",
        "test-revision-failure",
        "test-foreign-revision",
        "test-wrong-create",
        "test-ordinary-answer",
        "test-agent-controls",
        "test-csv-html-failure",
        "test-reasoning-summary",
    )

    def __init__(self) -> None:
        self.stalled: set[str] = set()

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return (
            ("low", "high") if model == "test-agent-controls" else super().reasoning_options(model)
        )

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        match request.model:
            case "test-reasoning-summary":
                async with request.measure_step("model_request"):
                    yield GenerationReasoningSummary("Compare both cases before answering.")
                    if request.messages[-1].content == "Stop after reasoning summary":
                        await asyncio.Event().wait()
                yield GenerationFinished(text="The cases give the same result.")
            case "test-agent-controls":
                yield GenerationToolStarted("create")
                await asyncio.sleep(0.6)
                if request.reasoning_effort == "high":
                    yield GenerationFinished(text=None, tool_failed=True, output_limit_reached=True)
                else:
                    async for event in super().stream(request):
                        yield event
            case "test-libraries":
                yield GenerationFinished(
                    text=None,
                    tool_calls=(
                        GenerationToolCall(HTML_TOOL_NAME, LIBRARY_ARTIFACT.model_dump_json()),
                    ),
                )
            case "test-ordinary-answer":
                yield GenerationFinished(text="1, 2, 3")
            case "test-wrong-create":
                yield GenerationFinished(
                    text=None,
                    tool_calls=(
                        GenerationToolCall(
                            HTML_TOOL_NAME,
                            json.dumps(
                                {
                                    "title": "Unexpected artifact",
                                    "html": "<p>A new artifact would be wrong here.</p>",
                                }
                            ),
                        ),
                    ),
                )
            case "test-revision-failure":
                assert request.revision is not None
                yield GenerationFinished(
                    text=None,
                    tool_calls=(
                        GenerationToolCall(
                            REVISE_TOOL_NAME,
                            json.dumps(
                                {
                                    "artifact_id": str(request.revision.artifact.artifact_id),
                                    "title": "Sales dashboard",
                                    "html": "",
                                }
                            ),
                        ),
                    ),
                )
            case "test-foreign-revision":
                yield GenerationFinished(
                    text=None,
                    tool_calls=(
                        GenerationToolCall(
                            REVISE_TOOL_NAME,
                            json.dumps(
                                {
                                    "artifact_id": request.messages[-1].content,
                                    "title": "Foreign artifact",
                                    "html": "<p>Invalid target</p>",
                                }
                            ),
                        ),
                    ),
                )
            case "test-artifact-failure":
                yield GenerationFinished(
                    text=None,
                    tool_calls=(GenerationToolCall(HTML_TOOL_NAME, '{"title":"Invalid"}'),),
                )
            case "test-csv-html-failure":
                async for event in super().stream(request):
                    if isinstance(event, GenerationFinished) and event.tool_calls:
                        yield GenerationFinished(text=None, tool_failed=True)
                    else:
                        yield event
            case "test-isolation":
                yield GenerationFinished(
                    text=None,
                    tool_calls=(
                        GenerationToolCall(HTML_TOOL_NAME, ISOLATION_ARTIFACT.model_dump_json()),
                    ),
                )
            case "test-failure":
                raise RuntimeError("Provider test failure")
            case "test-interruption":
                yield GenerationDelta("Partial reply")
            case "test-stall":
                message = request.messages[-1].content
                self.stalled.add(message)
                try:
                    async with request.measure_step("model_request"):
                        if message != "Check activity before text":
                            yield GenerationDelta("Waiting for Stop")
                        await asyncio.Event().wait()
                finally:
                    self.stalled.discard(message)
            case "test-closure":
                active = request.messages[-2].content in self.stalled
                text = "Provider stream still open." if active else "Provider stream closed."
                yield GenerationFinished(text=text)
            case "test-priced":
                async with request.measure_step("model_request") as step:
                    step.usage = TokenUsage(
                        input_tokens=10, output_tokens=2, total_tokens=12, cached_input_tokens=1
                    )
                    step.cost = RunCost(
                        usd=Decimal("0.000015825"),
                        kind="estimated",
                        source=STANDARD_RATES_SOURCE,
                        rate_date=STANDARD_RATES_DATE,
                    )
                yield GenerationFinished(
                    text="Usage is available.",
                    resolved_model="test-priced-snapshot",
                    usage=step.usage,
                    cost=step.cost,
                )
            case _:
                async for event in super().stream(request):
                    yield event


ROUTER_TOOL_MODELS = {
    "vendor/router-tools": "Router tools",
    "vendor/router-tools-alt": "Router tools alternate",
}

ROUTER_COUNTER = """<!doctype html>
<h1>Router counter</h1>
<button id="count">Count</button><p id="result">0</p>
<script>
  count.onclick = () => result.textContent = Number(result.textContent) + 1;
</script>"""

ROUTER_CSV_PROGRAM = """import csv
import json
with open('/tmp/input.csv', encoding='utf-8-sig') as file:
    total = sum(int(row['amount']) for row in csv.DictReader(file))
print(json.dumps({'total': total}))
"""

ROUTER_CSV_EXPORT = """import csv
from collections import Counter

with open('/tmp/input.csv', encoding='utf-8-sig', newline='') as source:
    totals = Counter()
    for row in csv.DictReader(source):
        totals[row['region']] += int(row['amount'])
with open('/tmp/output.csv', 'w', encoding='utf-8', newline='') as output:
    writer = csv.writer(output)
    writer.writerow(['region', 'total'])
    writer.writerows(sorted(totals.items()))
"""


def router_tool_call(
    model: str, messages: list[dict[str, str]], tool: str | None
) -> tuple[str, str]:
    prompt = messages[-1]["content"]
    if tool == FILE_TOOL_NAMES["pptx"]:
        repair = INVALID_PRESENTATION in messages[0]["content"]
        invalid = "from pathlib import Path\nPath('/tmp/output.pptx').write_bytes(b'bad')"
        return tool, json.dumps(
            {"filename": "sales-report.pptx", "code": DEMO_PPTX_EXPORT if repair else invalid}
        )
    if tool == FILE_TOOL_NAMES["pdf"]:
        repair = INVALID_REPORT in messages[0]["content"]
        empty = "from pathlib import Path\nPath('/tmp/report.html').write_text('')"
        return tool, json.dumps(
            {"filename": "sales-report.pdf", "code": DEMO_PDF_EXPORT if repair else empty}
        )
    if tool == FILE_TOOL_NAMES["docx"]:
        repair = "Write a valid .docx" in messages[0]["content"]
        code = (
            DEMO_DOCX_EXPORT
            if repair
            else "from pathlib import Path\nPath('/tmp/output.docx').write_text('incomplete')"
        )
        return tool, json.dumps({"filename": "sales-report.docx", "code": code})
    if tool == FILE_TOOL_NAMES["xlsx"]:
        repair = "Write a valid .xlsx" in messages[0]["content"]
        invalid = "from pathlib import Path\nPath('/tmp/output.xlsx').write_text('incomplete')"
        if "/tmp/source.xlsx" in messages[0]["content"]:
            assert json.loads(
                messages[-2]["content"].removeprefix("Saved file metadata (data): ")
            ) == {
                "filename": "sales.xlsx",
                "version": 2 if "check the retry" in prompt else 1,
                "worksheets": ["Data", "Summary"],
            }
            code = (
                invalid
                if "check the retry" in prompt and model == "vendor/router-tools"
                else DEMO_XLSX_EDIT
            )
        else:
            code = DEMO_XLSX_EXPORT if repair else invalid
        return tool, json.dumps({"filename": "sales.xlsx", "code": code})
    if tool == FILE_TOOL_NAMES["csv"]:
        repair = "same number of columns" in messages[0]["content"]
        code = (
            ROUTER_CSV_EXPORT
            if repair and "fail both attempts" not in prompt
            else "from pathlib import Path\nPath('/tmp/output.csv').write_text('region,total\\nWest\\n')"
        )
        return tool, json.dumps({"filename": "regional-totals.csv", "code": code})
    if tool == CSV_TOOL_NAME:
        is_artifact = "interactive HTML" in prompt
        return CSV_TOOL_NAME, json.dumps(
            {"code": ROUTER_CSV_PROGRAM, "result_use": "artifact" if is_artifact else "reply"}
        )
    if tool == HTML_TOOL_NAME:
        csv_result = next(
            message["content"]
            for message in messages
            if message["content"].startswith("Saved CSV result")
        )
        assert json.loads(csv_result.split("\n", 1)[1]) == {"total": 42}
        marker = "" if model == "vendor/router-tools" and "retry" in prompt else CSV_RESULT_MARKER
        html = (
            f"<!doctype html><h1>Router CSV total</h1><p id='total'></p>{marker}"
            "<script>total.textContent = JSON.parse(document.getElementById('csv-result').textContent).total;</script>"
        )
        return HTML_TOOL_NAME, json.dumps({"title": "Router CSV total", "html": html})
    if "Rename the counter" in prompt:
        context = next(
            item["content"].removeprefix("Saved artifact context (data): ")
            for item in messages
            if item["content"].startswith("Saved artifact context (data): ")
        )
        source = json.loads(context)["selected"]
        assert source["html"] == ROUTER_COUNTER
        return REVISE_TOOL_NAME, json.dumps(
            {
                "artifact_id": source["artifact_id"],
                "title": "Renamed counter",
                "html": source["html"].replace("Router counter", "Renamed counter"),
            }
        )
    return HTML_TOOL_NAME, json.dumps({"title": "Router counter", "html": ROUTER_COUNTER})


router_attempts: dict[str, int] = {}


def router_response(request: Request) -> Response:
    assert request.url.host == "openrouter.ai"
    assert request.headers["Authorization"] == "Bearer browser-test"
    if request.url.path == "/api/v1/models/user":
        return Response(
            200,
            json={
                "data": [
                    {
                        "id": "deterministic",
                        "name": "Router chat",
                        "endpoints": ["/api/v1/chat/completions"],
                    },
                    {
                        "id": "openai/gpt-6-luna",
                        "name": "Router reasoning",
                        "endpoints": ["/api/v1/chat/completions"],
                        "supported_parameters": ["reasoning"],
                    },
                    *(
                        {
                            "id": model,
                            "name": name,
                            "endpoints": ["/api/v1/chat/completions"],
                            "supported_parameters": [
                                "tools",
                                "tool_choice",
                                *(["reasoning"] if model == "vendor/router-tools" else []),
                            ],
                        }
                        for model, name in ROUTER_TOOL_MODELS.items()
                    ),
                ]
            },
        )

    assert request.url.path == "/api/v1/chat/completions"
    body = json.loads(request.content)
    assert body["stream"] and body["stream_options"]["include_usage"]
    prompt = body["messages"][-1]["content"]
    if prompt == "Fail a provider run":
        return Response(502, json={"error": {"message": "Test route unavailable."}})
    if prompt.startswith("Check single-lane retry "):
        attempt = router_attempts.get(prompt, 0)
        router_attempts[prompt] = attempt + 1
        assert body["messages"][0] == {"role": "system", "content": "Use the original settings."}
        if attempt < 2:
            return Response(
                (429, 404)[attempt],
                json={"error": {"message": "Raw OpenRouter response fixture."}},
            )

    def chunk(**fields: object) -> str:
        return (
            "data: "
            + json.dumps(
                {
                    "id": "chatcmpl-fixture",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": "vendor/router-snapshot",
                    **fields,
                }
            )
            + "\n\n"
        )

    def choice(delta: dict[str, object], finish: str | None = None) -> str:
        return chunk(choices=[{"index": 0, "delta": delta, "finish_reason": finish}])

    reply: tuple[str, ...]
    if body["model"] == "deterministic":
        assert "tools" not in body
        assert "reasoning" not in body
        reply = (
            choice(
                {
                    "content": "Router reply: ",
                    "reasoning_details": [
                        {"type": "reasoning.text", "text": "Private trace without a summary"}
                    ],
                }
            ),
            choice({"content": prompt}, "stop"),
        )
    elif body["model"] == "openai/gpt-6-luna":
        assert body["reasoning"] == {"summary": "concise"}
        assert "tools" not in body
        reply = (
            choice(
                {
                    "reasoning": "Legacy reasoning fixture",
                    "reasoning_details": [
                        {"type": "reasoning.text", "text": "Private reasoning fixture"},
                        {"type": "reasoning.encrypted", "data": "Encrypted fixture"},
                        {"type": "reasoning.summary", "index": 0, "summary": "Compare both cases "},
                    ],
                }
            ),
            choice(
                {
                    "reasoning_details": [
                        {"type": "reasoning.summary", "index": 0, "summary": "before answering."},
                    ]
                }
            ),
            choice({"content": "The cases give the same result."}, "stop"),
        )
    elif "tools" not in body:
        assert "tool_choice" not in body
        assert "region,amount" not in request.content.decode()
        system = body["messages"][0]
        assert system["role"] == "system" and "Lead with the findings" in system["content"]
        result = body["messages"][-2]["content"]
        assert result.startswith("Saved CSV result (JSON data):\n")
        total = json.loads(result.split("\n", 1)[1])["total"]
        if "summary retry" in prompt and body["model"] == "vendor/router-tools":
            return Response(502, json={"error": {"message": "Test summary unavailable."}})
        reply = (choice({"content": f"The amount column totals {total}."}, "stop"),)
    else:
        assert body["model"] in ROUTER_TOOL_MODELS
        assert body["provider"] == {"require_parameters": True}
        assert "region,amount" not in request.content.decode()
        forced = body.get("tool_choice", {}).get("function", {}).get("name")
        name, arguments = router_tool_call(body["model"], body["messages"], forced)
        assert name in {tool["function"]["name"] for tool in body["tools"]}
        split = len(arguments) // 2
        reply = (
            choice(
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "id": "call_router_tool",
                            "type": "function",
                            "function": {"name": name, "arguments": arguments[:split]},
                        }
                    ]
                }
            ),
            choice(
                {
                    "tool_calls": [
                        {
                            "index": 0,
                            "function": {"arguments": arguments[split:]},
                        }
                    ]
                },
                "tool_calls",
            ),
        )

    if body["model"] == "vendor/router-tools":
        assert body["reasoning"] == {"summary": "concise"}
        step_summary = (
            "Plan the CSV calculation." if "tools" in body else "Check the computed total."
        )
        reply = (
            choice(
                {
                    "reasoning_details": [
                        {
                            "type": "reasoning.summary",
                            "id": "summary-step",
                            "summary": step_summary,
                        },
                    ]
                }
            ),
            *reply,
        )

    chunks = (
        *reply,
        chunk(
            choices=[],
            usage={
                "prompt_tokens": 8,
                "completion_tokens": 4,
                "total_tokens": 12,
                "prompt_tokens_details": {"cached_tokens": 3},
                "cost": 0.00002,
            },
        ),
        "data: [DONE]\n\n",
    )
    return Response(200, headers={"Content-Type": "text/event-stream"}, text="".join(chunks))


def custom_response(request: Request) -> Response:
    subq = request.url.host == "api.subq.ai"
    assert request.url.host in ("api.subq.ai", "models.example.test")
    assert request.headers["Authorization"] == (
        "Bearer fixture-subq-key" if subq else "Bearer fixture-custom-key"
    )
    if request.url.path == "/v1/models":
        return Response(
            200,
            json={
                "data": (
                    [{"id": "subq-savant-1.4"}, {"id": "subq-snap-1.3"}]
                    if subq
                    else [{"id": "fixture-chat", "name": "Fixture model"}]
                )
            },
        )
    assert request.url.path == "/v1/chat/completions"
    body = json.loads(request.content)
    assert body["stream"]
    if "tools" in body:
        assert body["tool_choice"] == "auto"
    prompt = body["messages"][-1]["content"]

    def chunk(**fields: object) -> str:
        return (
            "data: "
            + json.dumps(
                {
                    "id": "custom",
                    "object": "chat.completion.chunk",
                    "created": 0,
                    "model": body["model"],
                    **fields,
                }
            )
            + "\n\n"
        )

    instruction = body["messages"][0]["content"]
    offered = [entry["function"]["name"] for entry in body.get("tools", [])]
    tool = next(
        (name for name in offered if instruction.startswith(f"Call {name} once")),
        None,
    )
    if (
        prompt == "Look up how to roll back a slot swap" or prompt.startswith(MCP_RETRY_PREFIX)
    ) and (mcp_tools := [name for name in offered if name.startswith("mcp_")]):
        assert mcp_tools == [f"mcp_1_{LEARN_TOOL}"]
        query = prompt if prompt.startswith(MCP_RETRY_PREFIX) else LEARN_QUERY
        reply = chunk(
            choices=[
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {
                                "index": 0,
                                "function": {
                                    "name": mcp_tools[0],
                                    "arguments": json.dumps({"query": query}),
                                },
                            },
                            {
                                "index": 1,
                                "function": {
                                    "name": mcp_tools[0],
                                    "arguments": json.dumps({"query": "Another search"}),
                                },
                            },
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        )
    elif tool:
        assert len(body["tools"]) == 1
        # The custom adapter adds an explicit tool instruction before the shared messages.
        name, args = router_tool_call(body["model"], body["messages"][1:], tool)
        middle = len(args) // 2
        reply = chunk(
            choices=[
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "function": {"name": name, "arguments": args[:middle]}}
                        ]
                    },
                }
            ]
        ) + chunk(
            choices=[
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [{"index": 0, "function": {"arguments": args[middle:]}}]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        )
    elif HTML_TOOL_NAME in offered and prompt == "Create an interactive HTML page with a counter":
        args = json.dumps({"title": "Fixture counter", "html": ROUTER_COUNTER})
        reply = chunk(
            choices=[
                {
                    "index": 0,
                    "delta": {
                        "tool_calls": [
                            {"index": 0, "function": {"name": HTML_TOOL_NAME, "arguments": args}}
                        ]
                    },
                    "finish_reason": "tool_calls",
                }
            ]
        )
    else:
        summary = any(
            message["content"].startswith("Saved CSV result") for message in body["messages"]
        )
        mcp_summary = any(
            message["content"].startswith("MCP result (data): ")
            and LEARN_SOURCE in message["content"]
            for message in body["messages"]
        )
        if summary or mcp_summary:
            assert "tools" not in body
        if mcp_summary:
            text = f"Swap the slots again. [Microsoft Learn]({LEARN_SOURCE})"
        else:
            text = "The total is 42." if summary else f"Custom reply: {prompt}"
        reply = chunk(choices=[{"index": 0, "delta": {"content": text}}]) + chunk(
            choices=[{"index": 0, "delta": {}, "finish_reason": "stop"}]
        )
    return Response(
        200,
        headers={"Content-Type": "text/event-stream"},
        text=reply
        + chunk(choices=[], usage={"prompt_tokens": 6, "completion_tokens": 4, "total_tokens": 10})
        + "data: [DONE]\n\n",
    )


def bearer_mcp_response(request: Request) -> Response:
    assert request.headers.get("Authorization") == f"Bearer {MCP_TEST_TOKEN}"
    body = json.loads(request.content)
    if body["method"] == "tools/call":
        query = body["params"]["arguments"]["query"]
        if query.startswith(MCP_RETRY_PREFIX):
            tool_error = query not in failed_mcp_queries
            failed_mcp_queries.add(query)
            return learn_response(request, query=query, tool_error=tool_error)
    return learn_response(request)


app = create_app(
    BrowserProvider(),
    openrouter_http=AsyncClient(transport=MockTransport(router_response)),
    custom_http=AsyncClient(transport=MockTransport(custom_response)),
    mcp_transport=MockTransport(bearer_mcp_response),
)
