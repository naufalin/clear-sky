from dataclasses import dataclass, replace
from datetime import date
from decimal import Decimal

from clear_sky.generation import RunCost, TokenUsage

STANDARD_RATES_SOURCE = "https://developers.openai.com/api/docs/pricing"
STANDARD_RATES_DATE = date(2026, 12, 1)
TOKENS_PER_MILLION = 1_000_000
MIN_CACHEABLE_INPUT = 1_024
WRITE_30M_MULTIPLIER = Decimal("1.25")
WRITE_12H_MULTIPLIER = Decimal("2.5")


@dataclass(frozen=True)
class TextRates:
    input: Decimal
    cached_input: Decimal
    output: Decimal
    long_context_after: int | None = None
    bills_cache_writes: bool = False


# USD per million uncached input, cached input, and output tokens.
MINI_RATES = TextRates(Decimal("0.75"), Decimal("0.075"), Decimal("4.50"))
NANO_RATES = TextRates(Decimal("0.20"), Decimal("0.02"), Decimal("1.25"))
STANDARD_RATES = {
    "gpt-5.4-mini": MINI_RATES,
    "gpt-5.4-mini-2026-03-17": MINI_RATES,
    "gpt-5.4-nano": NANO_RATES,
    "gpt-5.4-nano-2026-03-17": NANO_RATES,
    "gpt-6-luna": TextRates(Decimal("0.10"), Decimal("0.01"), Decimal("0.50"), 272_000, True),
    "gpt-6.1-terra": TextRates(Decimal("1.00"), Decimal("0.05"), Decimal("5.00"), 272_000, True),
    "gpt-6.2-sol": TextRates(Decimal("2.00"), Decimal("0.10"), Decimal("10.00"), 272_000, True),
    "gpt-6.2-astra": TextRates(Decimal("8.00"), Decimal("0.40"), Decimal("40.00"), 272_000, True),
}


def rates_for(model: str, input_tokens: int) -> TextRates | None:
    rates = STANDARD_RATES.get(model)
    if (
        rates is not None
        and rates.long_context_after is not None
        and input_tokens > rates.long_context_after
    ):
        return replace(
            rates,
            input=rates.input * 2,
            cached_input=rates.cached_input * 2,
            output=rates.output * Decimal("1.5"),
        )
    return rates


def standard_cost_ceiling(model: str, input_tokens: int, output_cap: int) -> Decimal:
    rates = rates_for(model, input_tokens)
    if rates is None:
        raise ValueError("A standard rate is required to reserve spend.")
    input_rate = rates.input
    if rates.bills_cache_writes and input_tokens >= MIN_CACHEABLE_INPUT:
        input_rate *= WRITE_12H_MULTIPLIER
    return (input_tokens * input_rate + output_cap * rates.output) / TOKENS_PER_MILLION


def estimate_openai_cost(
    model: str,
    usage: TokenUsage | None,
    service_tier: str | None,
    cache_write_tokens: int | None,
    *,
    write_30m_tokens: int | None = None,
    write_12h_tokens: int | None = None,
) -> RunCost | None:
    if usage is None or service_tier not in (None, "default"):
        return None
    rates = rates_for(model, usage.input_tokens)
    if rates is None or usage.output_tokens < 0:
        return None
    cached = usage.cached_input_tokens
    if cached is None or not 0 <= cached <= usage.input_tokens:
        return None

    if (
        cache_write_tokens is None
        and rates.bills_cache_writes
        and usage.input_tokens >= MIN_CACHEABLE_INPUT
    ):
        return None
    writes = cache_write_tokens or 0
    if not 0 <= writes <= usage.input_tokens - cached:
        return None
    write_cost = Decimal(0)
    if writes:
        if (
            not rates.bills_cache_writes
            or write_30m_tokens is None
            or write_12h_tokens is None
            or min(write_30m_tokens, write_12h_tokens) < 0
            or write_30m_tokens + write_12h_tokens != writes
        ):
            return None
        write_cost = rates.input * (
            write_30m_tokens * WRITE_30M_MULTIPLIER + write_12h_tokens * WRITE_12H_MULTIPLIER
        )
    cost = (
        (usage.input_tokens - cached - writes) * rates.input
        + cached * rates.cached_input
        + write_cost
        + usage.output_tokens * rates.output
    ) / TOKENS_PER_MILLION
    return RunCost(
        usd=cost, kind="estimated", source=STANDARD_RATES_SOURCE, rate_date=STANDARD_RATES_DATE
    )
