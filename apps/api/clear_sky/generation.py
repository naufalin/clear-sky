import asyncio
from collections.abc import AsyncGenerator, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

Role = Literal["user", "assistant"]


@dataclass(frozen=True)
class PromptMessage:
    role: Role
    content: str


class GenerationProvider(Protocol):
    model: str

    def stream(self, messages: Sequence[PromptMessage]) -> AsyncGenerator[str, None]: ...


class DeterministicProvider:
    model = "deterministic"

    async def stream(self, messages: Sequence[PromptMessage]) -> AsyncGenerator[str, None]:
        previous_user = next(
            (message for message in reversed(messages[:-1]) if message.role == "user"), None
        )
        if previous_user:
            yield f"Earlier messages: {len(messages) - 1}. Earlier you said: {previous_user.content}\n"
        yield "You said:"
        await asyncio.sleep(0.3)
        yield f" {messages[-1].content}"
