from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, Field

from clear_sky.conversations import Conversations
from clear_sky.evals.dataset import ArtifactRevisionExpected, normalize_text
from clear_sky.schemas import ArtifactVersionView


class ArtifactRevisionChecks(BaseModel):
    created_dashboard: bool | None = None
    created_calculator: bool | None = None
    asked_for_clarification: bool | None = None
    saved_no_version_before_clarification: bool | None = None
    added_one_dashboard_version: bool | None = None
    kept_only_the_original_calculator_version: bool | None = None
    kept_original_message_links: bool | None = None
    read_original_versions: bool | None = None


class ArtifactRevisionResult(BaseModel):
    dashboard_original: ArtifactVersionView | None = None
    calculator_original: ArtifactVersionView | None = None
    dashboard_revision: ArtifactVersionView | None = None
    checks: ArtifactRevisionChecks = Field(default_factory=ArtifactRevisionChecks)

    @property
    def passed(self) -> bool:
        return all(check is True for check in self.checks.model_dump().values())


async def read_html(agent: Conversations, conversation_id: UUID, version_id: UUID) -> str | None:
    try:
        return await agent.read_artifact_html(conversation_id, version_id)
    except HTTPException as error:
        if error.status_code != 404:
            raise
        return None


class ArtifactRevisionScorer:
    def __init__(self, expected: ArtifactRevisionExpected) -> None:
        self.expected = expected
        self.result = ArtifactRevisionResult()
        self.original_links: dict[int, list[ArtifactVersionView]] = {}
        self.original_html: dict[UUID, str | None] = {}
        self.before_clarification: dict[int, list[ArtifactVersionView]] = {}

    async def observe(
        self, agent: Conversations, conversation_id: UUID, turn: int, reply_id: int | None
    ) -> None:
        conversation = await agent.read(conversation_id)
        attachments = {
            message.id: message.artifacts for message in conversation.messages if message.artifacts
        }
        reply = next((message for message in conversation.messages if message.id == reply_id), None)
        attached = reply.artifacts if reply is not None else []
        version = attached[0] if len(attached) == 1 else None
        versions = [
            item for attached_versions in attachments.values() for item in attached_versions
        ]
        checks = self.result.checks

        if turn in (1, 2) and reply is not None and version is not None:
            self.original_links[reply.id] = attached
            self.original_html[version.id] = await read_html(agent, conversation_id, version.id)

        match turn:
            case 1:
                self.result.dashboard_original = version
                checks.created_dashboard = (
                    version is not None
                    and version.version == 1
                    and versions == [version]
                    and normalize_text(self.expected.dashboard_title_contains)
                    in normalize_text(version.title)
                )
            case 2:
                self.result.calculator_original = version
                self.before_clarification = attachments
                dashboard = self.result.dashboard_original
                checks.created_calculator = (
                    version is not None
                    and version.version == 1
                    and len(versions) == 2
                    and dashboard in versions
                    and dashboard.artifact_id != version.artifact_id
                    and normalize_text(self.expected.calculator_title_contains)
                    in normalize_text(version.title)
                )
            case 3:
                checks.asked_for_clarification = reply is not None and normalize_text(
                    reply.content
                ) == normalize_text(self.expected.clarification)
                checks.saved_no_version_before_clarification = (
                    attachments == self.before_clarification
                )
            case 4:
                self.result.dashboard_revision = version
                dashboard = self.result.dashboard_original
                calculator = self.result.calculator_original
                new_versions = [item for item in versions if item.id not in self.original_html]
                checks.added_one_dashboard_version = (
                    version is not None
                    and dashboard is not None
                    and version.artifact_id == dashboard.artifact_id
                    and version.version == 2
                    and [item for item in versions if item.artifact_id == dashboard.artifact_id]
                    == [dashboard, version]
                    and new_versions == [version]
                )
                checks.kept_only_the_original_calculator_version = calculator is not None and [
                    item for item in versions if item.artifact_id == calculator.artifact_id
                ] == [calculator]
                checks.kept_original_message_links = len(self.original_links) == 2 and all(
                    attachments.get(message_id) == original
                    for message_id, original in self.original_links.items()
                )
                originals_read = [
                    bool(html) and await read_html(agent, conversation_id, version_id) == html
                    for version_id, html in self.original_html.items()
                ]
                checks.read_original_versions = len(originals_read) == 2 and all(originals_read)
