from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ChatDateTime = DateTime().with_variant(mysql.DATETIME(fsp=6), "mysql")
ChatContent = Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


class SystemMetadata(Base):
    __tablename__ = "system_metadata"
    __table_args__ = (
        UniqueConstraint("key", name="uq_system_metadata_key"),
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(128))
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
    )


class AgentRecord(Base):
    __tablename__ = "agents"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('standard', 'super')",
            name="ck_agents_kind",
        ),
        CheckConstraint(
            "status IN ('active', 'deleted')",
            name="ck_agents_status",
        ),
        CheckConstraint(
            "model_mode IN ('default', 'pinned')",
            name="ck_agents_model_mode",
        ),
        CheckConstraint(
            "agent_revision > 0",
            name="ck_agents_revision",
        ),
        UniqueConstraint(
            "super_owner_key",
            name="uq_agents_one_super_per_owner",
        ),
        Index(
            "ix_agents_owner_updated",
            "owner_identity",
            "updated_at",
            "id",
        ),
        Index("ix_agents_current_session", "current_session_id"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="standard"
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    role_description: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    personality: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    avatar: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    model_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="default"
    )
    execution_config_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    connector_bindings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active"
    )
    agent_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    current_session_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    super_owner_key: Mapped[str | None] = mapped_column(
        String(128),
        Computed(
            "CASE WHEN kind = 'super' AND deleted_at IS NULL "
            "THEN owner_identity ELSE NULL END",
            persisted=True,
        ),
        nullable=True,
    )
    deleted_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AgentSkillRecord(Base):
    __tablename__ = "agent_skills"
    __table_args__ = (
        UniqueConstraint(
            "agent_id",
            "skill_id",
            name="uq_agent_skills_agent_skill",
        ),
        UniqueConstraint(
            "agent_id",
            "position",
            name="uq_agent_skills_agent_position",
        ),
        Index("ix_agent_skills_skill", "skill_id"),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    agent_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    )
    skill_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("skills.id", ondelete="RESTRICT"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class AgentDraftRecord(Base):
    __tablename__ = "agent_drafts"
    __table_args__ = (
        UniqueConstraint(
            "created_agent_id",
            name="uq_agent_drafts_created_agent",
        ),
        CheckConstraint(
            "draft_type = 'agent'",
            name="ck_agent_drafts_type",
        ),
        CheckConstraint(
            "model_mode IN ('default', 'pinned')",
            name="ck_agent_drafts_model_mode",
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'confirmed', 'consumed', 'cancelled', 'expired')",
            name="ck_agent_drafts_status",
        ),
        Index(
            "ix_agent_drafts_session_created",
            "session_id",
            "created_at",
            "id",
        ),
        Index(
            "ix_agent_drafts_source_run",
            "source_chat_run_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    draft_type: Mapped[str] = mapped_column(
        String(16), nullable=False, default="agent"
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    initiator_agent_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_chat_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    consuming_chat_run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    role_description: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    personality: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    avatar: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    model_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="default"
    )
    execution_config_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    skill_ids: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    skill_snapshots: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    connector_bindings: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    connector_snapshots: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    confirmed_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    created_agent_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_session_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChatSessionRecord(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = (
        Index(
            "ix_chat_sessions_owner_updated",
            "owner_identity",
            "updated_at",
        ),
        Index("ix_chat_sessions_current_run", "current_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    adapter: Mapped[str] = mapped_column(String(64), nullable=False)
    environment: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    workspace_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    current_run_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="idle"
    )
    block_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChatMessageRecord(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index(
            "ix_chat_messages_session_created",
            "session_id",
            "created_at",
            "id",
        ),
        Index("ix_chat_messages_run", "run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class ChatRunRecord(Base):
    __tablename__ = "chat_runs"
    __table_args__ = (
        UniqueConstraint("runtime_run_id", name="uq_chat_runs_runtime_run_id"),
        Index(
            "ix_chat_runs_session_created",
            "session_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_message_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_messages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    assistant_message_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_messages.id", ondelete="RESTRICT"),
        nullable=False,
    )
    runtime_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    ended_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    cleanup_confirmed: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChatCliSessionRecord(Base):
    __tablename__ = "chat_cli_sessions"
    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "cli_type",
            "environment_key",
            name="uq_chat_cli_sessions_scope",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    cli_type: Mapped[str] = mapped_column(String(64), nullable=False)
    cli_session_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    environment_key: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ChatUsageRecord(Base):
    __tablename__ = "chat_usage"
    __table_args__ = (
        UniqueConstraint(
            "chat_run_id", name="uq_chat_usage_chat_run_id"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    chat_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    cli: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cache_read_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    cache_write_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cost_source: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    price_source: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    price_version: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class TaskRecord(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        Index("ix_tasks_owner_created", "owner_identity", "created_at", "id"),
        Index("ix_tasks_status_created", "status", "created_at", "id"),
        Index("ix_tasks_source_session", "source_session_id"),
        Index("ix_tasks_source_draft", "source_draft_id"),
        Index(
            "ix_tasks_assignee_created",
            "assignee_agent_id",
            "created_at",
            "id",
        ),
        Index("ix_tasks_parent", "parent_task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str] = mapped_column(ChatContent, nullable=False)
    acceptance_criteria: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    source_session_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_draft_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    assignee_agent_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=True,
    )
    input_template_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    parent_task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="queued"
    )
    stop_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    review_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    reviewer: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False
    )
    resource_cleanup_confirmed: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    block_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TaskRunRecord(Base):
    __tablename__ = "task_runs"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_task_runs_task_id"),
        UniqueConstraint(
            "runtime_run_id", name="uq_task_runs_runtime_run_id"
        ),
        Index("ix_task_runs_status_created", "status", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    runtime_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    cli_session_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    cli: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    environment: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    workspace_ref: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="starting"
    )
    config_snapshot: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False
    )
    result: Mapped[str | None] = mapped_column(
        ChatContent, nullable=True
    )
    result_truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    events_truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    event_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    next_event_sequence: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    error_category: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    stop_reason: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    no_output_warned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    timeout_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    last_event_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    cleanup_confirmed: Mapped[bool | None] = mapped_column(
        Boolean, nullable=True
    )
    resource_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TaskEventRecord(Base):
    __tablename__ = "task_events"
    __table_args__ = (
        UniqueConstraint(
            "task_run_id",
            "sequence",
            name="uq_task_events_run_sequence",
        ),
        Index(
            "ix_task_events_run_sequence",
            "task_run_id",
            "sequence",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    task_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("task_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class TaskUsageRecord(Base):
    __tablename__ = "task_usage"
    __table_args__ = (
        UniqueConstraint(
            "task_run_id", name="uq_task_usage_task_run_id"
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    task_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("task_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    cli: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    input_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    output_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    cache_read_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    cache_write_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    reasoning_tokens: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(String(16), nullable=True)
    cost_source: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    estimated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    price_source: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    price_version: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class TaskArtifactRecord(Base):
    __tablename__ = "task_artifacts"
    __table_args__ = (
        UniqueConstraint(
            "task_run_id",
            "relative_path",
            name="uq_task_artifacts_run_path",
        ),
        Index("ix_task_artifacts_run", "task_run_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("task_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    artifact_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    relative_path: Mapped[str] = mapped_column(
        String(512), nullable=False
    )
    size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class AutomationRecord(Base):
    __tablename__ = "automations"
    __table_args__ = (
        Index(
            "ix_automations_owner_created",
            "owner_identity",
            "created_at",
            "id",
        ),
        Index(
            "ix_automations_enabled_next",
            "enabled",
            "next_run_at",
            "id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str] = mapped_column(ChatContent, nullable=False)
    acceptance_criteria: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    input_template_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    type: Mapped[str] = mapped_column(String(16), nullable=False)
    timezone: Mapped[str] = mapped_column(String(128), nullable=False)
    run_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    cron: Mapped[str | None] = mapped_column(String(128), nullable=True)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    next_run_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    overlap_policy: Mapped[str] = mapped_column(
        String(16), nullable=False, default="skip"
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class AutomationRunRecord(Base):
    __tablename__ = "automation_runs"
    __table_args__ = (
        UniqueConstraint(
            "automation_id",
            "scheduled_at",
            name="uq_automation_runs_automation_scheduled",
        ),
        Index(
            "ix_automation_runs_history",
            "automation_id",
            "scheduled_at",
            "id",
        ),
        Index("ix_automation_runs_task", "task_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    automation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("automations.id", ondelete="CASCADE"),
        nullable=False,
    )
    scheduled_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    fired_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    result: Mapped[str] = mapped_column(String(16), nullable=False)
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="RESTRICT"),
        nullable=True,
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    goal_snapshot: Mapped[str] = mapped_column(
        ChatContent, nullable=False
    )
    acceptance_criteria_snapshot: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    input_template_id_snapshot: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    overlap_resolved_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    resolved_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    resolution_note: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )


class TaskDraftRecord(Base):
    __tablename__ = "task_drafts"
    __table_args__ = (
        UniqueConstraint("task_id", name="uq_task_drafts_task_id"),
        Index(
            "ix_task_drafts_session_created",
            "session_id",
            "created_at",
            "id",
        ),
        Index("ix_task_drafts_source_run", "source_chat_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_chat_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    consuming_chat_run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    goal: Mapped[str] = mapped_column(ChatContent, nullable=False)
    acceptance_criteria: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    input_template_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    assignee_agent_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=True,
    )
    assignee_agent_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    assignee_name: Mapped[str | None] = mapped_column(
        String(200), nullable=True
    )
    assignee_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending"
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    confirmed_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    consumed_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class McpGrantRecord(Base):
    __tablename__ = "mcp_grants"
    __table_args__ = (
        UniqueConstraint(
            "token_digest", name="uq_mcp_grants_token_digest"
        ),
        Index("ix_mcp_grants_run", "chat_run_id"),
        Index("ix_mcp_grants_expiry", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_digest: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    chat_run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    draft_id: Mapped[str | None] = mapped_column(
        String(36),
        nullable=True,
    )
    draft_type: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )
    allowed_tools: Mapped[list[str]] = mapped_column(
        JSON, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class McpAuditRecord(Base):
    __tablename__ = "mcp_audit_events"
    __table_args__ = (
        Index(
            "ix_mcp_audit_run_called",
            "chat_run_id",
            "called_at",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    grant_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("mcp_grants.id", ondelete="SET NULL"),
        nullable=True,
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    chat_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    tool_name: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    result_category: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    draft_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    called_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class ConnectorRecord(Base):
    __tablename__ = "connectors"
    __table_args__ = (
        CheckConstraint(
            "protocol = 'streamable_http'",
            name="ck_connectors_protocol",
        ),
        CheckConstraint(
            "auth_method IN ('none', 'personal_token')",
            name="ck_connectors_auth_method",
        ),
        CheckConstraint(
            "config_revision > 0",
            name="ck_connectors_config_revision",
        ),
        Index("ix_connectors_deleted_enabled", "deleted_at", "enabled"),
        Index("ix_connectors_updated", "updated_at", "id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(
        String(1000), nullable=False, default=""
    )
    protocol: Mapped[str] = mapped_column(
        String(32), nullable=False, default="streamable_http"
    )
    endpoint: Mapped[str] = mapped_column(String(2048), nullable=False)
    auth_method: Mapped[str] = mapped_column(
        String(32), nullable=False, default="none"
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    allowed_tools: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    config_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    deleted_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ConnectorCredentialRecord(Base):
    __tablename__ = "connector_credentials"
    __table_args__ = (
        CheckConstraint(
            "credential_version > 0",
            name="ck_connector_credentials_version",
        ),
        UniqueConstraint(
            "connector_id",
            "owner_identity",
            name="uq_connector_credentials_owner",
        ),
        Index(
            "ix_connector_credentials_connector",
            "connector_id",
            "updated_at",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    connector_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("connectors.id", ondelete="CASCADE"),
        nullable=False,
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    secret_cipher: Mapped[str | None] = mapped_column(
        ChatContent, nullable=True
    )
    key_version: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    credential_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    account_label: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class ConnectorTestRecord(Base):
    __tablename__ = "connector_tests"
    __table_args__ = (
        UniqueConstraint(
            "connector_id",
            "actor_identity",
            name="uq_connector_tests_actor",
        ),
        Index(
            "ix_connector_tests_status",
            "connector_id",
            "status",
            "checked_at",
        ),
    )

    id: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    connector_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("connectors.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    config_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    credential_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    checked_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    discovered_tools: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    tool_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    sdk_version: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    protocol_version: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    server_name: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    server_version: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    error_category: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )


class ConnectorToolInvocationRecord(Base):
    __tablename__ = "connector_tool_invocations"
    __table_args__ = (
        Index(
            "ix_connector_invocations_connector_called",
            "connector_id",
            "called_at",
        ),
        Index(
            "ix_connector_invocations_actor_called",
            "actor_identity",
            "called_at",
        ),
        Index("ix_connector_invocations_chat_run", "chat_run_id"),
        Index("ix_connector_invocations_task_run", "task_run_id"),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    connector_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    actor_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    chat_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    task_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    tool_name: Mapped[str] = mapped_column(String(128), nullable=False)
    result_category: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    called_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class SkillRecord(Base):
    __tablename__ = "skills"
    __table_args__ = (
        Index(
            "ix_skills_owner_updated",
            "owner_identity",
            "updated_at",
            "id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(
        String(1000), nullable=False, default=""
    )
    content: Mapped[str] = mapped_column(ChatContent, nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    deleted_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )
