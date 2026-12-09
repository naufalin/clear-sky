import asyncio
import json
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Iterable
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from time import monotonic
from typing import Annotated, Literal, Protocol

from pydantic import BaseModel, ConfigDict, JsonValue, StringConstraints

from clear_sky.artifact_tool import (
    CLARIFICATION,
    HTML_TOOL_NAME,
    REVISE_TOOL_NAME,
    ArtifactReference,
    FileRevisionSource,
    HtmlRevisionInput,
    RevisionSource,
)
from clear_sky.csv_analysis import (
    CsvAnalysisDetails,
    CsvAnalysisError,
    CsvAttachment,
    CsvProgram,
    analyze_csv,
)
from clear_sky.csv_export import CSV_EXPORT_REQUEST, generate_csv
from clear_sky.demo_artifacts import (
    DATE_FILTER,
    DEMO_ARTIFACT,
    DEMO_CALCULATOR,
    DEMO_CALCULATOR_PROMPT,
    DEMO_CSV_PROMPT,
    DEMO_PROMPT,
    csv_result_artifact,
)
from clear_sky.docx_export import DEMO_DOCX_EXPORT, DOCX_EXPORT_REQUEST, generate_docx
from clear_sky.file_export import (
    FILE_TOOL_NAMES,
    FileCorrection,
    FileExport,
    FileExportProgram,
    FileFormat,
    FileToolName,
)
from clear_sky.mcp_client import BoundMcpTool
from clear_sky.pdf_export import DEMO_PDF_EXPORT, PDF_EXPORT_REQUEST, generate_pdf
from clear_sky.pptx_export import DEMO_PPTX_EXPORT, PPTX_EXPORT_REQUEST, generate_pptx
from clear_sky.xlsx_export import XLSX_EXPORT_REQUEST, generate_xlsx

