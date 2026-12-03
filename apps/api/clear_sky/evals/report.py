import subprocess
from collections import Counter
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import fmean

from pydantic import BaseModel

from clear_sky.evals.dataset import SCORER_VERSIONS, Dataset, DatasetInfo
from clear_sky.evals.runner import ConfigName, EvalAttempt, EvalConfiguration, SpendBudget
from clear_sky.pricing import STANDARD_RATES_DATE, STANDARD_RATES_SOURCE


class CodeRevision(BaseModel):
    revision: str | None
    dirty: bool | None


class EvalBudgetReport(BaseModel):
    limit_usd: Decimal
    reserved_usd: Decimal
    rate_source: str
    rate_date: date


class ConfigurationSummary(BaseModel):
    scheduled_attempts: int
    passed: int
    failed_checks: int
    provider_errors: int
    missing_responses: int
    budget_skipped: int
    model_runs: int
    mean_first_text_ms: float | None
    first_text_covered_runs: int
    mean_total_latency_ms: float | None
    latency_covered_runs: int
    usage_covered_runs: int
    usage_partial_runs: int = 0
    total_tokens: int | None
    cost_covered_runs: int
    cost_partial_runs: int = 0
    estimated_cost_runs: int
    cost_usd: Decimal | None


class Comparison(BaseModel):
    paired_attempts: int
    baseline_pass_rate: float | None
    candidate_pass_rate: float | None
    quality_delta_pp: float | None


class EvalReport(BaseModel):
    dataset: DatasetInfo
    code: CodeRevision
    provider: str
    scorer_versions: dict[str, int]
    configurations: tuple[EvalConfiguration, EvalConfiguration]
    repetitions: int
    concurrency: int
    budget: EvalBudgetReport | None
    comparison: Comparison
    summaries: dict[ConfigName, ConfigurationSummary]
    attempts: list[EvalAttempt]


