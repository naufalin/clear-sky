from collections.abc import AsyncGenerator, AsyncIterator

from anyio import CancelScope
from httpx2 import AsyncByteStream
from openai import AsyncOpenAI
from openai.types.responses import Response, ResponseInputParam

from clear_sky.generation import (
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    GenerationSettings,
    GenerationStarted,
    TokenUsage,
)
from clear_sky.pricing import estimate_openai_cost

MAX_OUTPUT_TOKENS = 4096


class ShieldedResponseBody(AsyncByteStream):
    def __init__(self, body: AsyncByteStream) -> None:
        self.body = body

    def __aiter__(self) -> AsyncIterator[bytes]:
        return self.body.__aiter__()

    async def aclose(self) -> None:
        # HTTPX marks the response closed before it awaits transport cleanup.
        with CancelScope(shield=True):
            await self.body.aclose()


def response_text(response: Response) -> str:
    return "".join(
        part.text if part.type == "output_text" else part.refusal
        for item in response.output
        if item.type == "message"
        for part in item.content
    )


def result_from_response(response: Response, *, completed: bool) -> GenerationFinished:
    usage = None
    cache_write_tokens = 0
    if (reported := response.usage) is not None:
        details = reported.input_tokens_details
        usage = TokenUsage(
            input_tokens=reported.input_tokens,
            output_tokens=reported.output_tokens,
            total_tokens=reported.total_tokens,
            cached_input_tokens=details.cached_tokens if details else None,
        )
        cache_write_tokens = getattr(details, "cache_write_tokens", 0) or 0
    return GenerationFinished(
        text=response_text(response) if completed else None,
        resolved_model=response.model,
        usage=usage,
        cost=estimate_openai_cost(response.model, usage, response.service_tier, cache_write_tokens),
    )


class OpenAIProvider:
    name = "OpenAI"
    settings: GenerationSettings = {
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "store": False,
        "service_tier": "default",
    }

    def __init__(self, client: AsyncOpenAI, models: tuple[str, ...]) -> None:
        self.client = client
        self.models = models

    async def close(self) -> None:
        await self.client.close()

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        inputs: ResponseInputParam = [
            {"role": message.role, "content": message.content}
            for message in request.messages
        ]
        stream = await self.client.responses.create(
            model=request.model,
            input=inputs,
            instructions=request.system_prompt,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            store=False,
            service_tier="default",
            stream=True,
        )
        try:
            body = stream.response.stream
            if isinstance(body, AsyncByteStream):
                stream.response.stream = ShieldedResponseBody(body)
            async for event in stream:
                if event.type == "response.created":
                    yield GenerationStarted(event.response.model)
                elif event.type in ("response.output_text.delta", "response.refusal.delta"):
                    yield GenerationDelta(event.delta)
                elif event.type in ("response.completed", "response.failed", "response.incomplete"):
                    yield result_from_response(event.response, completed=event.type == "response.completed")
                    return
                elif event.type == "error":
                    yield GenerationFinished(text=None)
                    return
        finally:
            with CancelScope(shield=True):
                await stream.close()
