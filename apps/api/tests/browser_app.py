import asyncio
from collections.abc import AsyncGenerator
from decimal import Decimal

from clear_sky.generation import (
    DeterministicProvider,
    GenerationDelta,
    GenerationEvent,
    GenerationFinished,
    GenerationRequest,
    RunCost,
    TokenUsage,
)
from clear_sky.main import create_app
from clear_sky.pricing import STANDARD_RATES_DATE, STANDARD_RATES_SOURCE


class BrowserProvider(DeterministicProvider):
    models = (
        *DeterministicProvider.models, "test-failure", "test-interruption",
        "test-stall", "test-closure", "test-priced",
    )

    def __init__(self) -> None:
        self.stalled: set[str] = set()

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        match request.model:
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
                yield GenerationFinished(
                    text="Usage is available.",
                    resolved_model="test-priced-snapshot",
                    usage=TokenUsage(input_tokens=10, output_tokens=2, total_tokens=12, cached_input_tokens=1),
                    cost=RunCost(
                        usd=Decimal("0.000015825"),
                        kind="estimated",
                        source=STANDARD_RATES_SOURCE,
                        rate_date=STANDARD_RATES_DATE,
                    ),
                )
            case _:
                async for event in super().stream(request):
                    yield event


app = create_app(BrowserProvider())
