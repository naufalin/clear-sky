from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from functools import partial
from typing import NotRequired, TypedDict

from openai import AsyncOpenAI
from openai.types.chat import (
    ChatCompletionMessageParam,
    ChatCompletionToolChoiceOptionParam,
    ChatCompletionToolUnionParam,
)
from openai.types.completion_usage import CompletionUsage

from clear_sky.agent_tools import (
    ToolEvent,
    ToolMessage,
    ToolResponse,
    html_tool,
    requested_tools,
    run_tools,
    tool_messages,
)
from clear_sky.artifact_tool import HTML_TOOL_NAME, REVISE_TOOL_NAME
from clear_sky.config import DEFAULT_PREVIEW_LIBRARY_HOSTS
from clear_sky.csv_analysis import CSV_TOOL_NAME
from clear_sky.file_export import file_tool_format
from clear_sky.generation import (
    MAX_REASONING_SUMMARY_CHARS,
    CsvContinuation,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationReasoningSummary,
    GenerationRequest,
    GenerationSettings,
    GenerationStarted,
    GenerationToolCall,
    GenerationToolStarted,
    ProviderId,
    ReasoningEffort,
    RunCost,
    TokenUsage,
    ToolAction,
    format_reasoning_summary,
)
from clear_sky.provider_http import PROVIDER_STREAM_ERROR, provider_stream

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MAX_COMPLETION_TOKENS = 4096
ARTIFACT_ACTIONS: dict[str, ToolAction] = {HTML_TOOL_NAME: "create", REVISE_TOOL_NAME: "revise"}


def reported_cost(usage: CompletionUsage) -> RunCost | None:
    raw_cost = (usage.model_extra or {}).get("cost")
    if raw_cost is None:
        return None
    try:
        cost = Decimal(str(raw_cost))
    except InvalidOperation:
        return None
    return RunCost(usd=cost, kind="reported") if cost.is_finite() and cost >= 0 else None


class ChatOptions(TypedDict):
    model: str
    messages: list[ChatCompletionMessageParam]
    tools: NotRequired[list[ChatCompletionToolUnionParam]]
    tool_choice: NotRequired[ChatCompletionToolChoiceOptionParam]


@dataclass
class ToolCallBuffer:
    name: str = ""
    arguments: list[str] = field(default_factory=list)


def completed_tool_calls(
    calls: dict[int, ToolCallBuffer], offered: set[str]
) -> tuple[GenerationToolCall, ...]:
    if not calls:
        return ()
    first = calls[min(calls)]
    # Some providers propose several searches with the same MCP tool.
    if first.name not in offered or (
        len(calls) > 1
        and (not first.name.startswith("mcp_") or any(c.name != first.name for c in calls.values()))
    ):
        return ()
    return (GenerationToolCall(first.name, "".join(first.arguments)),)


def append_summary_details(parts: dict[int | str | None, str], details: object) -> bool:
    if not isinstance(details, list):
        return False
    changed = False
    for detail in details:
        if not isinstance(detail, dict) or detail.get("type") != "reasoning.summary":
            continue
        text = detail.get("summary")
        if not isinstance(text, str) or not text:
            continue
        index = detail.get("index")
        item_id = detail.get("id")
        key: int | str | None = None
        if type(index) is int:
            key = index
        elif isinstance(item_id, str):
            key = item_id
        previous = parts.get(key, "")
        combined = previous + text[: MAX_REASONING_SUMMARY_CHARS + 1 - len(previous)]
        if combined != previous:
            parts[key] = combined
            changed = True
    return changed


