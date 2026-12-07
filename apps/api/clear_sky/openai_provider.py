from collections.abc import AsyncGenerator
from contextlib import aclosing
from dataclasses import replace
from functools import partial
from typing import Literal, NotRequired, TypedDict, cast

from openai import AsyncOpenAI
from openai.types.responses import (
    FunctionToolParam,
    Response,
    ResponseInputItemParam,
    ResponseInputParam,
    ToolChoiceFunctionParam,
)
from openai.types.shared_params import Reasoning

from clear_sky.agent_tools import (
    ToolEvent,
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
    TokenUsage,
    format_reasoning_summary,
)
from clear_sky.pricing import estimate_openai_cost
from clear_sky.provider_http import PROVIDER_STREAM_ERROR, provider_stream

MAX_OUTPUT_TOKENS = 4096
DEFAULT_EFFORTS: dict[str, ReasoningEffort] = {"gpt-6-luna": "low"}
STANDARD_EFFORTS: tuple[ReasoningEffort, ...] = ("low", "medium", "high", "xhigh")
MINI_EFFORTS: tuple[ReasoningEffort, ...] = ("none", *STANDARD_EFFORTS)
REASONING_OPTIONS: dict[str, tuple[ReasoningEffort, ...]] = {
    "gpt-5.4-mini": MINI_EFFORTS,
    "gpt-5.4-mini-2026-03-17": MINI_EFFORTS,
    "gpt-5.4-nano": MINI_EFFORTS,
    "gpt-5.4-nano-2026-03-17": MINI_EFFORTS,
    "gpt-6-luna": (*MINI_EFFORTS, "max"),
    "gpt-6.1-terra": (*MINI_EFFORTS, "max"),
    "gpt-6.2-sol": (*STANDARD_EFFORTS, "max"),
    "gpt-6.2-astra": (*STANDARD_EFFORTS, "max"),
}


def response_text(response: Response) -> str:
    return "".join(
        part.text if part.type == "output_text" else part.refusal
        for item in response.output
        if item.type == "message"
        for part in item.content
    )


def result_from_response(
    response: Response, *, completed: bool, artifact_started: bool
) -> GenerationFinished:
    usage = None
    cache_write_tokens = None
    write_details = None
    if (reported := response.usage) is not None:
        details = reported.input_tokens_details
        usage = TokenUsage(
            input_tokens=reported.input_tokens,
            output_tokens=reported.output_tokens,
            total_tokens=reported.total_tokens,
            cached_input_tokens=details.cached_tokens if details else None,
        )
        cache_write_tokens = getattr(details, "cache_write_tokens", None)
        write_details = details.cache_write_tokens_details if details is not None else None
    calls = [item for item in response.output if item.type == "function_call"]
    unfinished_call = any(call.status in {"in_progress", "incomplete"} for call in calls)
    tool_failed = unfinished_call or (
        not completed
        and (
            artifact_started
            or any(
                call.name in (HTML_TOOL_NAME, REVISE_TOOL_NAME)
                or file_tool_format(call.name) is not None
                for call in calls
            )
        )
    )
    return GenerationFinished(
        text=response_text(response) if completed else None,
        tool_calls=tuple(
            GenerationToolCall(call.name, call.arguments)
            for call in calls
            if completed and not tool_failed
        ),
        tool_failed=tool_failed,
        output_limit_reached=(
            response.incomplete_details is not None
            and response.incomplete_details.reason == "max_output_tokens"
        ),
        resolved_model=response.model,
        usage=usage,
        cost=estimate_openai_cost(
            response.model,
            usage,
            response.service_tier,
            cache_write_tokens,
            write_30m_tokens=write_details.ttl_30m_tokens if write_details is not None else None,
            write_12h_tokens=write_details.ttl_12h_tokens if write_details is not None else None,
        ),
    )


class ResponsesInput(TypedDict):
    model: str
    input: ResponseInputParam
    instructions: str | None
    tools: list[FunctionToolParam]
    parallel_tool_calls: Literal[False]
    tool_choice: NotRequired[ToolChoiceFunctionParam]
    reasoning: NotRequired[Reasoning]


def csv_artifact_continuation(
    options: ResponsesInput, response: Response, data_json: str
) -> ResponsesInput:
    # Preserve the order of the response items, including encrypted reasoning.
    replay = [
        cast(ResponseInputItemParam, item.model_dump(mode="json", exclude_none=True))
        for item in response.output
    ]
    (call,) = (item for item in response.output if item.type == "function_call")
    tool_output: ResponseInputItemParam = {
        "type": "function_call_output",
        "call_id": call.call_id,
        "output": data_json,
    }
    return {
        **options,
        "input": [*options["input"], *replay, tool_output],
        "tool_choice": {"type": "function", "name": HTML_TOOL_NAME},
    }


