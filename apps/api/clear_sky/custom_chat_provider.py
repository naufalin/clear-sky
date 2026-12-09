from collections.abc import AsyncGenerator

import httpx2
from openai.types.chat import ChatCompletionChunk, ChatCompletionMessageParam

from clear_sky.agent_tools import tool_messages
from clear_sky.generation import (
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    GenerationSettings,
    GenerationStarted,
    ProviderId,
    ReasoningEffort,
    TokenUsage,
)
from clear_sky.openrouter_provider import reported_cost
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
    ) -> None:
        self.http = http
        self.base_url = base_url
        self.key = key
        self.id = provider_id
        self.name = name
        self.models = models

    def supports_tools_for(self, model: str) -> bool:
        return False

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return ()

    def settings_for(self, model: str, effort: ReasoningEffort | None = None) -> GenerationSettings:
        return {"max_output_tokens": CHAT_MAX_TOKENS, "provider_name": self.name}

    async def close(self) -> None:
        # The app owns the shared HTTP client.
        pass

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        messages: list[ChatCompletionMessageParam] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        items = (
            tool_messages(request)
            if request.csv_continuation is not None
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

        text: list[str] = []
        length = 0
        resolved_model = finish_reason = error = None
        done = False
        step_kind = "summary_request" if request.csv_continuation is not None else "model_request"
        async with request.measure_step(step_kind) as step:
            try:
                async with self.http.stream(
                    "POST",
                    f"{self.base_url}/chat/completions",
                    headers={"Authorization": f"Bearer {self.key}", "Accept": "text/event-stream"},
                    json={
                        "model": request.model,
                        "messages": messages,
                        "max_tokens": CHAT_MAX_TOKENS,
                        "stream": True,
                    },
                ) as response:
                    if isinstance(response.stream, httpx2.AsyncByteStream):
                        response.stream = ShieldedResponseBody(response.stream)
                    response.raise_for_status()
                    async for data in stream_data(response):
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
                            step.usage = TokenUsage(
                                input_tokens=reported.prompt_tokens,
                                cached_input_tokens=details.cached_tokens if details else None,
                                output_tokens=reported.completion_tokens,
                                total_tokens=reported.total_tokens,
                            )
                            step.cost = reported_cost(reported)
                        if not chunk.choices:
                            continue
                        choice = chunk.choices[0]
                        finish_reason = choice.finish_reason or finish_reason
                        if delta := choice.delta.content:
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
            if length > MAX_REPLY_CHARS:
                error = "The provider reply exceeded the text limit."
            if error is None and (not done or finish_reason not in ("stop", "length") or not text):
                error = (
                    "The provider reached its output limit before sending an answer."
                    if finish_reason == "length"
                    else PROVIDER_STREAM_ERROR
                )
            if error is not None:
                step.status = "failed"
        yield GenerationFinished(
            text="".join(text) if error is None else None,
            resolved_model=resolved_model,
            usage=step.usage,
            cost=step.cost,
            output_limit_reached=finish_reason == "length",
            provider_error=error,
        )