class OpenRouterProvider:
    id: ProviderId = "openrouter"
    name = "OpenRouter"

    def __init__(
        self, client: AsyncOpenAI, *, library_hosts: tuple[str, ...] = DEFAULT_PREVIEW_LIBRARY_HOSTS
    ) -> None:
        self.client = client
        self.models: tuple[str, ...] = ()
        self.tool_models: frozenset[str] = frozenset()
        self.reasoning_models: frozenset[str] = frozenset()
        self.artifact_tool = html_tool(library_hosts)
        self.revision_tool = html_tool(library_hosts, revision=True)

    def supports_tools_for(self, model: str) -> bool:
        return model in self.tool_models

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return ()

    def settings_for(self, model: str, effort: ReasoningEffort | None = None) -> GenerationSettings:
        return {"max_output_tokens": MAX_COMPLETION_TOKENS}

    async def close(self) -> None:
        await self.client.close()

    def request_input(self, request: GenerationRequest, *, enabled: bool) -> ChatOptions:
        items: list[ToolMessage] = (
            tool_messages(request)
            if enabled or request.csv_continuation is not None
            else [
                {"role": message.role, "content": message.content} for message in request.messages
            ]
        )
        messages: list[ChatCompletionMessageParam] = []
        instructions = [request.system_prompt] if request.system_prompt else []
        instructions.extend(item["content"] for item in items if item["role"] == "developer")
        if instructions:
            messages.append({"role": "system", "content": "\n\n".join(instructions)})
        for item in items:
            if item["role"] == "user":
                messages.append({"role": "user", "content": item["content"]})
            elif item["role"] == "assistant":
                messages.append({"role": "assistant", "content": item["content"]})

        options: ChatOptions = {"model": request.model, "messages": messages}
        if enabled:
            tools, forced = requested_tools(request, self.artifact_tool, self.revision_tool)
            if tools:
                options["tools"] = [
                    {
                        "type": "function",
                        "function": {
                            "name": tool["name"],
                            "description": tool.get("description") or "",
                            "parameters": tool["parameters"] or {},
                        },
                    }
                    for tool in tools
                ]
            if forced is not None:
                options["tool_choice"] = {"type": "function", "function": {"name": forced}}
        return options

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        enabled = (
            self.supports_tools_for(request.model)
            if request.tools_enabled is None
            else request.tools_enabled
        )

        def next_artifact(data_json: str) -> ChatOptions:
            # A fresh request works across routers without replaying provider-specific reasoning.
            return self.request_input(
                replace(request, csv_continuation=CsvContinuation("artifact", data_json)),
                enabled=enabled,
            )

        send = partial(
            self.stream_response,
            next_artifact=next_artifact,
            include_reasoning_summary=request.include_reasoning_summary,
        )
        async with aclosing(
            run_tools(
                request,
                self.request_input(request, enabled=enabled),
                send,
                request_options=partial(self.request_input, enabled=enabled),
            )
        ) as events:
            async for event in events:
                yield event

    async def stream_response(
        self,
        options: ChatOptions,
        *,
        next_artifact: Callable[[str], ChatOptions],
        include_reasoning_summary: bool,
    ) -> AsyncGenerator[ToolEvent[ChatOptions], None]:
        text: list[str] = []
        tool_calls: dict[int, ToolCallBuffer] = {}
        offered = {
            tool["function"]["name"]
            for tool in options.get("tools", ())
            if tool["type"] == "function"
        }
        artifact_started = False
        resolved_model: str | None = None
        finish_reason: str | None = None
        usage = None
        cost = None
        extra_body: dict[str, object] = {}
        if offered:
            extra_body["provider"] = {"require_parameters": True}
        if include_reasoning_summary and options["model"] in self.reasoning_models:
            extra_body["reasoning"] = {"summary": "concise"}
        summary_parts: dict[int | str | None, str] = {}
        published_summary = ""
        stream = await self.client.chat.completions.create(
            **options,
            max_completion_tokens=MAX_COMPLETION_TOKENS,
            stream=True,
            stream_options={"include_usage": True},
            extra_body=extra_body or None,
        )
        async with provider_stream(stream):
            async for chunk in stream:
                if chunk.model and chunk.model != resolved_model and len(chunk.model) <= 128:
                    resolved_model = chunk.model
                    yield GenerationStarted(resolved_model)
                if (reported := chunk.usage) is not None:
                    details = reported.prompt_tokens_details
                    usage = TokenUsage(
                        input_tokens=reported.prompt_tokens,
                        output_tokens=reported.completion_tokens,
                        total_tokens=reported.total_tokens,
                        cached_input_tokens=details.cached_tokens if details else None,
                    )
                    cost = reported_cost(reported)
                for choice in chunk.choices:
                    if choice.finish_reason is not None:
                        finish_reason = choice.finish_reason
                    if choice.delta is None:
                        continue
                    if include_reasoning_summary and append_summary_details(
                        summary_parts, (choice.delta.model_extra or {}).get("reasoning_details")
                    ):
                        summary = format_reasoning_summary(summary_parts.values())
                        if summary != published_summary:
                            published_summary = summary
                            yield GenerationReasoningSummary(summary)
                    if "tool_choice" not in options and (
                        delta := choice.delta.content or choice.delta.refusal
                    ):
                        text.append(delta)
                        yield GenerationDelta(delta)
                    for entry in choice.delta.tool_calls or ():
                        if (function := entry.function) is None:
                            continue
                        call = tool_calls.setdefault(entry.index, ToolCallBuffer())
                        call.name += function.name or ""
                        call.arguments.append(function.arguments or "")
                        if (
                            not artifact_started
                            and call.name in offered
                            and call.name in ARTIFACT_ACTIONS
                        ):
                            artifact_started = True
                            yield GenerationToolStarted(ARTIFACT_ACTIONS[call.name])

        if finish_reason is None:
            return
        calls: tuple[GenerationToolCall, ...] = ()
        if finish_reason == "tool_calls":
            calls = completed_tool_calls(tool_calls, offered)
        tool_expected = (
            bool(tool_calls) or "tool_choice" in options or finish_reason == "tool_calls"
        )
        text_finished = finish_reason in ("stop", "length") and bool(text) and not tool_expected
        yield ToolResponse(
            GenerationFinished(
                text="".join(text) if text_finished else None,
                resolved_model=resolved_model,
                usage=usage,
                cost=cost,
                tool_calls=calls,
                tool_failed=tool_expected and not calls,
                csv_error="The model did not finish a single MCP tool request."
                if not calls and any(call.name.startswith("mcp_") for call in tool_calls.values())
                else None,
                output_limit_reached=finish_reason == "length",
                provider_error=PROVIDER_STREAM_ERROR if finish_reason == "error" else None,
            ),
            continuation=next_artifact,
            csv_started=any(call.name == CSV_TOOL_NAME for call in tool_calls.values()),
            completed=text_finished or bool(calls),
            file_export_started=next(
                (
                    kind
                    for call in tool_calls.values()
                    if call.name in offered and (kind := file_tool_format(call.name)) is not None
                ),
                None,
            ),
        )