class OpenAIProvider:
    id: ProviderId = "openai"
    name = "OpenAI"

    def supports_tools_for(self, model: str) -> bool:
        return True

    def __init__(
        self,
        client: AsyncOpenAI,
        models: tuple[str, ...],
        *,
        library_hosts: tuple[str, ...] = DEFAULT_PREVIEW_LIBRARY_HOSTS,
    ) -> None:
        self.client = client
        self.models = models
        self.artifact_tool = html_tool(library_hosts)
        self.revision_tool = html_tool(library_hosts, revision=True)

    async def close(self) -> None:
        await self.client.close()

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return REASONING_OPTIONS.get(model, ())

    def settings_for(self, model: str, effort: ReasoningEffort | None = None) -> GenerationSettings:
        settings: GenerationSettings = {
            "max_output_tokens": MAX_OUTPUT_TOKENS,
            "store": False,
            "service_tier": "default",
            "parallel_tool_calls": False,
        }
        if (effective := effort or DEFAULT_EFFORTS.get(model)) is not None:
            settings["reasoning_effort"] = effective
        return settings

    def request_input(self, request: GenerationRequest) -> ResponsesInput:
        tools, forced = requested_tools(request, self.artifact_tool, self.revision_tool)
        options: ResponsesInput = {
            "model": request.model,
            "input": [
                {"role": item["role"], "content": item["content"]}
                for item in tool_messages(request)
            ],
            "instructions": request.system_prompt,
            "tools": tools,
            "parallel_tool_calls": False,
        }
        effort = request.reasoning_effort or DEFAULT_EFFORTS.get(request.model)
        reasoning: Reasoning = {}
        if effort is not None:
            reasoning["effort"] = effort
        if (
            request.include_reasoning_summary
            and request.model in REASONING_OPTIONS
            and effort != "none"
        ):
            reasoning["summary"] = "concise"
        if reasoning:
            options["reasoning"] = reasoning
        if forced is not None:
            options["tool_choice"] = {"type": "function", "name": forced}
        return options

    async def count_input_tokens(self, request: GenerationRequest) -> int:
        return await self.count_response_input(self.request_input(request))

    async def count_response_input(self, options: ResponsesInput) -> int:
        counted = await self.client.responses.input_tokens.count(**options)
        if type(counted.input_tokens) is not int or counted.input_tokens < 0:
            raise ValueError("The provider returned an invalid input token count.")
        return counted.input_tokens

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        async def authorize_continuation(options: ResponsesInput) -> None:
            if (authorize := request.authorize_continuation) is not None:
                await authorize(options["model"], lambda: self.count_response_input(options))

        async with aclosing(
            run_tools(
                request,
                self.request_input(request),
                self.stream_response,
                request_options=self.request_input,
                authorize_continuation=authorize_continuation,
            )
        ) as events:
            async for event in events:
                yield event

    async def stream_response(
        self, options: ResponsesInput
    ) -> AsyncGenerator[ToolEvent[ResponsesInput], None]:
        stream = await self.client.responses.create(
            **options,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False,
            service_tier="default",
            stream=True,
        )
        async with provider_stream(stream):
            artifact_started = False
            csv_started = False
            file_export_started = None
            summary_requested = bool(options.get("reasoning", {}).get("summary"))
            summary_parts: dict[tuple[int, int], str] = {}
            published_summary = ""
            async for event in stream:
                if event.type == "response.created":
                    yield GenerationStarted(event.response.model)
                elif summary_requested and (
                    event.type == "response.reasoning_summary_text.delta"
                    or event.type == "response.reasoning_summary_text.done"
                ):
                    key = (event.output_index, event.summary_index)
                    text = (
                        summary_parts.get(key, "") + event.delta
                        if event.type == "response.reasoning_summary_text.delta"
                        else event.text
                    )
                    summary_parts[key] = text[: MAX_REASONING_SUMMARY_CHARS + 1]
                    summary = format_reasoning_summary(
                        part for _, part in sorted(summary_parts.items())
                    )
                    if summary != published_summary:
                        published_summary = summary
                        yield GenerationReasoningSummary(summary)
                elif (
                    event.type == "response.output_text.delta"
                    or event.type == "response.refusal.delta"
                ):
                    if "tool_choice" not in options:
                        yield GenerationDelta(event.delta)
                elif event.type == "response.output_item.added":
                    item = event.item
                    if item.type == "function_call" and item.name in (
                        HTML_TOOL_NAME,
                        REVISE_TOOL_NAME,
                    ):
                        artifact_started = True
                        yield GenerationToolStarted(
                            "create" if item.name == HTML_TOOL_NAME else "revise"
                        )
                    elif item.type == "function_call" and item.name == CSV_TOOL_NAME:
                        csv_started = True
                    elif (
                        item.type == "function_call"
                        and (file_format := file_tool_format(item.name)) is not None
                    ):
                        file_export_started = file_format
                elif (
                    event.type == "response.completed"
                    or event.type == "response.failed"
                    or event.type == "response.incomplete"
                ):
                    if summary_requested:
                        for output_index, item in enumerate(event.response.output):
                            if item.type == "reasoning":
                                for summary_index, part in enumerate(item.summary):
                                    summary_parts[output_index, summary_index] = part.text[
                                        : MAX_REASONING_SUMMARY_CHARS + 1
                                    ]
                        summary = format_reasoning_summary(
                            part for _, part in sorted(summary_parts.items())
                        )
                        if summary != published_summary:
                            yield GenerationReasoningSummary(summary)
                    result = result_from_response(
                        event.response,
                        completed=event.type == "response.completed",
                        artifact_started=artifact_started,
                    )
                    if event.type == "response.failed":
                        result = replace(result, provider_error=PROVIDER_STREAM_ERROR)
                    yield ToolResponse(
                        result,
                        partial(csv_artifact_continuation, options, event.response),
                        csv_started,
                        event.type == "response.completed",
                        file_export_started,
                    )
                    return
                elif event.type == "error":
                    yield ToolResponse(
                        GenerationFinished(
                            text=None,
                            tool_failed=artifact_started,
                            provider_error=PROVIDER_STREAM_ERROR,
                        ),
                        csv_started=csv_started,
                        file_export_started=file_export_started,
                    )
                    return