def code_revision() -> CodeRevision:
    def git(*arguments: str) -> str | None:
        try:
            result = subprocess.run(
                ["git", *arguments],
                cwd=Path(__file__).parent,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        return result.stdout.strip() if result.returncode == 0 else None

    revision = git("rev-parse", "HEAD")
    status = git("status", "--porcelain") if revision is not None else None
    return CodeRevision(revision=revision, dirty=None if status is None else bool(status))


def summarize(attempts: list[EvalAttempt]) -> ConfigurationSummary:
    outcomes = Counter(attempt.outcome for attempt in attempts)
    runs = [run for attempt in attempts for run in attempt.runs]
    first_text = [run.first_text_ms for run in runs if run.first_text_ms is not None]
    latency = [run.total_latency_ms for run in runs if run.total_latency_ms is not None]
    usages = [run.usage for run in runs if run.usage is not None]
    costs = [run.cost for run in runs if run.cost is not None]
    return ConfigurationSummary(
        scheduled_attempts=len(attempts),
        passed=outcomes["passed"],
        failed_checks=outcomes["failed_check"],
        provider_errors=outcomes["provider_error"],
        missing_responses=outcomes["missing_response"],
        budget_skipped=outcomes["budget_skipped"],
        model_runs=len(runs),
        mean_first_text_ms=fmean(first_text) if first_text else None,
        first_text_covered_runs=len(first_text),
        mean_total_latency_ms=fmean(latency) if latency else None,
        latency_covered_runs=len(latency),
        usage_covered_runs=len(usages),
        usage_partial_runs=sum(usage.partial for usage in usages),
        total_tokens=sum(usage.total_tokens for usage in usages) if usages else None,
        cost_covered_runs=len(costs),
        cost_partial_runs=sum(cost.partial for cost in costs),
        estimated_cost_runs=sum(cost.kind == "estimated" for cost in costs),
        cost_usd=sum((cost.usd for cost in costs), start=Decimal(0)) if costs else None,
    )


def compare(paired: dict[ConfigName, dict[tuple[str, int], EvalAttempt]]) -> Comparison:
    matched = [
        (baseline, candidate)
        for key, baseline in paired["baseline"].items()
        if (candidate := paired["candidate"].get(key)) is not None
        and "budget_skipped" not in (baseline.outcome, candidate.outcome)
    ]
    if not matched:
        return Comparison(
            paired_attempts=0,
            baseline_pass_rate=None,
            candidate_pass_rate=None,
            quality_delta_pp=None,
        )
    baseline_passed = sum(baseline.outcome == "passed" for baseline, _ in matched)
    candidate_passed = sum(candidate.outcome == "passed" for _, candidate in matched)
    return Comparison(
        paired_attempts=len(matched),
        baseline_pass_rate=baseline_passed / len(matched),
        candidate_pass_rate=candidate_passed / len(matched),
        quality_delta_pp=100 * (candidate_passed - baseline_passed) / len(matched),
    )


def make_report(
    dataset: Dataset,
    code: CodeRevision,
    provider: str,
    configurations: tuple[EvalConfiguration, EvalConfiguration],
    attempts: list[EvalAttempt],
    *,
    repetitions: int,
    concurrency: int,
    budget: SpendBudget | None,
) -> EvalReport:
    by_configuration: dict[ConfigName, dict[tuple[str, int], EvalAttempt]] = {
        "baseline": {},
        "candidate": {},
    }
    for attempt in attempts:
        by_configuration[attempt.configuration][(attempt.case_id, attempt.repetition)] = attempt
    return EvalReport(
        dataset=dataset.info,
        code=code,
        provider=provider,
        scorer_versions={case.scorer: SCORER_VERSIONS[case.scorer] for case in dataset.cases},
        configurations=configurations,
        repetitions=repetitions,
        concurrency=concurrency,
        budget=EvalBudgetReport(
            limit_usd=budget.cap,
            reserved_usd=budget.reserved,
            rate_source=STANDARD_RATES_SOURCE,
            rate_date=STANDARD_RATES_DATE,
        )
        if budget
        else None,
        comparison=compare(by_configuration),
        summaries={
            name: summarize(list(results.values())) for name, results in by_configuration.items()
        },
        attempts=attempts,
    )


def cell(value: str) -> str:
    return " ".join(value.split()).replace("|", "\\|")


def show_number(value: float | None, suffix: str = "") -> str:
    return "Unavailable" if value is None else f"{value:.2f}{suffix}"


def summary_markdown(report: EvalReport) -> str:
    baseline, candidate = report.configurations
    first, second = report.summaries["baseline"], report.summaries["candidate"]
    comparison = report.comparison

    def coverage(covered: int, total: int, partial: int) -> str:
        partial_label = f", {partial} partial" if partial else ""
        return f"({covered}/{total} runs{partial_label})"

    def usage(summary: ConfigurationSummary) -> str:
        value = "Unavailable" if summary.total_tokens is None else str(summary.total_tokens)
        return f"{value} {coverage(summary.usage_covered_runs, summary.model_runs, summary.usage_partial_runs)}"

    def cost(summary: ConfigurationSummary) -> str:
        value = "Unavailable" if summary.cost_usd is None else f"${summary.cost_usd:f}"
        return f"{value} {coverage(summary.cost_covered_runs, summary.model_runs, summary.cost_partial_runs)}"

    def percent(value: float | None) -> str:
        return show_number(None if value is None else value * 100, "%")

    def latency(value: float | None, covered: int, total: int) -> str:
        return f"{show_number(value, ' ms')} ({covered}/{total} runs)"

    rows: list[tuple[str, str | int, str | int]] = [
        (
            "Paired pass rate",
            percent(comparison.baseline_pass_rate),
            percent(comparison.candidate_pass_rate),
        ),
        ("Passed", first.passed, second.passed),
        ("Failed checks", first.failed_checks, second.failed_checks),
        ("Provider errors", first.provider_errors, second.provider_errors),
        ("Missing responses", first.missing_responses, second.missing_responses),
        ("Budget skipped", first.budget_skipped, second.budget_skipped),
        (
            "Mean time to first text (coverage)",
            latency(first.mean_first_text_ms, first.first_text_covered_runs, first.model_runs),
            latency(second.mean_first_text_ms, second.first_text_covered_runs, second.model_runs),
        ),
        (
            "Mean model run latency (coverage)",
            latency(first.mean_total_latency_ms, first.latency_covered_runs, first.model_runs),
            latency(second.mean_total_latency_ms, second.latency_covered_runs, second.model_runs),
        ),
        ("Total tokens (coverage)", usage(first), usage(second)),
        ("Cost in USD (coverage)", cost(first), cost(second)),
        ("Estimated cost records", first.estimated_cost_runs, second.estimated_cost_runs),
    ]
    lines = [
        "# Eval summary",
        "",
        (
            f"Dataset **{cell(report.dataset.version)}** · {report.dataset.case_count} cases · "
            f"{report.repetitions} repetitions · {cell(report.provider)}"
        ),
        "",
        (
            f"Paired quality change **{show_number(comparison.quality_delta_pp, ' percentage points')}** "
            f"across {comparison.paired_attempts} case and repetition pairs."
        ),
        "",
        "| Metric | Baseline | Candidate |",
        "| --- | --- | --- |",
        f"| Model | {cell(baseline.model)} | {cell(candidate.model)} |",
        *[f"| {label} | {before} | {after} |" for label, before, after in rows],
    ]
    if budget := report.budget:
        lines.extend(
            [
                "",
                f"Live spend limit ${budget.limit_usd:f}. Reserved ${budget.reserved_usd:f} against the limit.",
                f"[Standard rates]({budget.rate_source}) · {budget.rate_date.isoformat()}",
            ]
        )

    lines.extend(
        ["", "| Eval case | Repetition | Baseline | Candidate |", "| --- | --- | --- | --- |"]
    )
    pairs = list(zip(report.attempts[::2], report.attempts[1::2], strict=True))
    for first_attempt, second_attempt in pairs:
        lines.append(
            f"| {cell(first_attempt.case_id)} | {first_attempt.repetition} | "
            f"{first_attempt.outcome.replace('_', ' ')} | {second_attempt.outcome.replace('_', ' ')} |"
        )
    for first_attempt, second_attempt in pairs:
        first_result = first_attempt.artifact_result or first_attempt.csv_artifact_result
        second_result = second_attempt.artifact_result or second_attempt.csv_artifact_result
        first_checks = first_result.checks.model_dump() if first_result else {}
        second_checks = second_result.checks.model_dump() if second_result else {}
        names = dict.fromkeys((*first_checks, *second_checks))
        if names:
            lines.extend(
                [
                    "",
                    f"### {cell(first_attempt.case_id)}, repetition {first_attempt.repetition}",
                    "",
                    "| Artifact check | Baseline | Candidate |",
                    "| --- | --- | --- |",
                ]
            )
            labels = {True: "Pass", False: "Fail", None: "Not run"}
            for name in names:
                label = name.replace("_", " ").capitalize()
                lines.append(
                    f"| {label} | {labels[first_checks.get(name)]} | {labels[second_checks.get(name)]} |"
                )
    return "\n".join(lines) + "\n"


def write_report(report: EvalReport, output: Path) -> str:
    summary = summary_markdown(report)
    (output / "results.json").write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    (output / "summary.md").write_text(summary, encoding="utf-8")
    return summary
