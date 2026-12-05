from collections.abc import AsyncGenerator
from decimal import Decimal, InvalidOperation

from openai import AsyncOpenAI
from openai.types.chat import ChatCompletionMessageParam
from openai.types.completion_usage import CompletionUsage

from clear_sky.generation import (
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    GenerationSettings,
    GenerationStarted,
    ProviderId,
    ReasoningEffort,
    RunCost,
    TokenUsage,
)
from clear_sky.provider_http import provider_stream

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MAX_COMPLETION_TOKENS = 4096


def reported_cost(usage: CompletionUsage) -> RunCost | None:
    raw_cost = (usage.model_extra or {}).get("cost")
    if raw_cost is None:
        return None
    try:
        cost = Decimal(str(raw_cost))
    except InvalidOperation:
        return None
    return RunCost(usd=cost, kind="reported") if cost.is_finite() and cost >= 0 else None


class OpenRouterProvider:
    id: ProviderId = "openrouter"
    name = "OpenRouter"
    supports_tools = False

    def __init__(self, client: AsyncOpenAI) -> None:
        self.client = client
        self.models: tuple[str, ...] = ()

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return ()

    def settings_for(self, model: str, effort: ReasoningEffort | None = None) -> GenerationSettings:
        return {"max_output_tokens": MAX_COMPLETION_TOKENS}

    async def close(self) -> None:
        await self.client.close()

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        messages: list[ChatCompletionMessageParam] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        for message in request.messages:
            if message.role == "user":
                messages.append({"role": "user", "content": message.content})
            else:
                messages.append({"role": "assistant", "content": message.content})

        text: list[str] = []
        resolved_model: str | None = None
        finish_reason: str | None = None
        async with request.measure_step("model_request") as step:
            stream = await self.client.chat.completions.create(
                model=request.model,
                messages=messages,
                max_completion_tokens=MAX_COMPLETION_TOKENS,
                stream=True,
                stream_options={"include_usage": True},
            )
            async with provider_stream(stream):
                async for chunk in stream:
                    if chunk.model and chunk.model != resolved_model and len(chunk.model) <= 128:
                        resolved_model = chunk.model
                        yield GenerationStarted(resolved_model)
                    if chunk.usage is not None:
                        usage = chunk.usage
                        details = usage.prompt_tokens_details
                        step.usage = TokenUsage(
                            input_tokens=usage.prompt_tokens,
                            output_tokens=usage.completion_tokens,
                            total_tokens=usage.total_tokens,
                            cached_input_tokens=details.cached_tokens if details else None,
                        )
                        step.cost = reported_cost(usage)
                    for choice in chunk.choices:
                        if choice.finish_reason is not None:
                            finish_reason = choice.finish_reason
                        if delta := choice.delta.content or choice.delta.refusal:
                            text.append(delta)
                            yield GenerationDelta(delta)
            if finish_reason is None:
                step.status = "interrupted"
            elif finish_reason not in {"stop", "length"} or not text:
                step.status = "failed"

        if step.status != "interrupted":
            yield GenerationFinished(
                text="".join(text) if step.status == "completed" else None,
                resolved_model=resolved_model,
                usage=step.usage,
                cost=step.cost,
                output_limit_reached=finish_reason == "length",
            )
