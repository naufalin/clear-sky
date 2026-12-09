from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import replace
from functools import partial

import httpx2
from openai.types.chat import ChatCompletionChunk, ChatCompletionMessageParam

from clear_sky.agent_tools import (
    ToolEvent,
    ToolResponse,
    html_tool,
    requested_tools,
    run_tools,
    tool_messages,
)
from clear_sky.config import DEFAULT_PREVIEW_LIBRARY_HOSTS
from clear_sky.csv_analysis import CSV_TOOL_NAME
from clear_sky.file_export import file_tool_format
from clear_sky.generation import (
    CsvContinuation,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    GenerationSettings,
    GenerationStarted,
    GenerationToolStarted,
    ProviderId,
    ReasoningEffort,
    TokenUsage,
)
from clear_sky.openrouter_provider import (
    ARTIFACT_ACTIONS,
    ChatOptions,
    ToolCallBuffer,
    completed_tool_calls,
    reported_cost,
)
from clear_sky.provider_http import (
    PROVIDER_STREAM_ERROR,
    ShieldedResponseBody,
    provider_http_failure,
)

SUBQ_BASE_URL = "https://api.subq.ai/v1"
SUBQ_DEFAULT_MODEL = "subq-savant-latest"
CHAT_MAX_TOKENS = 8192
MAX_REPLY_CHARS = 100_000
MAX_STREAM_BYTES = 4 * 1024 * 1024


async def stream_data(response: httpx2.Response) -> AsyncGenerator[bytes, None]:
    # Bound the full stream, including reasoning and incomplete SSE lines.
    buffer = b""
    fields: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > MAX_STREAM_BYTES:
            raise ValueError("Provider stream exceeded the byte limit.")
        *lines, buffer = (buffer + chunk).split(b"\n")
        for line in lines:
            line = line.removesuffix(b"\r")
            if line.startswith(b"data:"):
                fields.append(line[5:].removeprefix(b" "))
            elif line == b"" and fields:
                yield b"\n".join(fields)
                fields.clear()