Role = Literal["user", "assistant"]
ProviderId = Annotated[
    str,
    StringConstraints(pattern=r"^(?:deterministic|openai|openrouter|subq|custom-[a-f0-9]{32})$"),
]
ReasoningEffort = Literal["none", "low", "medium", "high", "xhigh", "max"]
ToolAction = Literal["create", "revise", "analyze_csv", "summarize_csv"] | FileToolName
RunStepKind = Literal[
    "model_request",
    "python_execution",
    "html_request",
    "summary_request",
    "mcp_tool",
    "mcp_summary_request",
    "csv_generation",
    "xlsx_generation",
    "docx_generation",
    "pdf_generation",
    "pptx_generation",
]
RunStepStatus = Literal["running", "completed", "failed", "cancelled", "interrupted"]
PROVIDER_REQUEST_STEPS = ("model_request", "html_request", "summary_request", "mcp_summary_request")
MAX_REASONING_SUMMARY_CHARS = 2048
GenerationSettings = dict[str, bool | int | str]
AuthorizeResponse = Callable[[str, Callable[[], Awaitable[int]]], Awaitable[None]]
CSV_ARTIFACT_REQUEST = re.compile(
    r"\b(?:build|create|generate|make|render|show|turn)\b[^.!?\n]{0,120}"
    r"\b(?:interactive (?:html )?(?:artifact|chart|dashboard|page|table|web page)|html (?:artifact|page))\b",
    re.IGNORECASE,
)
DEMO_CSV_EXPORT = """\
import csv
from pathlib import Path

source = Path('/tmp/input.csv')
with open('/tmp/output.csv', 'w', encoding='utf-8', newline='') as output:
    writer = csv.writer(output)
    if source.exists():
        with source.open(encoding='utf-8-sig', newline='') as input_file:
            writer.writerows(csv.reader(input_file))
    else:
        writer.writerows([['product', 'units'], ['Notebook', 12], ['Pencil', 18]])
"""
DEMO_XLSX_EXPORT = """\
import csv
import math
from pathlib import Path
import xlsxwriter
from xlsxwriter.utility import xl_col_to_name

source = Path('/tmp/input.csv')
if source.exists():
    with source.open(encoding='utf-8-sig', newline='') as input_file:
        header, *rows = csv.reader(input_file)
else:
    header = ['Product', 'Units']
    rows = [['Notebook', '12'], ['Pencil', '18'], ['Folder', '9']]

def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except ValueError:
        return None

with xlsxwriter.Workbook('/tmp/output.xlsx', {'strings_to_formulas': False, 'strings_to_urls': False}) as workbook:
    data = workbook.add_worksheet('Data')
    summary = workbook.add_worksheet('Summary')
    heading = workbook.add_format({'bold': True, 'bg_color': '#214E7A', 'font_color': '#FFFFFF'})
    total = workbook.add_format({'bold': True, 'num_format': '#,##0.00'})
    data.set_column(0, len(header) - 1, 18)
    data.freeze_panes(1, 0)
    data.write_row(0, 0, header, heading)
    numeric = next((col for col in range(1, len(header)) if rows and all(
        col < len(row) and number(row[col]) is not None for row in rows
    )), None)
    for row_index, row in enumerate(rows, 1):
        for col, value in enumerate(row):
            if col == numeric:
                data.write_number(row_index, col, number(value))
            else:
                data.write_string(row_index, col, value)
    summary.set_column('A:B', 20)
    summary.write_row('A1', ['Metric', 'Value'], heading)
    summary.write_row('A2', ['Data rows', len(rows)])
    if numeric is not None:
        col = xl_col_to_name(numeric)
        summary.write_string('A3', 'Total ' + header[numeric])
        summary.write_formula('B3', f'=SUM(Data!{col}2:{col}{len(rows) + 1})', total,
                              sum(number(row[numeric]) for row in rows))
        chart = workbook.add_chart({'type': 'column'})
        chart.add_series({'name': header[numeric], 'categories': ['Data', 1, 0, min(20, len(rows)), 0],
                          'values': ['Data', 1, numeric, min(20, len(rows)), numeric]})
        chart.set_title({'name': header[numeric] + ' by row'})
        summary.insert_chart('D2', chart)
"""
DEMO_CSV_EDIT = """\
import csv

with open('/tmp/source.csv', encoding='utf-8-sig', newline='') as source:
    header, *rows = csv.reader(source)
with open('/tmp/output.csv', 'w', encoding='utf-8', newline='') as output:
    writer = csv.writer(output)
    writer.writerow(header)
    writer.writerows(reversed(rows))
"""
DEMO_XLSX_EDIT = """\
from openpyxl import load_workbook
from openpyxl.chart import BarChart, Reference

workbook = load_workbook('/tmp/source.xlsx')
data = workbook.worksheets[0]
if data.max_row < 2 or data.max_column < 2:
    raise ValueError('The workbook needs two columns and at least one row.')
chart = BarChart()
chart.title = 'Data overview'
chart.add_data(Reference(data, min_col=2, min_row=1, max_row=data.max_row), titles_from_data=True)
chart.set_categories(Reference(data, min_col=1, min_row=2, max_row=data.max_row))
summary = workbook['Summary'] if 'Summary' in workbook.sheetnames else workbook.create_sheet('Summary')
summary.add_chart(chart, f'D{2 + 16 * len(summary._charts)}')
workbook.save('/tmp/output.xlsx')
"""


def requested_file_format(content: str) -> FileFormat | None:
    if PDF_EXPORT_REQUEST.search(content):
        return "pdf"
    if PPTX_EXPORT_REQUEST.search(content):
        return "pptx"
    if DOCX_EXPORT_REQUEST.search(content):
        return "docx"
    if CSV_ARTIFACT_REQUEST.search(content):
        return None
    if XLSX_EXPORT_REQUEST.search(content):
        return "xlsx"
    return "csv" if CSV_EXPORT_REQUEST.search(content) else None


FILE_STEPS: dict[FileFormat, RunStepKind] = {
    "csv": "csv_generation",
    "xlsx": "xlsx_generation",
    "docx": "docx_generation",
    "pdf": "pdf_generation",
    "pptx": "pptx_generation",
}


class FileGenerator(Protocol):
    async def __call__(
        self,
        file: CsvAttachment | None,
        program: FileExportProgram,
        *,
        source: FileExport | None = None,
    ) -> FileExport: ...


FILE_GENERATORS: dict[FileFormat, FileGenerator] = {
    "csv": generate_csv,
    "xlsx": generate_xlsx,
    "docx": generate_docx,
    "pdf": generate_pdf,
    "pptx": generate_pptx,
}
DEMO_EXPORTS: dict[FileFormat, str] = {
    "csv": DEMO_CSV_EXPORT,
    "xlsx": DEMO_XLSX_EXPORT,
    "docx": DEMO_DOCX_EXPORT,
    "pdf": DEMO_PDF_EXPORT,
    "pptx": DEMO_PPTX_EXPORT,
}


