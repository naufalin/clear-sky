import asyncio
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from clear_sky.artifact_tool import DEMO_ARTIFACT, DEMO_PROMPT, HTML_TOOL_NAME

Role = Literal["user", "assistant"]
GenerationSettings = dict[str, bool | int | str]


class PromptMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Role
    content: str


class TokenUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_input_tokens: int | None = None


class RunCost(BaseModel):
    usd: Decimal
    kind: Literal["reported", "estimated"]
    source: str | None = None
    rate_date: date | None = None


@dataclass(frozen=True)
class GenerationRequest:
    model: str
    system_prompt: str | None
    messages: tuple[PromptMessage, ...]


@dataclass(frozen=True)
class GenerationStarted:
    resolved_model: str


@dataclass(frozen=True)
class GenerationDelta:
    text: str


@dataclass(frozen=True)
class GenerationToolCall:
    name: str
    arguments: str


@dataclass(frozen=True)
class GenerationFinished:
    text: str | None
    resolved_model: str | None = None
    usage: TokenUsage | None = None
    cost: RunCost | None = None
    tool_calls: tuple[GenerationToolCall, ...] = ()
    tool_failed: bool = False


GenerationEvent = GenerationStarted | GenerationDelta | GenerationFinished


class GenerationProvider(Protocol):
    name: str
    models: tuple[str, ...]
    settings: GenerationSettings

    def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]: ...

    async def close(self) -> None: ...


class DeterministicProvider:
    name = "Deterministic provider"
    models: tuple[str, ...] = ("deterministic", "deterministic-alt")
    settings: GenerationSettings = {}

    async def close(self) -> None:
        pass

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        messages = request.messages
        if messages[-1].content.casefold() == DEMO_PROMPT.casefold():
            yield GenerationFinished(
                text=None,
                tool_calls=(GenerationToolCall(HTML_TOOL_NAME, DEMO_ARTIFACT.model_dump_json()),),
            )
            return
        previous_user = next(
            (message for message in reversed(messages[:-1]) if message.role == "user"), None
        )
        lead = (
            f"Earlier messages: {len(messages) - 1}. Earlier you said: {previous_user.content}\n"
            if previous_user else ""
        )
        if lead:
            yield GenerationDelta(lead)
        yield GenerationDelta("You said:")
        await asyncio.sleep(0.3)
        ending = f" {messages[-1].content}"
        yield GenerationDelta(ending)
        yield GenerationFinished(text=lead + "You said:" + ending)
