import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal, Never
from unicodedata import normalize

from jsonschema import Draft202012Validator, SchemaError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    TypeAdapter,
    ValidationError,
)
from referencing import Registry
from referencing.exceptions import Unresolvable

from clear_sky.csv_analysis import CsvAttachment

NonemptyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class DatasetInfo(BaseModel):
    version: str
    filename: str
    sha256: str
    case_count: int


class DatasetHeader(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_version: NonemptyText


class UserTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user"]
    content: NonemptyText


class CaseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: NonemptyText
    tags: Annotated[tuple[NonemptyText, ...], Field(min_length=1)]
    messages: Annotated[tuple[UserTurn, ...], Field(min_length=1)]


class ExactTextCase(CaseInput):
    scorer: Literal["exact_text"]
    expected: NonemptyText


class ContainsTextCase(CaseInput):
    scorer: Literal["contains_text"]
    expected: Annotated[tuple[NonemptyText, ...], Field(min_length=1)]


class JsonSchemaCase(CaseInput):
    scorer: Literal["json_schema"]
    expected: dict[str, JsonValue]


class ArtifactRevisionExpected(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dashboard_title_contains: NonemptyText
    calculator_title_contains: NonemptyText
    clarification: NonemptyText


class ArtifactRevisionCase(CaseInput):
    scorer: Literal["artifact_revision"]
    # Create the dashboard, create the calculator, ask for an unclear edit, then name the dashboard.
    messages: Annotated[tuple[UserTurn, ...], Field(min_length=4, max_length=4)]
    expected: ArtifactRevisionExpected


class CsvArtifactCase(CaseInput):
    scorer: Literal["csv_artifact"]
    messages: Annotated[tuple[UserTurn, ...], Field(min_length=1, max_length=1)]
    csv_attachment: CsvAttachment
    expected: dict[str, JsonValue]


TextCase = ExactTextCase | ContainsTextCase | JsonSchemaCase
EvalCase = Annotated[
    TextCase | ArtifactRevisionCase | CsvArtifactCase, Field(discriminator="scorer")
]
CASE_ADAPTER: TypeAdapter[EvalCase] = TypeAdapter(EvalCase)
SCORER_VERSIONS = {
    "exact_text": 1,
    "contains_text": 1,
    "json_schema": 1,
    "artifact_revision": 1,
    "csv_artifact": 1,
}


@dataclass(frozen=True)
class Dataset:
    info: DatasetInfo
    cases: tuple[EvalCase, ...]


def load_dataset(path: Path) -> Dataset:
    raw = path.read_bytes()
    records = [(line_no, line) for line_no, line in enumerate(raw.splitlines(), 1) if line.strip()]
    if len(records) < 2:
        raise ValueError("The dataset needs a version header and at least one case.")

    header_line, header = records[0]
    try:
        version = DatasetHeader.model_validate_json(header).dataset_version
    except ValidationError:
        raise ValueError(f"Invalid dataset version header on line {header_line}.") from None

    cases: list[EvalCase] = []
    case_ids: set[str] = set()
    for line_no, line in records[1:]:
        try:
            case = CASE_ADAPTER.validate_json(line)
            if isinstance(case, JsonSchemaCase):
                Draft202012Validator.check_schema(case.expected)
        except (ValidationError, SchemaError):
            raise ValueError(f"Invalid eval case or schema on line {line_no}.") from None
        if case.id in case_ids:
            raise ValueError(f"Duplicate eval case ID on line {line_no}.")
        case_ids.add(case.id)
        cases.append(case)

    return Dataset(
        info=DatasetInfo(
            version=version,
            filename=path.name,
            sha256=sha256(raw).hexdigest(),
            case_count=len(cases),
        ),
        cases=tuple(cases),
    )


def normalize_text(value: str) -> str:
    return " ".join(normalize("NFKC", value).casefold().split())


def reject_non_json_number(value: str) -> Never:
    raise ValueError("Use a finite JSON number.")


def score(case: TextCase, answer: str) -> bool:
    if isinstance(case, ExactTextCase):
        return normalize_text(answer) == normalize_text(case.expected)
    if isinstance(case, ContainsTextCase):
        actual = normalize_text(answer)
        return all(normalize_text(phrase) in actual for phrase in case.expected)
    try:
        parsed = json.loads(answer, parse_constant=reject_non_json_number)
        return Draft202012Validator(case.expected, registry=Registry()).is_valid(parsed)
    except (ValueError, Unresolvable):
        return False