class PromptMessage(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Role
    content: str


class TokenUsage(BaseModel):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cached_input_tokens: int | None = None
    partial: bool = False


class RunCost(BaseModel):
    usd: Decimal
    kind: Literal["reported", "estimated"]
    source: str | None = None
    rate_date: date | None = None
    partial: bool = False


class RunStep(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: RunStepKind
    status: RunStepStatus
    duration_ms: int | None = None
    artifact_action: Literal["create", "revise"] | None = None
    mcp_server: str | None = None
    mcp_tool: str | None = None
    reasoning_summary: str | None = None
    usage: TokenUsage | None = None
    cost: RunCost | None = None


def combined_usage(first: TokenUsage | None, last: TokenUsage | None) -> TokenUsage | None:
    if first is None or last is None:
        known = first or last
        return known.model_copy(update={"partial": True}) if known else None
    first_cached, last_cached = first.cached_input_tokens, last.cached_input_tokens
    return TokenUsage(
        input_tokens=first.input_tokens + last.input_tokens,
        output_tokens=first.output_tokens + last.output_tokens,
        total_tokens=first.total_tokens + last.total_tokens,
        cached_input_tokens=first_cached + last_cached
        if first_cached is not None and last_cached is not None
        else None,
        partial=first.partial or last.partial,
    )


def combined_cost(first: RunCost | None, last: RunCost | None) -> RunCost | None:
    if first is None or last is None:
        known = first or last
        return known.model_copy(update={"partial": True}) if known else None
    return RunCost(
        usd=first.usd + last.usd,
        kind="reported" if first.kind == last.kind == "reported" else "estimated",
        source=first.source if first.source == last.source else None,
        rate_date=first.rate_date if first.rate_date == last.rate_date else None,
        partial=first.partial or last.partial,
    )


@dataclass
class StepResult:
    status: Literal["completed", "failed", "interrupted"] = "completed"
    usage: TokenUsage | None = None
    cost: RunCost | None = None
    result_json: str | None = None


class ResponseAuthorizationError(Exception):
    def __init__(self, reason: Literal["spend_limit", "token_count_failed"], message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True)
class CsvContinuation:
    kind: Literal["artifact", "summary"]
    data_json: str


@dataclass(frozen=True)
class GenerationRequest:
    model: str
    system_prompt: str | None
    messages: tuple[PromptMessage, ...]
    artifacts: tuple[ArtifactReference, ...] = ()
    revision: RevisionSource | None = None
    file_revision: FileRevisionSource | None = None
    revision_requested: bool = False
    reasoning_effort: ReasoningEffort | None = None
    include_reasoning_summary: bool = False
    csv_file: CsvAttachment | None = None
    require_csv: bool = False
    csv_continuation: CsvContinuation | None = None
    authorize_continuation: AuthorizeResponse | None = None
    record_step: Callable[[RunStep, CsvAnalysisDetails | None], Awaitable[None]] | None = None
    tools_enabled: bool | None = None
    before_provider_request: Callable[[], Awaitable[None]] | None = None
    file_correction: FileCorrection | None = None
    mcp_tools: tuple[BoundMcpTool, ...] = ()
    call_mcp: Callable[[BoundMcpTool, dict[str, JsonValue]], Awaitable[str]] | None = None
    mcp_result: str | None = None

    @property
    def file_format(self) -> FileFormat | None:
        if self.file_revision is not None:
            return self.file_revision.file.format
        if self.revision_requested:
            return None
        return (
            self.file_correction.format
            if self.file_correction
            else requested_file_format(self.messages[-1].content)
        )

    @property
    def revision_target(self) -> ArtifactReference | None:
        source = self.file_revision or self.revision
        return source.artifact if source else None

    @property
    def requests_csv_artifact(self) -> bool:
        return (
            self.require_csv and CSV_ARTIFACT_REQUEST.search(self.messages[-1].content) is not None
        )

    @asynccontextmanager
    async def measure_step(
        self,
        kind: RunStepKind,
        *,
        program: CsvProgram | None = None,
        mcp: BoundMcpTool | None = None,
    ) -> AsyncGenerator[StepResult, None]:
        result = StepResult()
        record = self.record_step
        mcp_server = mcp.server if mcp else None
        mcp_tool = mcp.tool.name if mcp else None
        if record is not None:
            analysis = CsvAnalysisDetails(code=program.code) if program is not None else None
            await record(
                RunStep(kind=kind, status="running", mcp_server=mcp_server, mcp_tool=mcp_tool),
                analysis,
            )
        if kind in PROVIDER_REQUEST_STEPS and self.before_provider_request is not None:
            await self.before_provider_request()
        started_at = monotonic()
        yield result
        if record is not None:
            step = RunStep(
                kind=kind,
                status=result.status,
                duration_ms=round((monotonic() - started_at) * 1000),
                usage=result.usage,
                cost=result.cost,
                mcp_server=mcp_server,
                mcp_tool=mcp_tool,
            )
            analysis = (
                CsvAnalysisDetails(code=program.code, result_json=result.result_json)
                if program is not None
                else None
            )
            await record(step, analysis)


@dataclass(frozen=True)
class GenerationStarted:
    resolved_model: str


@dataclass(frozen=True)
class GenerationDelta:
    text: str


@dataclass(frozen=True)
class GenerationReasoningSummary:
    text: str


def format_reasoning_summary(parts: Iterable[str]) -> str:
    text = "\n\n".join(part for part in parts if part.strip()).strip()
    if len(text) <= MAX_REASONING_SUMMARY_CHARS:
        return text
    return text[: MAX_REASONING_SUMMARY_CHARS - 1].rstrip() + "…"


@dataclass(frozen=True)
class GenerationToolStarted:
    action: ToolAction


@dataclass(frozen=True)
class GenerationMetrics:
    usage: TokenUsage | None
    cost: RunCost | None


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
    output_limit_reached: bool = False
    csv_error: str | None = None
    provider_error: str | None = None
    file_export: FileExport | None = None


GenerationEvent = (
    GenerationStarted
    | GenerationDelta
    | GenerationReasoningSummary
    | GenerationToolStarted
    | GenerationMetrics
    | GenerationFinished
)


class GenerationProvider(Protocol):
    id: ProviderId
    name: str
    models: tuple[str, ...]

    def supports_tools_for(self, model: str) -> bool: ...

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]: ...

    def settings_for(
        self, model: str, effort: ReasoningEffort | None = None
    ) -> GenerationSettings: ...

    def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]: ...

    async def close(self) -> None: ...


