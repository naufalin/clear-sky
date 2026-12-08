from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import StringConstraints, field_validator

from clear_sky.csv_analysis import CsvProgram

FileFormat = Literal["csv", "xlsx", "docx", "pdf", "pptx"]
FileToolName = Literal[
    "generate_csv", "generate_xlsx", "generate_docx", "generate_pdf", "generate_pptx"
]
FILE_TOOL_NAMES: dict[FileFormat, FileToolName] = {
    "csv": "generate_csv",
    "xlsx": "generate_xlsx",
    "docx": "generate_docx",
    "pdf": "generate_pdf",
    "pptx": "generate_pptx",
}
FILE_LABELS: dict[FileFormat, str] = {
    "csv": "CSV",
    "xlsx": "Excel workbook",
    "docx": "Word document",
    "pdf": "PDF report",
    "pptx": "PowerPoint presentation",
}
FILE_MEDIA_TYPES: dict[FileFormat, str] = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pdf": "application/pdf",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
}


def file_tool_format(name: str) -> FileFormat | None:
    return next((kind for kind, tool in FILE_TOOL_NAMES.items() if tool == name), None)


def file_format_for_name(filename: str) -> FileFormat | None:
    _, dot, suffix = filename.casefold().rpartition(".")
    return next((kind for kind in FILE_MEDIA_TYPES if suffix == kind), None) if dot else None


class FileExportProgram(CsvProgram):
    filename: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=120)]

    @field_validator("filename")
    @classmethod
    def validate_filename(cls, value: str) -> str:
        if any(c in "/\\" or ord(c) < 32 for c in value):
            raise ValueError("Use a file name without a path.")
        return value


@dataclass(frozen=True)
class FileExport:
    filename: str
    data: bytes

    @property
    def format(self) -> FileFormat:
        if (kind := file_format_for_name(self.filename)) is not None:
            return kind
        raise ValueError("Unsupported artifact file format.")

    @property
    def source_path(self) -> str:
        return f"/tmp/source.{self.format}"


@dataclass(frozen=True)
class FileCorrection:
    format: FileFormat
    reason: str
