from datetime import date, datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import JsonValue
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from clear_sky.generation import ProviderId, Role

RunStatus = Literal["running", "completed", "failed", "cancelled", "interrupted"]
MAX_CONVERSATION_TITLE_LENGTH = 100


class Base(DeclarativeBase):
    pass


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint("username ~ '^[a-z0-9][a-z0-9_.-]{2,63}$'", name="ck_account_username"),
        CheckConstraint("daily_request_limit >= 0", name="ck_account_daily_request_limit"),
        UniqueConstraint("username", name="uq_account_username"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    username: Mapped[str] = mapped_column(String(64))
    password_hash: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    daily_request_limit: Mapped[int | None]


class CustomProviderConnection(Base):
    __tablename__ = "custom_provider_connections"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(80))
    base_url: Mapped[str] = mapped_column(String(512))
    encrypted_key: Mapped[bytes] = mapped_column(LargeBinary)
    models: Mapped[list[str]] = mapped_column(JSONB)
    tool_models: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    enabled: Mapped[bool] = mapped_column(Boolean)


class SavedMcpServer(Base):
    __tablename__ = "mcp_servers"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    endpoint: Mapped[str] = mapped_column(String(512))
    encrypted_token: Mapped[bytes | None] = mapped_column(LargeBinary)
    tools: Mapped[list[dict[str, JsonValue]]] = mapped_column(JSONB)


class AccountSession(Base):
    __tablename__ = "account_sessions"
    __table_args__ = (
        CheckConstraint("octet_length(token_hash) = 32", name="ck_account_session_token_hash"),
        CheckConstraint("expires_at > created_at", name="ck_account_session_expiry"),
    )

    token_hash: Mapped[bytes] = mapped_column(LargeBinary(32), primary_key=True)
    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LoginAttempt(Base):
    __tablename__ = "login_attempts"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    attempts: Mapped[int]
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class DailyProviderUsage(Base):
    __tablename__ = "daily_provider_usage"
    __table_args__ = (CheckConstraint("requests >= 0", name="ck_daily_provider_usage_requests"),)

    account_id: Mapped[UUID] = mapped_column(
        ForeignKey("accounts.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(primary_key=True)
    requests: Mapped[int]


class ProviderRequestReservation(Base):
    __tablename__ = "provider_request_reservations"
    __table_args__ = (
        ForeignKeyConstraint(
            ("account_id", "day"),
            ("daily_provider_usage.account_id", "daily_provider_usage.day"),
            ondelete="CASCADE",
        ),
    )

    run_id: Mapped[UUID] = mapped_column(ForeignKey("model_runs.id"), primary_key=True)
    account_id: Mapped[UUID]
    day: Mapped[date]


class Conversation(Base):
    __tablename__ = "conversations"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    owner_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("accounts.id", name="fk_conversations_owner_id"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    title: Mapped[str] = mapped_column(String(MAX_CONVERSATION_TITLE_LENGTH))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


class ConversationCsv(Base):
    __tablename__ = "conversation_csv"
    __table_args__ = (
        CheckConstraint("size_bytes BETWEEN 1 AND 262144", name="ck_conversation_csv_size"),
    )

    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"), primary_key=True)
    filename: Mapped[str] = mapped_column(String(180))
    size_bytes: Mapped[int]
    content: Mapped[str] = mapped_column(Text)


class Comparison(Base):
    __tablename__ = "comparisons"
    __table_args__ = (CheckConstraint("left_id <> right_id", name="ck_comparison_distinct_lanes"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    title: Mapped[str] = mapped_column(String(MAX_CONVERSATION_TITLE_LENGTH))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    left_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"), unique=True)
    right_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"), unique=True)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (CheckConstraint("role IN ('user', 'assistant')", name="ck_message_role"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True)
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"), index=True)
    role: Mapped[Role] = mapped_column(String(9))
    content: Mapped[str] = mapped_column(Text)


class ModelRun(Base):
    __tablename__ = "model_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('running', 'completed', 'failed', 'cancelled', 'interrupted')",
            name="ck_model_run_status",
        ),
        CheckConstraint(
            "provider IN ('deterministic', 'openai', 'openrouter', 'subq') "
            "OR provider ~ '^custom-[a-f0-9]{32}$'",
            name="ck_model_run_provider",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"), index=True)
    user_message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"))
    assistant_message_id: Mapped[int | None] = mapped_column(ForeignKey("messages.id"))
    comparison_turn_id: Mapped[UUID | None]
    provider: Mapped[ProviderId | None] = mapped_column(String(39))
    model: Mapped[str] = mapped_column(String(128))
    status: Mapped[RunStatus] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    system_prompt: Mapped[str | None] = mapped_column(Text)
    input_messages: Mapped[list[dict[str, str]] | None] = mapped_column(JSONB(none_as_null=True))
    settings: Mapped[dict[str, bool | int | str] | None] = mapped_column(JSONB(none_as_null=True))
    resolved_model: Mapped[str | None] = mapped_column(String(128))
    first_text_ms: Mapped[int | None]
    total_latency_ms: Mapped[int | None]
    usage: Mapped[dict[str, int | str | None] | None] = mapped_column(JSONB(none_as_null=True))
    cost: Mapped[dict[str, int | str | None] | None] = mapped_column(JSONB(none_as_null=True))
    steps: Mapped[list[dict[str, JsonValue]]] = mapped_column(
        JSONB, server_default=text("'[]'::jsonb")
    )
    csv_analysis: Mapped[dict[str, str | None] | None] = mapped_column(
        JSONB(none_as_null=True), deferred=True
    )

    tool_error: Mapped[str | None] = mapped_column(Text)
    provider_error: Mapped[str | None] = mapped_column(Text)


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey("conversations.id"), index=True)


class ArtifactVersion(Base):
    __tablename__ = "artifact_versions"
    __table_args__ = (
        UniqueConstraint("artifact_id", "version", name="uq_artifact_version"),
        CheckConstraint("version >= 1", name="ck_artifact_version"),
        CheckConstraint(
            "(html IS NOT NULL AND filename IS NULL AND file_content IS NULL) OR "
            "(html IS NULL AND filename IS NOT NULL AND file_content IS NOT NULL)",
            name="ck_artifact_version_content",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    artifact_id: Mapped[UUID] = mapped_column(ForeignKey("artifacts.id"))
    message_id: Mapped[int] = mapped_column(ForeignKey("messages.id"), index=True)
    version: Mapped[int]
    title: Mapped[str] = mapped_column(String(120))
    html: Mapped[str | None] = mapped_column(Text)
    filename: Mapped[str | None] = mapped_column(String(120))
    file_content: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
