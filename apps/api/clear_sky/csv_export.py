import csv
import io
import re
from dataclasses import dataclass
from typing import Annotated
from unicodedata import normalize

from pydantic import StringConstraints, field_validator

from clear_sky.csv_analysis import (
    MAX_CSV_BYTES,
    CsvAnalysisError,
    CsvAttachment,
    CsvProgram,
    run_csv_program,
)

CSV_EXPORT_TOOL_NAME = "generate_csv"
CSV_EXPORT_ERROR = "The model did not finish a valid CSV generation request."
SIGNED_NUMBER = re.compile(r"[+-](?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
CSV_EXPORT_REQUEST = re.compile(
    r"\b(?:as|to|into)\s+(?:an?\s+)?(?:downloadable\s+)?\.?csv\b"
    r"(?!\s+(?:button|option|feature|link|support)\b)"
    r"|\b(?:create|generate|build|make|export|produce|download|write|give me)\s+"
    r"(?:(?:an?|the|some|new|sample|cleaned?|downloadable|synthetic|small|filtered|utf-8)\s+)*"
    r"\.?csv\b(?!\s+(?:analysis|summary|dashboard|chart|preview|report)\b)",
    re.IGNORECASE,
)


class CsvExportProgram(CsvProgram):
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=120)]

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        return CsvAttachment.validate_filename(value)


@dataclass(frozen=True)
class CsvExport:
    filename: str
    data: bytes


def validate_export(data: bytes) -> None:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvAnalysisError("Write the CSV in UTF-8.") from None
    try:
        rows = csv.reader(io.StringIO(text, newline=""), strict=True)
        header = next(rows, [])
        if not any(column.strip() for column in header):
            raise CsvAnalysisError("The generated CSV needs a header row.")
        validate_cells(header)
        for row in rows:
            if len(row) != len(header):
                raise CsvAnalysisError("Every CSV row must have the same number of columns.")
            validate_cells(row)
    except csv.Error:
        raise CsvAnalysisError(
            "Write a valid comma-separated CSV with Python's csv module."
        ) from None


def validate_cells(row: list[str]) -> None:
    for cell in row:
        if "\x00" in cell:
            raise CsvAnalysisError("Remove null characters from the CSV.")
        value = normalize("NFKC", cell).strip()
        if value.startswith(("=", "+", "-", "@")) and not SIGNED_NUMBER.fullmatch(value):
            raise CsvAnalysisError("Prefix formula-like text in the CSV with an apostrophe.")


async def generate_csv(file: CsvAttachment | None, program: CsvExportProgram) -> CsvExport:
    data = await run_csv_program(file, program, file_limit=MAX_CSV_BYTES)
    validate_export(data)
    return CsvExport(program.filename, data)