def demo_artifact_call(request: GenerationRequest) -> GenerationToolCall | None:
    prompt = request.messages[-1].content.casefold()
    for creation_prompt, artifact in (
        (DEMO_PROMPT, DEMO_ARTIFACT),
        (DEMO_CALCULATOR_PROMPT, DEMO_CALCULATOR),
    ):
        titled_prompt = f"{creation_prompt}. Title it {artifact.title}."
        if prompt in (creation_prompt.casefold(), titled_prompt.casefold()):
            return GenerationToolCall(HTML_TOOL_NAME, artifact.model_dump_json())

    if not request.revision_requested:
        return None

    previous_request = next(
        (
            message.content.casefold()
            for message in reversed(request.messages[:-1])
            if message.role == "user"
        ),
        "",
    )
    if "date filter" not in prompt and not (
        request.revision is not None and "date filter" in previous_request
    ):
        return None
    dashboard = next(
        (artifact for artifact in request.artifacts if artifact.title == DEMO_ARTIFACT.title), None
    )
    if dashboard is None:
        return None
    source = request.revision
    html = (
        source.html if source is not None and source.artifact == dashboard else DEMO_ARTIFACT.html
    )
    revision = HtmlRevisionInput(
        artifact_id=dashboard.artifact_id,
        title=dashboard.title,
        html=html.replace("<!-- date-filter -->", DATE_FILTER),
    )
    return GenerationToolCall(REVISE_TOOL_NAME, revision.model_dump_json())