class CustomChatProvider:
    def __init__(
        self,
        http: httpx2.AsyncClient,
        *,
        base_url: str,
        key: str,
        provider_id: ProviderId,
        name: str,
        models: tuple[str, ...],
        tool_models: frozenset[str] = frozenset(),
        library_hosts: tuple[str, ...] = DEFAULT_PREVIEW_LIBRARY_HOSTS,
    ) -> None:
        self.http = http
        self.base_url = base_url
        self.key = key
        self.id = provider_id
        self.name = name
        self.models = models
        self.tool_models = tool_models
        self.artifact_tool = html_tool(library_hosts)
        self.revision_tool = html_tool(library_hosts, revision=True)

    def supports_tools_for(self, model: str) -> bool:
        return model in self.tool_models or (self.id == "subq" and model.startswith("subq-savant-"))

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return ()

    def settings_for(self, model: str, effort: ReasoningEffort | None = None) -> GenerationSettings:
        return {"max_output_tokens": CHAT_MAX_TOKENS, "provider_name": self.name}

    async def close(self) -> None:
        # The app owns the shared HTTP client.
        pass

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        enabled = (
            self.supports_tools_for(request.model)
            if request.tools_enabled is None
            else request.tools_enabled
        )

        def next_artifact(data_json: str) -> tuple[ChatOptions, str | None]:
            return options(
                replace(request, csv_continuation=CsvContinuation("artifact", data_json))
            )

        def options(with_request: GenerationRequest) -> tuple[ChatOptions, str | None]:
            return self.request_input(with_request, enabled=enabled)

        send = partial(self.stream_response, next_artifact=next_artifact)
        async with aclosing(
            run_tools(request, options(request), send, request_options=options)
        ) as events:
            async for event in events:
                yield event

    def request_input(
        self, request: GenerationRequest, *, enabled: bool
    ) -> tuple[ChatOptions, str | None]:
        messages: list[ChatCompletionMessageParam] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        items = (
            tool_messages(request)
            if enabled or request.csv_continuation is not None
            else [
                {"role": message.role, "content": message.content} for message in request.messages
            ]
        )
        for item in items:
            role = item["role"]
            if role == "developer":
                messages.append({"role": "system", "content": item["content"]})
            elif role == "user":
                messages.append({"role": "user", "content": item["content"]})
            elif role == "assistant":
                messages.append({"role": "assistant", "content": item["content"]})

        options: ChatOptions = {"model": request.model, "messages": messages}
        if not enabled:
            return options, None

        tools, expected = requested_tools(request, self.artifact_tool, self.revision_tool)
        if expected:
            tools = [tool for tool in tools if tool["name"] == expected]
            messages.insert(
                0, {"role": "system", "content": f"Call {expected} once to complete this request."}
            )
        if tools:
            options["tool_choice"] = "auto"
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
        return options, expected

    async def stream_response(
        self,
        request: tuple[ChatOptions, str | None],
        *,
        next_artifact: Callable[[str], tuple[ChatOptions, str | None]],
    ) -> AsyncGenerator[ToolEvent[tuple[ChatOptions, str | None]], None]:
        options, expected = request
        offered = {
            tool["function"]["name"]
            for tool in options.get("tools", ())
            if tool["type"] == "function"
        }
        text: list[str] = []
        length = 0
        resolved_model = finish_reason = error = None
        done = False
        usage = cost = None
        calls_by_index: dict[int, ToolCallBuffer] = {}
        artifact_started = False
        try:
            async with self.http.stream(
                "POST",
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.key}", "Accept": "text/event-stream"},
                json={**options, "max_tokens": CHAT_MAX_TOKENS, "stream": True},
            ) as response:
                if isinstance(response.stream, httpx2.AsyncByteStream):
                    response.stream = ShieldedResponseBody(response.stream)
                response.raise_for_status()
                async with aclosing(stream_data(response)) as data_events:
                    async for data in data_events:
                        if data == b"[DONE]":
                            done = True
                            break
                        chunk = ChatCompletionChunk.model_validate_json(data)
                        if (
                            chunk.model
                            and chunk.model != resolved_model
                            and len(chunk.model) <= 128
                        ):
                            resolved_model = chunk.model
                            yield GenerationStarted(resolved_model)
                        if (reported := chunk.usage) is not None:
                            details = reported.prompt_tokens_details
                            usage = TokenUsage(
                                input_tokens=reported.prompt_tokens,
                                cached_input_tokens=details.cached_tokens if details else None,
                                output_tokens=reported.completion_tokens,
                                total_tokens=reported.total_tokens,
                            )
                            cost = reported_cost(reported)
                        if not chunk.choices:
                            continue
                        choice = chunk.choices[0]
                        finish_reason = choice.finish_reason or finish_reason
                        if choice.delta is None:
                            continue
                        for entry in choice.delta.tool_calls or ():
                            call = calls_by_index.setdefault(entry.index, ToolCallBuffer())
                            if (function := entry.function) is not None:
                                call.name += function.name or ""
                                call.arguments.append(function.arguments or "")
                            if (
                                not artifact_started
                                and call.name in offered
                                and (action := ARTIFACT_ACTIONS.get(call.name)) is not None
                            ):
                                artifact_started = True
                                yield GenerationToolStarted(action)
                        if not expected and not calls_by_index and (delta := choice.delta.content):
                            length += len(delta)
                            if length > MAX_REPLY_CHARS:
                                break
                            text.append(delta)
                            yield GenerationDelta(delta)
        except httpx2.HTTPStatusError as exc:
            error = provider_http_failure(exc.response.status_code)
        except httpx2.TimeoutException:
            error = "The provider timed out."
        except httpx2.RequestError:
            error = "Could not connect to the provider."
        except ValueError:
            error = PROVIDER_STREAM_ERROR

        tool_expected = bool(expected or calls_by_index or finish_reason == "tool_calls")
        calls = (
            completed_tool_calls(calls_by_index, offered)
            if done and error is None and finish_reason == "tool_calls"
            else ()
        )
        text_finished = (
            done and finish_reason in ("stop", "length") and bool(text) and not tool_expected
        )
        if length > MAX_REPLY_CHARS:
            error = "The provider reply exceeded the text limit."
        elif error is None and (
            not done
            or finish_reason not in ("stop", "length", "tool_calls")
            or (not tool_expected and not text_finished)
        ):
            error = (
                "The provider reached its output limit before sending an answer."
                if done and finish_reason == "length"
                else PROVIDER_STREAM_ERROR
            )
        selected = calls[0].name if calls else expected
        yield ToolResponse(
            GenerationFinished(
                text="".join(text) if text_finished and error is None else None,
                resolved_model=resolved_model,
                usage=usage,
                cost=cost,
                tool_calls=calls,
                tool_failed=tool_expected and not calls,
                csv_error="The model did not finish a single MCP tool request."
                if not calls
                and any(call.name.startswith("mcp_") for call in calls_by_index.values())
                else None,
                output_limit_reached=finish_reason == "length",
                provider_error=error,
            ),
            continuation=next_artifact,
            csv_started=selected == CSV_TOOL_NAME,
            completed=error is None and (text_finished or bool(calls)),
            file_export_started=file_tool_format(selected) if selected else None,
        )
