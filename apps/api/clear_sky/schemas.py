from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from clear_sky.csv_analysis import CsvAnalysisDetails, CsvAttachment
from clear_sky.generation import (
    GenerationSettings,
    PromptMessage,
    ProviderId,
    ReasoningEffort,
    Role,
    RunCost,
    RunStep,
    TokenUsage,
    ToolAction,
)
from clear_sky.models import MAX_CONVERSATION_TITLE_LENGTH, RunStatus


class ArtifactVersionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    artifact_id: UUID
    version: int
    title: str
    filename: str | None = None


class MessageView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: Role
    content: str
    artifacts: list[ArtifactVersionView] = Field(default_factory=list)


class ModelRunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    model: str
    provider: ProviderId | None
    status: RunStatus
    user_message_id: int
    assistant_message_id: int | None
    comparison_turn_id: UUID | None = None
    system_prompt: str | None
    settings: GenerationSettings | None
    resolved_model: str | None
    first_text_ms: int | None
    total_latency_ms: int | None
    usage: TokenUsage | None
    cost: RunCost | None
    tool_error: str | None
    provider_error: str | None = None
    steps: list[RunStep] = Field(default_factory=list)


class ModelRunRecord(ModelRunView):
    input_messages: list[PromptMessage] | None
    csv_analysis: CsvAnalysisDetails | None = None


class ConversationSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    updated_at: datetime


class CsvFileView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    filename: str
    size_bytes: int


class ConversationView(ConversationSummary):
    messages: list[MessageView]
    model_runs: list[ModelRunView]
    csv_file: CsvFileView | None = None


class RenameConversation(BaseModel):
    title: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=MAX_CONVERSATION_TITLE_LENGTH
        ),
    ]


class ReasoningOptions(BaseModel):
    efforts: tuple[ReasoningEffort, ...]
    default: ReasoningEffort | None


class CatalogModel(BaseModel):
    id: str
    name: str
    supports_tools: bool | None = None
    supports_reasoning: bool | None = None
    supports_responses: bool | None = None


class CatalogGroup(BaseModel):
    provider_id: ProviderId
    provider: str
    selectable: bool
    tools_enabled: bool
    status: Literal["ready", "stale", "unavailable"]
    models: tuple[CatalogModel, ...]


class ModelCatalog(BaseModel):
    provider_id: ProviderId
    provider: str
    models: tuple[str, ...]
    reasoning: dict[str, ReasoningOptions] = Field(default_factory=dict)
    groups: tuple[CatalogGroup, ...]


class SendMessage(BaseModel):
    conversation_id: UUID | None = None
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    model: str | None = None
    provider: ProviderId | None = None
    system_prompt: str | None = None
    revision_artifact_id: UUID | None = None
    reasoning_effort: ReasoningEffort | None = None
    csv_attachment: CsvAttachment | None = None
    mcp_server_id: UUID | None = None


class RetryRun(BaseModel):
    model: str | None = None
    provider: ProviderId | None = None
    reasoning_effort: ReasoningEffort | None = None


class RunStarted(BaseModel):
    type: Literal["start"] = "start"
    run_id: UUID
    conversation_id: UUID
    message: MessageView
    run: ModelRunView
    csv_file: CsvFileView | None = None


class TextDelta(BaseModel):
    type: Literal["delta"] = "delta"
    run_id: UUID
    text: str


class ToolStarted(BaseModel):
    type: Literal["tool_started"] = "tool_started"
    run_id: UUID
    action: ToolAction


class RunStepsChanged(BaseModel):
    type: Literal["run_steps"] = "run_steps"
    run_id: UUID
    steps: list[RunStep]


class RunReasoningSummary(BaseModel):
    type: Literal["reasoning_summary"] = "reasoning_summary"
    run_id: UUID
    step_index: int
    text: str


class RunFinished(BaseModel):
    type: Literal["completed", "failed", "cancelled", "interrupted"]
    run_id: UUID
    run: ModelRunView
    message: MessageView | None = None


ReplyEvent = (
    RunStarted | TextDelta | ToolStarted | RunStepsChanged | RunReasoningSummary | RunFinished
)


class ComparisonSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    title: str
    updated_at: datetime


class ComparisonView(ComparisonSummary):
    lanes: tuple[ConversationView, ConversationView]


class ComparisonAgent(BaseModel):
    model: str
    provider: ProviderId | None = None
    system_prompt: str | None = None
    reasoning_effort: ReasoningEffort | None = None
    revision_artifact_id: UUID | None = None
    mcp_server_id: UUID | None = None


class SendComparison(BaseModel):
    comparison_id: UUID | None = None
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    agents: tuple[ComparisonAgent, ComparisonAgent]
    csv_attachment: CsvAttachment | None = None


ComparisonLane = Literal[0, 1]


class ComparisonStarted(BaseModel):
    type: Literal["comparison"] = "comparison"
    comparison: ComparisonSummary


class ComparisonRunEvent(BaseModel):
    type: Literal["lane"] = "lane"
    lane: ComparisonLane
    event: ReplyEvent


class ComparisonRunError(BaseModel):
    type: Literal["lane_error"] = "lane_error"
    lane: ComparisonLane


ComparisonEvent = ComparisonStarted | ComparisonRunEvent | ComparisonRunError