class DeterministicProvider:
    id: ProviderId = "deterministic"
    name = "Deterministic provider"
    models: tuple[str, ...] = ("deterministic", "deterministic-alt")

    def supports_tools_for(self, model: str) -> bool:
        return True

    def reasoning_options(self, model: str) -> tuple[ReasoningEffort, ...]:
        return ()

    def settings_for(self, model: str, effort: ReasoningEffort | None = None) -> GenerationSettings:
        return {"reasoning_effort": effort} if effort is not None else {}

    async def close(self) -> None:
        pass

    async def stream(self, request: GenerationRequest) -> AsyncGenerator[GenerationEvent, None]:
        if request.csv_continuation is not None:
            assert request.csv_continuation.kind == "artifact"
            async with aclosing(
                self.stream_csv_artifact(request, request.csv_continuation.data_json)
            ) as events:
                async for event in events:
                    yield event
            return
        if (file_format := request.file_format) is not None:
            async with aclosing(self.stream_file_export(request, file_format)) as events:
                async for event in events:
                    yield event
            return
        messages = request.messages
        async with request.measure_step("model_request"):
            tool_call = None if request.require_csv else demo_artifact_call(request)
            if tool_call is None and request.csv_file is None:
                previous_user = next(
                    (message for message in reversed(messages[:-1]) if message.role == "user"), None
                )
                lead = (
                    f"Earlier messages: {len(messages) - 1}. Earlier you said: {previous_user.content}\n"
                    if previous_user
                    else ""
                )
                if lead:
                    yield GenerationDelta(lead)
                yield GenerationDelta("You said:")
                await asyncio.sleep(0.3)
                ending = f" {messages[-1].content}"
                yield GenerationDelta(ending)
                reply = lead + "You said:" + ending
        if tool_call is not None:
            yield GenerationFinished(text=None, tool_calls=(tool_call,))
            return
        if request.csv_file is None:
            yield GenerationFinished(text=reply)
            return

        yield GenerationToolStarted("analyze_csv")
        program = CsvProgram(
            code=(
                "import csv, json\n"
                "with open('/tmp/input.csv', encoding='utf-8-sig', newline='') as file:\n"
                "    rows = sum(1 for _ in csv.DictReader(file))\n"
                "print(json.dumps({'row_count': rows}, separators=(',', ':')))"
            )
        )
        error = None
        async with request.measure_step("python_execution", program=program) as step:
            try:
                result = await analyze_csv(request.csv_file, program)
                step.result_json = result
            except CsvAnalysisError as cause:
                error = str(cause)
                step.status = "failed"
        if error is not None:
            yield GenerationFinished(text=None, csv_error=error)
            return
        if (
            request.requests_csv_artifact
            or messages[-1].content.casefold() == DEMO_CSV_PROMPT.casefold()
        ):
            async with aclosing(self.stream_csv_artifact(request, result)) as events:
                async for event in events:
                    yield event
            return
        text = f"CSV data rows: {json.loads(result)['row_count']}."
        yield GenerationDelta(text)
        yield GenerationFinished(text=text)

    async def stream_file_export(
        self, request: GenerationRequest, file_format: FileFormat
    ) -> AsyncGenerator[GenerationEvent, None]:
        revision = request.file_revision
        source = revision.file if revision else None
        code = DEMO_EXPORTS[file_format]
        if source is not None:
            prompt = request.messages[-1].content.casefold()
            if len(request.messages) >= 3 and request.messages[-2].content == CLARIFICATION:
                prompt = request.messages[-3].content.casefold() + " " + prompt
            if file_format == "xlsx" and "chart" in prompt:
                code = DEMO_XLSX_EDIT
            elif file_format == "csv" and "reverse" in prompt and "row" in prompt:
                code = DEMO_CSV_EDIT
            else:
                yield GenerationFinished(
                    text=(
                        "The deterministic model can reverse CSV rows or add a chart to a workbook. "
                        "Select a tool-enabled remote model for other edits."
                    )
                )
                return
        async with request.measure_step("model_request"):
            program = FileExportProgram(
                filename=source.filename if source else f"sample.{file_format}", code=code
            )
        yield GenerationToolStarted(FILE_TOOL_NAMES[file_format])
        async with request.measure_step(FILE_STEPS[file_format]) as step:
            try:
                exported = await FILE_GENERATORS[file_format](
                    request.csv_file, program, source=source
                )
            except CsvAnalysisError as error:
                step.status = "failed"
                result = GenerationFinished(text=None, csv_error=str(error))
            else:
                result = GenerationFinished(text=None, file_export=exported)
        yield result

    async def stream_csv_artifact(
        self, request: GenerationRequest, data_json: str
    ) -> AsyncGenerator[GenerationEvent, None]:
        yield GenerationToolStarted("create")
        async with request.measure_step("html_request"):
            artifact = csv_result_artifact(data_json)
        yield GenerationFinished(
            text=None, tool_calls=(GenerationToolCall(HTML_TOOL_NAME, artifact.model_dump_json()),)
        )
