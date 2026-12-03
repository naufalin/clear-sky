import re
from dataclasses import dataclass
from typing import Annotated
from unicodedata import normalize
from uuid import UUID

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator

HTML_TOOL_NAME = "create_html_artifact"
REVISE_TOOL_NAME = "revise_html_artifact"
MAX_HTML_BYTES = 256_000
CSV_RESULT_ID = "csv-result"
CSV_RESULT_MARKER = f"<!-- {CSV_RESULT_ID} -->"


class HtmlArtifactInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
    html: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

    @field_validator("title", "html")
    @classmethod
    def valid_text(cls, value: str) -> str:
        if "\x00" in value or len(value.encode("utf-8")) > MAX_HTML_BYTES:
            raise ValueError("The artifact text is invalid or too large.")
        return value


class HtmlRevisionInput(HtmlArtifactInput):
    artifact_id: UUID


def bind_csv_result(arguments: str, data_json: str) -> HtmlArtifactInput:
    artifact = HtmlArtifactInput.model_validate_json(arguments)
    before, marker, after = artifact.html.partition(CSV_RESULT_MARKER)
    if not marker or CSV_RESULT_MARKER in after or CSV_RESULT_ID not in before + after:
        raise ValueError(
            "The artifact needs one CSV result marker and must refer to the CSV result."
        )
    # An HTML parser must see no closing script tag from the JSON data.
    data = data_json.replace("<", "\\u003c")
    return HtmlArtifactInput(
        title=artifact.title,
        html=f'{before}<script type="application/json" id="{CSV_RESULT_ID}">{data}</script>{after}',
    )


@dataclass(frozen=True)
class ArtifactReference:
    artifact_id: UUID
    version_id: UUID
    version: int
    title: str


@dataclass(frozen=True)
class RevisionSource:
    artifact: ArtifactReference
    html: str


EDIT_VERBS = frozenset(
    {
        "add",
        "adjust",
        "change",
        "edit",
        "filter",
        "fix",
        "modify",
        "move",
        "remove",
        "rename",
        "replace",
        "revise",
        "sort",
        "update",
    }
)
POLITE_PREFIXES = ("could you ", "would you ", "can you ", "please ")
NEW_ARTIFACT = re.compile(
    r"^(?:a new|an additional|another) (?:artifact|calculator|dashboard|page|preview|web page|website)\b"
)
EDIT_CONTEXT = re.compile(
    r"\b(?:artifact|browser|button|calculator|chart|color|column|dashboard|filter|font|html|"
    r"label|layout|page|preview|row|stylesheet|table|theme|title)\b"
)


def normalized_words(value: str) -> str:
    return " ".join(re.findall(r"\w+", normalize("NFKC", value).casefold()))


def is_revision_request(message: str, *, named_target: bool = False) -> bool:
    content = normalized_words(message)
    while prefix := next((item for item in POLITE_PREFIXES if content.startswith(item)), None):
        content = content.removeprefix(prefix)
    verb, _, rest = content.partition(" ")
    if verb == "add" and (NEW_ARTIFACT.match(rest) or rest.partition(" ")[0].isdigit()):
        return False
    if verb == "make" and rest.startswith(("it ", "this ", "that ")):
        return True
    return (verb in EDIT_VERBS or verb == "make") and (
        named_target or EDIT_CONTEXT.search(rest) is not None
    )


def exact_title_matches(
    content: str, titles: list[tuple[ArtifactReference, str]]
) -> set[ArtifactReference]:
    spans = [
        (match.start(), match.end(), artifact)
        for artifact, title in titles
        if title
        for match in re.finditer(rf"(?<!\S){re.escape(title)}(?!\S)", content)
    ]
    matched: set[ArtifactReference] = set()
    covered_start = covered_end = -1
    for start, end, artifact in sorted(spans, key=lambda span: (span[0], -span[1])):
        if end > covered_end:
            covered_start, covered_end = start, end
        # A title inside a longer match is part of that one mention.
        if start == covered_start and end == covered_end:
            matched.add(artifact)
    return matched


def named_revision_target(
    message: str, artifacts: tuple[ArtifactReference, ...], *, clarification: bool = False
) -> ArtifactReference | None:
    content = normalized_words(message)
    if clarification:
        content = content.removeprefix("the ").removesuffix(" please")

    titles = [(artifact, normalized_words(artifact.title)) for artifact in artifacts]
    exact = (
        {artifact for artifact, title in titles if title and title == content}
        if clarification
        else exact_title_matches(content, titles)
    )
    if exact:
        return next(iter(exact)) if len(exact) == 1 else None

    aliases = []
    for artifact, title in titles:
        if not title:
            continue
        last_word = title.split()[-1]
        if content == last_word or (not clarification and f" the {last_word} " in f" {content} "):
            aliases.append(artifact)
    return aliases[0] if len(aliases) == 1 else None
