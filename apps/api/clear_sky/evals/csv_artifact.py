import json
from html.parser import HTMLParser
from uuid import UUID

from jsonschema import Draft202012Validator
from pydantic import BaseModel, Field, JsonValue

from clear_sky.artifact_tool import CSV_RESULT_ID
from clear_sky.conversations import Conversations
from clear_sky.evals.artifact_revision import read_html
from clear_sky.evals.dataset import reject_non_json_number
from clear_sky.generation import ToolAction
from clear_sky.schemas import ArtifactVersionView


class CsvArtifactChecks(BaseModel):
    ran_analysis_before_creation: bool | None = None
    saved_one_artifact_on_the_reply: bool | None = None
    computed_data_matches: bool | None = None


class CsvArtifactResult(BaseModel):
    expected: dict[str, JsonValue]
    actual: JsonValue = None
    tool_actions: list[ToolAction] = Field(default_factory=list)
    artifact: ArtifactVersionView | None = None
    checks: CsvArtifactChecks = Field(default_factory=CsvArtifactChecks)

    @property
    def passed(self) -> bool:
        return all(check is True for check in self.checks.model_dump().values())


class CsvDataParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self.template_depth = 0
        self.matches = 0
        self.current: list[str] | None = None
        self.payload: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "template":
            self.template_depth += 1
        if self.template_depth:
            return
        attributes = dict(attrs)
        if attributes.get("id") == CSV_RESULT_ID:
            self.matches += 1
            if tag == "script" and attributes.get("type") == "application/json":
                self.current = []

    def handle_data(self, data: str) -> None:
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "template" and self.template_depth:
            self.template_depth -= 1
        if tag == "script" and self.current is not None:
            self.payload = "".join(self.current)
            self.current = None


async def check_csv_artifact(
    agent: Conversations,
    conversation_id: UUID,
    reply_id: int | None,
    result: CsvArtifactResult,
) -> None:
    result.checks.ran_analysis_before_creation = result.tool_actions == ["analyze_csv", "create"]
    conversation = await agent.read(conversation_id)
    artifacts = [
        (message.id, artifact)
        for message in conversation.messages
        for artifact in message.artifacts
    ]
    if len(artifacts) == 1 and artifacts[0][0] == reply_id and artifacts[0][1].version == 1:
        result.artifact = artifacts[0][1]
    result.checks.saved_one_artifact_on_the_reply = result.artifact is not None
    if result.artifact is None:
        return

    html = await read_html(agent, conversation_id, result.artifact.id)
    result.checks.computed_data_matches = False
    if html is None:
        return
    parser = CsvDataParser()
    parser.feed(html)
    parser.close()
    if parser.matches != 1 or parser.payload is None:
        return
    try:
        result.actual = json.loads(parser.payload, parse_constant=reject_non_json_number)
        result.checks.computed_data_matches = Draft202012Validator(
            {"const": result.expected}
        ).is_valid(result.actual)
    except (ValueError, RecursionError):
        pass
