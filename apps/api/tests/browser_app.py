import asyncio
import json
from collections.abc import AsyncGenerator
from decimal import Decimal

from httpx2 import AsyncClient, MockTransport, Request, Response

from clear_sky.artifact_tool import HTML_TOOL_NAME, REVISE_TOOL_NAME, HtmlArtifactInput
from clear_sky.generation import (
    DeterministicProvider,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    GenerationToolCall,
    GenerationToolStarted,
    ReasoningEffort,
    RunCost,
    TokenUsage,
)
from clear_sky.main import create_app
from clear_sky.pricing import STANDARD_RATES_DATE, STANDARD_RATES_SOURCE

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
    )

    def __init__(self) -> None:
        self.stalled: set[str] = set()

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return (
            ("low", "high") if model == "test-agent-controls" else super().reasoning_options(model)
        )

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        match request.model:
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
                    }
                ]
            },
        )

    assert request.url.path == "/api/v1/chat/completions"
    body = json.loads(request.content)
    assert body["model"] == "deterministic"
    assert body["stream"] and body["stream_options"]["include_usage"]
    assert "tools" not in body
    prompt = body["messages"][-1]["content"]
    if prompt == "Fail a provider run":
        return Response(502, json={"error": {"message": "Test route unavailable."}})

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

    chunks = (
        chunk(
            choices=[{"index": 0, "delta": {"content": "Router reply: "}, "finish_reason": None}]
        ),
        chunk(choices=[{"index": 0, "delta": {"content": prompt}, "finish_reason": "stop"}]),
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


app = create_app(
    BrowserProvider(), openrouter_http=AsyncClient(transport=MockTransport(router_response))
)
