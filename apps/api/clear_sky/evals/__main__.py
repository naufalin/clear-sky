import argparse
import asyncio
import logging
import os
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from clear_sky.config import preview_library_hosts
from clear_sky.conversations import Conversations
from clear_sky.evals.dataset import load_dataset
from clear_sky.evals.report import code_revision, make_report, write_report
from clear_sky.evals.runner import EvalConfiguration, SpendBudget, run_dataset
from clear_sky.generation import GenerationProvider
from clear_sky.openai_provider import OpenAIProvider
from clear_sky.pricing import STANDARD_RATES
from clear_sky.providers import configured_provider


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("Use a whole number greater than zero.")
    return parsed


def positive_decimal(value: str) -> Decimal:
    try:
        parsed = Decimal(value)
    except InvalidOperation:
        raise argparse.ArgumentTypeError("Use a positive USD amount.") from None
    if not parsed.is_finite() or parsed <= 0:
        raise argparse.ArgumentTypeError("Use a positive finite USD amount.")
    return parsed


def cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Compare two Clear Sky eval configurations.")
    parser.add_argument("--dataset", type=Path, required=True, help="Versioned JSONL dataset")
    parser.add_argument("--output", type=Path, required=True, help="New report directory")
    parser.add_argument("--provider", choices=("deterministic", "openai"), default="deterministic")
    parser.add_argument("--baseline-model")
    parser.add_argument("--candidate-model")
    parser.add_argument("--baseline-system-prompt")
    parser.add_argument("--candidate-system-prompt")
    parser.add_argument(
        "--repeat", type=positive_int, default=1, help="Repetitions per case and configuration"
    )
    parser.add_argument(
        "--concurrency", type=positive_int, default=1, help="Maximum cases in flight"
    )
    parser.add_argument("--max-spend-usd", type=positive_decimal, help="Required for OpenAI runs")
    return parser


def configurations(
    args: argparse.Namespace, provider: GenerationProvider
) -> tuple[EvalConfiguration, EvalConfiguration]:
    baseline = args.baseline_model if args.baseline_model is not None else provider.models[0]
    candidate = args.candidate_model if args.candidate_model is not None else provider.models[1]
    if baseline not in provider.models or candidate not in provider.models:
        raise ValueError("Select baseline and candidate models from the configured provider.")
    return (
        EvalConfiguration(
            name="baseline", model=baseline, system_prompt=args.baseline_system_prompt
        ),
        EvalConfiguration(
            name="candidate", model=candidate, system_prompt=args.candidate_system_prompt
        ),
    )


async def run(args: argparse.Namespace) -> str:
    dataset = load_dataset(args.dataset)
    revision = code_revision()
    db_url = os.environ.get("EVAL_DATABASE_URL")
    if not db_url:
        raise ValueError("Set EVAL_DATABASE_URL to a migrated PostgreSQL eval database.")
    if args.provider == "openai" and args.max_spend_usd is None:
        raise ValueError("OpenAI evals require --max-spend-usd.")

    provider = configured_provider(preview_library_hosts(), name=args.provider)
    try:
        pair = configurations(args, provider)
        budget = None
        if isinstance(provider, OpenAIProvider):
            if any(item.model not in STANDARD_RATES for item in pair):
                raise ValueError("Live evals need models with known standard rates.")
            budget = SpendBudget(provider, args.max_spend_usd)
        try:
            args.output.mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            raise ValueError("Use a new output directory for each eval.") from None

        engine = create_async_engine(db_url, hide_parameters=True)
        try:
            agent = Conversations(async_sessionmaker(engine, expire_on_commit=False), provider)
            attempts = await run_dataset(
                agent,
                dataset,
                pair,
                repetitions=args.repeat,
                concurrency=args.concurrency,
                budget=budget,
            )
        finally:
            await engine.dispose()
    finally:
        await provider.close()

    report = make_report(
        dataset,
        revision,
        provider.name,
        pair,
        attempts,
        repetitions=args.repeat,
        concurrency=args.concurrency,
        budget=budget,
    )
    return write_report(report, args.output)


def main() -> int:
    parser = cli_parser()
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")
    logging.getLogger("uvicorn.error").getChild("clear_sky").setLevel(logging.INFO)
    try:
        summary = asyncio.run(run(args))
    except ValueError as error:
        parser.error(str(error))
    except OSError:
        parser.error("Check the dataset path and the output directory permissions.")
    except Exception as error:  # noqa: BLE001
        # Report the failure without exposing provider or database details.
        print(
            f"Eval failed ({type(error).__name__}). Check the database and provider configuration.",
            file=sys.stderr,
        )
        return 1
    print(summary, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
