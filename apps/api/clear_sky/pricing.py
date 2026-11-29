from datetime import date
from decimal import Decimal

from clear_sky.generation import RunCost, TokenUsage

STANDARD_RATES_SOURCE = "https://developers.openai.com/api/docs/pricing"
STANDARD_RATES_DATE = date(2026, 11, 29)

# USD per million uncached input, cached input, and output tokens.
MINI_RATES = (Decimal("0.75"), Decimal("0.075"), Decimal("4.50"))
NANO_RATES = (Decimal("0.20"), Decimal("0.02"), Decimal("1.25"))
STANDARD_RATES = {
    "gpt-5.4-mini": MINI_RATES,
    "gpt-5.4-mini-2026-03-17": MINI_RATES,
    "gpt-5.4-nano": NANO_RATES,
    "gpt-5.4-nano-2026-03-17": NANO_RATES,
}


def estimate_openai_cost(
    model: str,
    usage: TokenUsage | None,
    service_tier: str | None,
    cache_write_tokens: int,
) -> RunCost | None:
    rates = STANDARD_RATES.get(model)
    if rates is None or usage is None or service_tier not in (None, "default") or cache_write_tokens:
        return None
    cached = usage.cached_input_tokens
    if cached is None or not 0 <= cached <= usage.input_tokens:
        return None

    input_rate, cached_rate, output_rate = rates
    cost = (
        (usage.input_tokens - cached) * input_rate
        + cached * cached_rate
        + usage.output_tokens * output_rate
    ) / 1_000_000
    return RunCost(
        usd=cost, kind="estimated", source=STANDARD_RATES_SOURCE, rate_date=STANDARD_RATES_DATE
    )
