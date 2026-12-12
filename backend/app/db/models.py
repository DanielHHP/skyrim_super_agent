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
    Numeric,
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


class CompanyRecord(Base):
    __tablename__ = "companies"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_companies_slug"),
        CheckConstraint(
            "status IN ('active', 'disabled')",
            name="ck_companies_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    slug: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active"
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


class UserRecord(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "username_normalized",
            name="uq_users_company_username",
        ),
        CheckConstraint(
            "company_role IN ('admin', 'member')",
            name="ck_users_company_role",
        ),
        CheckConstraint(
            "status IN ('active', 'disabled')",
            name="ck_users_status",
        ),
        CheckConstraint("auth_version > 0", name="ck_users_auth_version"),
        Index("ix_users_company_status", "company_id", "status"),
    )

    id: Mapped[str] = mapped_column(String(128), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    username_normalized: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    company_role: Mapped[str] = mapped_column(
        String(16), nullable=False, default="member"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="active"
    )
    auth_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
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


class AuthSessionRecord(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        UniqueConstraint(
            "token_digest", name="uq_auth_sessions_token_digest"
        ),
        Index(
            "ix_auth_sessions_user_expiry",
            "user_id",
            "expires_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    token_digest: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    auth_version: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    last_activity_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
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
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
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
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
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
        Index(
            "ix_chat_sessions_company_owner",
            "company_id",
            "owner_identity",
            "updated_at",
        ),
        Index("ix_chat_sessions_current_run", "current_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_identity: Mapped[str] = mapped_column(String(128), nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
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
    actor_identity: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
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
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    actor_identity: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    scope_revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    auth_digest: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    context_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="resume"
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
        UniqueConstraint(
            "source_proposal_id",
            name="uq_tasks_source_proposal_id",
        ),
        Index("ix_tasks_owner_created", "owner_identity", "created_at", "id"),
        Index("ix_tasks_status_created", "status", "created_at", "id"),
        Index("ix_tasks_source_session", "source_session_id"),
        Index("ix_tasks_source_draft", "source_draft_id"),
        Index("ix_tasks_source_proposal", "source_proposal_id"),
        Index("ix_tasks_current_request", "current_request_id"),
        Index(
            "ix_tasks_assignee_created",
            "assignee_agent_id",
            "created_at",
            "id",
        ),
        Index("ix_tasks_parent", "parent_task_id"),
        Index(
            "ix_tasks_company_actor",
            "company_id",
            "actor_identity",
            "created_at",
        ),
        Index(
            "ix_tasks_project_created",
            "company_id",
            "project_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    actor_identity: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    workspace_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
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
    source_proposal_id: Mapped[str | None] = mapped_column(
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
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    current_request_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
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


class TaskHumanRequestRecord(Base):
    __tablename__ = "task_human_requests"
    __table_args__ = (
        UniqueConstraint(
            "task_id",
            "request_id",
            name="uq_task_human_requests_task_request",
        ),
        Index(
            "ix_task_human_requests_task_status",
            "task_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    request_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    request_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    question: Mapped[str] = mapped_column(ChatContent, nullable=False)
    content_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    expected_task_version: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    allowed_actions: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending"
    )
    answer_content: Mapped[str | None] = mapped_column(
        ChatContent, nullable=True
    )
    answered_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    answered_at: Mapped[datetime | None] = mapped_column(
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


class InboxSourceRecord(Base):
    __tablename__ = "inbox_sources"
    __table_args__ = (
        UniqueConstraint(
            "owner_identity",
            "source_key",
            name="uq_inbox_sources_owner_source",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    source_key: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    source_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    fixture_version: Mapped[str] = mapped_column(
        String(32), nullable=False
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


class InboxBatchRecord(Base):
    __tablename__ = "inbox_batches"
    __table_args__ = (
        Index(
            "ix_inbox_batches_status_retry",
            "status",
            "next_retry_at",
            "id",
        ),
        Index(
            "ix_inbox_batches_owner_source_priority",
            "owner_identity",
            "source_instance_id",
            "priority",
            "status",
        ),
        CheckConstraint(
            "priority IN ('P0', 'P1', 'P2')",
            name="ck_inbox_batches_priority",
        ),
        CheckConstraint(
            "status IN "
            "('processing', 'completed', 'failed', 'interrupted')",
            name="ck_inbox_batches_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    source_instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbox_sources.id", ondelete="RESTRICT"),
        nullable=False,
    )
    priority: Mapped[str] = mapped_column(String(8), nullable=False)
    thread_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="processing"
    )
    active_attempt: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    attempt_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    next_retry_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    input_cutoff: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    processor_version: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    input_bytes: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    summary: Mapped[str | None] = mapped_column(
        ChatContent, nullable=True
    )
    started_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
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


class InboxEventRecord(Base):
    __tablename__ = "inbox_events"
    __table_args__ = (
        UniqueConstraint(
            "owner_identity",
            "source_instance_id",
            "external_event_id",
            name="uq_inbox_events_business_key",
        ),
        Index(
            "ix_inbox_events_owner_source_priority_status",
            "owner_identity",
            "source_instance_id",
            "priority",
            "status",
            "received_at",
            "id",
        ),
        Index(
            "ix_inbox_events_batch",
            "batch_id",
            "id",
        ),
        CheckConstraint(
            "priority IN ('P0', 'P1', 'P2', 'IGNORE')",
            name="ck_inbox_events_priority",
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'processing', 'processed', 'ignored', 'failed')",
            name="ck_inbox_events_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    source_instance_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbox_sources.id", ondelete="RESTRICT"),
        nullable=False,
    )
    external_event_id: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    chat_id: Mapped[str] = mapped_column(String(255), nullable=False)
    thread_id: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    sender_id: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    text: Mapped[str] = mapped_column(ChatContent, nullable=False)
    original_length: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    mentioned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    direct_message: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    urgent_signal: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    occurred_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    priority: Mapped[str] = mapped_column(
        String(8), nullable=False
    )
    triage_reason: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending"
    )
    blocked_reason: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    batch_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_batches.id", ondelete="SET NULL"),
        nullable=True,
    )
    truncated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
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


class InboxBatchEventRecord(Base):
    __tablename__ = "inbox_batch_events"
    __table_args__ = (
        UniqueConstraint(
            "event_id", name="uq_inbox_batch_events_event"
        ),
        UniqueConstraint(
            "batch_id",
            "ordinal",
            name="uq_inbox_batch_events_batch_ordinal",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    batch_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbox_batches.id", ondelete="CASCADE"),
        nullable=False,
    )
    event_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbox_events.id", ondelete="CASCADE"),
        nullable=False,
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class InboxProposalRecord(Base):
    __tablename__ = "inbox_proposals"
    __table_args__ = (
        UniqueConstraint(
            "batch_id",
            "proposal_key",
            name="uq_inbox_proposals_batch_key",
        ),
        UniqueConstraint(
            "task_id",
            name="uq_inbox_proposals_task",
        ),
        Index(
            "ix_inbox_proposals_owner_created",
            "owner_identity",
            "created_at",
            "id",
        ),
        Index(
            "ix_inbox_proposals_draft_status",
            "owner_identity",
            "draft_status",
            "draft_expires_at",
        ),
        CheckConstraint(
            "disposition IN "
            "('ignore', 'summary', 'notify', 'human_todo', "
            "'existing_task', 'task_candidate')",
            name="ck_inbox_proposals_disposition",
        ),
        CheckConstraint(
            "draft_status IN "
            "('none', 'pending', 'consumed', 'cancelled', 'expired')",
            name="ck_inbox_proposals_draft_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    batch_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbox_batches.id", ondelete="CASCADE"),
        nullable=False,
    )
    proposal_key: Mapped[str] = mapped_column(
        String(100), nullable=False
    )
    disposition: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    source_refs: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    payload: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False
    )
    explanation: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    draft_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="none"
    )
    draft_expires_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    draft_config: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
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
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class InboxActionRecord(Base):
    __tablename__ = "inbox_actions"
    __table_args__ = (
        UniqueConstraint(
            "owner_identity",
            "idempotency_key",
            name="uq_inbox_actions_owner_idempotency",
        ),
        Index(
            "ix_inbox_actions_proposal_kind",
            "proposal_id",
            "kind",
        ),
        Index(
            "ix_inbox_actions_task_status",
            "task_id",
            "status",
            "created_at",
        ),
        CheckConstraint(
            "status IN "
            "('pending', 'running', 'applied', 'escalated', "
            "'obsolete', 'failed', 'unknown', 'cancelled')",
            name="ck_inbox_actions_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    proposal_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_proposals.id", ondelete="SET NULL"),
        nullable=True,
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    human_request_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("task_human_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending"
    )
    target_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    expected_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    policy_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    policy_version: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    question_version: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    evidence_refs: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    judgment: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    actual_action: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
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


class InboxWorkItemRecord(Base):
    __tablename__ = "inbox_work_items"
    __table_args__ = (
        UniqueConstraint(
            "owner_identity",
            "idempotency_key",
            name="uq_inbox_work_items_owner_idempotency",
        ),
        Index(
            "ix_inbox_work_items_owner_status_created",
            "owner_identity",
            "status",
            "created_at",
            "id",
        ),
        Index(
            "ix_inbox_work_items_task",
            "task_id",
            "type",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    detail: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    source_proposal_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_proposals.id", ondelete="SET NULL"),
        nullable=True,
    )
    task_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="SET NULL"),
        nullable=True,
    )
    human_request_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("task_human_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="open"
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(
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


class InboxRunRecord(Base):
    __tablename__ = "inbox_runs"
    __table_args__ = (
        UniqueConstraint(
            "batch_id",
            "purpose",
            "attempt_no",
            name="uq_inbox_runs_batch_purpose_attempt",
        ),
        UniqueConstraint(
            "action_id",
            "purpose",
            "attempt_no",
            name="uq_inbox_runs_action_purpose_attempt",
        ),
        Index(
            "ix_inbox_runs_status_created",
            "status",
            "created_at",
        ),
        Index(
            "ix_inbox_runs_agent_id",
            "agent_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    purpose: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    batch_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_batches.id", ondelete="SET NULL"),
        nullable=True,
    )
    action_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_actions.id", ondelete="SET NULL"),
        nullable=True,
    )
    attempt_no: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    agent_id: Mapped[str | None] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="SET NULL"),
        nullable=True,
    )
    agent_revision: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    agent_execution_config_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    agent_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    runtime_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    cli: Mapped[str] = mapped_column(String(64), nullable=False)
    model: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    environment: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="starting"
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
    usage_source: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    currency: Mapped[str | None] = mapped_column(
        String(16), nullable=True
    )
    error_code: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    error_message: Mapped[str | None] = mapped_column(
        Text, nullable=True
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


class InboxRunEventRecord(Base):
    __tablename__ = "inbox_run_events"
    __table_args__ = (
        UniqueConstraint(
            "run_id",
            "sequence",
            name="uq_inbox_run_events_run_sequence",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    run_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("inbox_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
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


class InboxTrackingRecord(Base):
    __tablename__ = "inbox_tracking"
    __table_args__ = (
        UniqueConstraint(
            "owner_identity",
            "task_id",
            name="uq_inbox_tracking_owner_task",
        ),
        Index(
            "ix_inbox_tracking_due",
            "next_check_at",
            "id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    task_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_proposal_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_proposals.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_observed_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    next_check_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    current_request_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    work_item_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_work_items.id", ondelete="SET NULL"),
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


class InboxDailyBudgetRecord(Base):
    __tablename__ = "inbox_daily_budgets"
    __table_args__ = (
        UniqueConstraint(
            "owner_identity",
            "usage_date",
            name="uq_inbox_daily_budgets_owner_date",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    usage_date: Mapped[str] = mapped_column(
        String(10), nullable=False
    )
    advancement_attempts: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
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
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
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
        UniqueConstraint(
            "source_proposal_id",
            name="uq_task_drafts_source_proposal",
        ),
        Index(
            "ix_task_drafts_session_created",
            "session_id",
            "created_at",
            "id",
        ),
        Index("ix_task_drafts_source_run", "source_chat_run_id"),
        Index(
            "ix_task_drafts_owner_kind_created",
            "owner_identity",
            "source_kind",
            "created_at",
            "id",
        ),
        CheckConstraint(
            "source_kind IN ('chat', 'inbox')",
            name="ck_task_drafts_source_kind",
        ),
        CheckConstraint(
            "(source_kind = 'chat' AND session_id IS NOT NULL "
            "AND source_chat_run_id IS NOT NULL "
            "AND source_proposal_id IS NULL) OR "
            "(source_kind = 'inbox' AND session_id IS NULL "
            "AND source_chat_run_id IS NULL "
            "AND source_proposal_id IS NOT NULL)",
            name="ck_task_drafts_source_fields",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    source_kind: Mapped[str] = mapped_column(
        String(16), nullable=False, default="chat"
    )
    owner_identity: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    agent_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    session_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_sessions.id", ondelete="CASCADE"),
        nullable=True,
    )
    source_chat_run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="CASCADE"),
        nullable=True,
    )
    consuming_chat_run_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("chat_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_proposal_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("inbox_proposals.id", ondelete="RESTRICT"),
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
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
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
    company_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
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
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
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
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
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


class AgentMemberRecord(Base):
    __tablename__ = "agent_members"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "agent_id",
            "user_id",
            name="uq_agent_members_scope",
        ),
        Index(
            "ix_agent_members_user_active",
            "company_id",
            "user_id",
            "active",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    added_by: Mapped[str] = mapped_column(String(128), nullable=False)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    scope: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class AgentInviteRecord(Base):
    __tablename__ = "agent_invites"
    __table_args__ = (
        UniqueConstraint(
            "open_key", name="uq_agent_invites_open_scope"
        ),
        Index(
            "ix_agent_invites_agent_status",
            "company_id",
            "agent_id",
            "status",
        ),
        Index(
            "ix_agent_invites_invitee_status",
            "company_id",
            "invitee_id",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    invitee_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    scope: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    scope_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    owner_confirmed_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    declined_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    open_key: Mapped[str | None] = mapped_column(
        String(300), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectRecord(Base):
    __tablename__ = "projects"
    __table_args__ = (
        CheckConstraint(
            "status IN ('creating', 'active', 'archived')",
            name="ck_projects_status",
        ),
        Index(
            "ix_projects_company_owner_status",
            "company_id",
            "owner_id",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="active"
    )
    lead_agent_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("agents.id", ondelete="RESTRICT"),
        nullable=False,
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectInviteRecord(Base):
    __tablename__ = "project_invites"
    __table_args__ = (
        UniqueConstraint(
            "open_key", name="uq_project_invites_open_scope"
        ),
        Index(
            "ix_project_invites_project_status",
            "company_id",
            "project_id",
            "status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    inviter_id: Mapped[str] = mapped_column(String(128), nullable=False)
    invitee_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    scope: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    scope_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="pending"
    )
    expires_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    declined_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    open_key: Mapped[str | None] = mapped_column(
        String(300), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectMemberRecord(Base):
    __tablename__ = "project_members"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "project_id",
            "user_id",
            name="uq_project_members_scope",
        ),
        Index(
            "ix_project_members_user_active",
            "company_id",
            "user_id",
            "active",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    added_by: Mapped[str] = mapped_column(String(128), nullable=False)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    scope_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectItemRecord(Base):
    __tablename__ = "project_items"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "project_id",
            "kind",
            "item_id",
            name="uq_project_items_scope",
        ),
        UniqueConstraint(
            "agent_slot", name="uq_project_items_one_agent"
        ),
        Index(
            "ix_project_items_project_kind",
            "company_id",
            "project_id",
            "kind",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    item_id: Mapped[str] = mapped_column(String(128), nullable=False)
    agent_slot: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectBriefRecord(Base):
    __tablename__ = "project_briefs"
    __table_args__ = (
        UniqueConstraint(
            "project_id", name="uq_project_briefs_project"
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    goal: Mapped[str] = mapped_column(ChatContent, nullable=False, default="")
    background: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    conventions: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    terminology: Mapped[str] = mapped_column(
        ChatContent, nullable=False, default=""
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    updated_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectMemoryRecord(Base):
    __tablename__ = "project_memories"
    __table_args__ = (
        Index(
            "ix_project_memories_project_created",
            "company_id",
            "project_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    content: Mapped[str] = mapped_column(ChatContent, nullable=False)
    source: Mapped[str] = mapped_column(String(500), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectRepoRecord(Base):
    __tablename__ = "project_repos"
    __table_args__ = (
        Index(
            "ix_project_repos_project",
            "company_id",
            "project_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    default_branch: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    purpose: Mapped[str] = mapped_column(String(1000), nullable=False)
    delivery_mode: Mapped[str] = mapped_column(
        String(200), nullable=False
    )
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class ProjectFileRecord(Base):
    __tablename__ = "project_files"
    __table_args__ = (
        Index(
            "ix_project_files_project_created",
            "company_id",
            "project_id",
            "mounted_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    project_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(128), nullable=False)
    storage_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_by: Mapped[str] = mapped_column(String(128), nullable=False)
    mounted_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class WorkspaceRefRecord(Base):
    __tablename__ = "workspace_refs"
    __table_args__ = (
        Index(
            "ix_workspace_refs_scope",
            "company_id",
            "scope_type",
            "scope_id",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    scope_type: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    scope_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    root_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="active"
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class CliStateBindingRecord(Base):
    __tablename__ = "cli_state_bindings"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "agent_id",
            "session_id",
            "actor_id",
            "cli_type",
            "environment_key",
            name="uq_cli_state_bindings_scope",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
    session_id: Mapped[str] = mapped_column(String(36), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    cli_type: Mapped[str] = mapped_column(String(64), nullable=False)
    environment_key: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    scope_revision: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    auth_digest: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    state_ref: Mapped[str] = mapped_column(String(255), nullable=False)
    message_cursor: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    context_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="resume"
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class SecurityAuditRecord(Base):
    __tablename__ = "security_audit_events"
    __table_args__ = (
        Index(
            "ix_security_audit_company_created",
            "company_id",
            "created_at",
        ),
        Index(
            "ix_security_audit_company_action_created",
            "company_id",
            "action",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    actor_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    resource_type: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    resource_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    result_category: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class CompanyCostSettingRecord(Base):
    __tablename__ = "company_cost_settings"
    __table_args__ = (
        CheckConstraint(
            "reserve_chat_tokens > 0 "
            "AND reserve_task_tokens > 0 "
            "AND reserve_inbox_analysis_tokens > 0 "
            "AND reserve_inbox_advancement_tokens > 0",
            name="ck_company_cost_reserve_positive",
        ),
        CheckConstraint(
            "unlimited_monthly_tokens = 1 "
            "OR monthly_token_limit IS NOT NULL",
            name="ck_company_cost_limit_defined",
        ),
    )

    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    timezone: Mapped[str] = mapped_column(
        String(128), nullable=False, default="Asia/Shanghai"
    )
    unlimited_monthly_tokens: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    monthly_token_limit: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    reserve_chat_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4_000
    )
    reserve_task_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=20_000
    )
    reserve_inbox_analysis_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4_000
    )
    reserve_inbox_advancement_tokens: Mapped[int] = mapped_column(
        Integer, nullable=False, default=4_000
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    updated_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class SensitiveInputPolicyRecord(Base):
    __tablename__ = "sensitive_input_policies"

    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    rule_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="sensitive-v1"
    )
    rules: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    updated_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class ModelCandidateRecord(Base):
    __tablename__ = "model_candidates"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "cli_id",
            "model_id",
            name="uq_model_candidates_company_cli_model",
        ),
        CheckConstraint(
            "tier IN ('economy', 'standard', 'high')",
            name="ck_model_candidates_tier",
        ),
        CheckConstraint(
            "revision > 0", name="ck_model_candidates_revision"
        ),
        Index(
            "ix_model_candidates_company_enabled_order",
            "company_id",
            "enabled",
            "admin_order",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cli_id: Mapped[str] = mapped_column(String(64), nullable=False)
    model_id: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    tier: Mapped[str] = mapped_column(
        String(16), nullable=False, default="standard"
    )
    supported_task_types: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    supported_data_scopes: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    supported_environments: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    admin_order: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100
    )
    supports_model_selection: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    revision: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    created_by: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    updated_by: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class ModelPriceVersionRecord(Base):
    __tablename__ = "model_price_versions"
    __table_args__ = (
        UniqueConstraint(
            "candidate_id",
            "version",
            name="uq_model_price_versions_candidate_version",
        ),
        CheckConstraint(
            "input_price >= 0 AND output_price >= 0 "
            "AND unit_tokens > 0",
            name="ck_model_price_versions_values",
        ),
        Index(
            "ix_model_price_versions_candidate_effective",
            "candidate_id",
            "effective_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("model_candidates.id", ondelete="RESTRICT"),
        nullable=False,
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False)
    input_price: Mapped[Any] = mapped_column(
        Numeric(18, 8), nullable=False
    )
    output_price: Mapped[Any] = mapped_column(
        Numeric(18, 8), nullable=False
    )
    cache_read_price: Mapped[Any | None] = mapped_column(
        Numeric(18, 8), nullable=True
    )
    cache_write_price: Mapped[Any | None] = mapped_column(
        Numeric(18, 8), nullable=True
    )
    unit_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=1_000_000
    )
    effective_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    version: Mapped[str] = mapped_column(String(128), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    billing_semantics: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    created_by: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class RoutingRuleRecord(Base):
    __tablename__ = "routing_rules"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "task_type",
            name="uq_routing_rules_company_task_type",
        ),
        CheckConstraint(
            "default_tier IN ('economy', 'standard', 'high')",
            name="ck_routing_rules_default_tier",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    default_tier: Mapped[str] = mapped_column(
        String(16), nullable=False, default="standard"
    )
    allowed_tiers: Mapped[list[str]] = mapped_column(
        JSON, nullable=False, default=list
    )
    default_chat_candidate_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("model_candidates.id", ondelete="SET NULL"),
        nullable=True,
    )
    allow_user_model_selection: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    rule_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    updated_by: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class RoutingDecisionRecord(Base):
    __tablename__ = "routing_decisions"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "run_kind",
            "platform_run_id",
            name="uq_routing_decisions_platform_run",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    run_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    platform_run_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    task_type: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_snapshot: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    excluded_candidates: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON, nullable=False, default=list
    )
    selected_candidate_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    selected_cli: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    selected_model: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    requested_model: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    selected_tier: Mapped[str] = mapped_column(
        String(16), nullable=False
    )
    selection_source: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    rule_version: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    reason_code: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    reason_text: Mapped[str] = mapped_column(
        String(500), nullable=False
    )
    price_snapshot: Mapped[dict[str, Any] | None] = mapped_column(
        JSON, nullable=True
    )
    decided_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class UserQuotaPeriodRecord(Base):
    __tablename__ = "user_quota_periods"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "user_id",
            "period_start",
            "period_end",
            name="uq_user_quota_periods_scope",
        ),
        CheckConstraint(
            "settled_tokens >= 0 AND reserved_tokens >= 0 "
            "AND unknown_tokens >= 0",
            name="ck_user_quota_periods_nonnegative",
        ),
        Index(
            "ix_user_quota_periods_company_user",
            "company_id",
            "user_id",
            "period_start",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    period_start: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    period_end: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
    timezone: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    unlimited: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    limit_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    settled_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    reserved_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    unknown_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0
    )
    reservation_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    unsettled_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    unknown_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    updated_by: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class QuotaReservationRecord(Base):
    __tablename__ = "quota_reservations"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "run_kind",
            "platform_run_id",
            name="uq_quota_reservations_platform_run",
        ),
        CheckConstraint(
            "status IN ('reserved', 'settled', 'unknown', 'released')",
            name="ck_quota_reservations_status",
        ),
        CheckConstraint(
            "reserved_tokens > 0", name="ck_quota_reservations_positive"
        ),
        Index(
            "ix_quota_reservations_company_status",
            "company_id",
            "status",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quota_period_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("user_quota_periods.id", ondelete="RESTRICT"),
        nullable=False,
    )
    run_kind: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    platform_run_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    runtime_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    reserved_tokens: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    final_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="reserved"
    )
    overage: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    reservation_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    settlement_source: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    resolution_key: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    evidence_summary: Mapped[str | None] = mapped_column(
        String(500), nullable=True
    )
    unknown_reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    settled_at: Mapped[datetime | None] = mapped_column(
        ChatDateTime, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class RunUsageRecord(Base):
    __tablename__ = "run_usage"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "run_kind",
            "platform_run_id",
            name="uq_run_usage_platform_run",
        ),
        Index(
            "ix_run_usage_company_created",
            "company_id",
            "created_at",
        ),
        Index(
            "ix_run_usage_user_created",
            "company_id",
            "user_id",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[str] = mapped_column(
        String(128),
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    run_kind: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    platform_run_id: Mapped[str] = mapped_column(
        String(36), nullable=False
    )
    runtime_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    agent_id: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    project_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    related_task_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    cli_id: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_model: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    selected_model: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    reported_model: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    usage_model: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    model_match_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="requested_only"
    )
    usage_scope: Mapped[str] = mapped_column(
        String(32), nullable=False, default="run"
    )
    usage_mode: Mapped[str] = mapped_column(
        String(32), nullable=False, default="final"
    )
    usage_coverage: Mapped[str] = mapped_column(
        String(32), nullable=False, default="complete"
    )
    metric_version: Mapped[str] = mapped_column(
        String(32), nullable=False, default="v1"
    )
    raw_usage: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    normalized_input_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    normalized_output_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    cache_read_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    cache_write_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    reasoning_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    total_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    usage_complete: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    source: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    is_mock: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    cli_reported_cost: Mapped[Any | None] = mapped_column(
        Numeric(18, 8), nullable=True
    )
    cli_reported_currency: Mapped[str | None] = mapped_column(
        String(8), nullable=True
    )
    estimated_cost: Mapped[Any | None] = mapped_column(
        Numeric(18, 8), nullable=True
    )
    estimated_currency: Mapped[str | None] = mapped_column(
        String(8), nullable=True
    )
    price_version: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    price_source: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    cost_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="unknown"
    )
    cost_unknown_reason: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, server_default=func.now(), nullable=False
    )


class UsageComponentRecord(Base):
    __tablename__ = "usage_components"
    __table_args__ = (
        UniqueConstraint(
            "run_usage_id",
            "component_index",
            name="uq_usage_components_run_index",
        ),
    )

    id: Mapped[int] = mapped_column(
        BigInteger, primary_key=True, autoincrement=True
    )
    run_usage_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("run_usage.id", ondelete="CASCADE"),
        nullable=False,
    )
    component_index: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    model: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    component: Mapped[str] = mapped_column(
        String(64), nullable=False, default="primary"
    )
    raw_usage: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )
    normalized_input_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    normalized_output_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    cache_read_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    cache_write_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    total_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    est_cost: Mapped[Any | None] = mapped_column(
        Numeric(18, 8), nullable=True
    )
    currency: Mapped[str | None] = mapped_column(
        String(8), nullable=True
    )
    price_version: Mapped[str | None] = mapped_column(
        String(128), nullable=True
    )
    price_source: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )


class UsageBaselineRecord(Base):
    __tablename__ = "usage_baselines"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "actor_id",
            "cli_id",
            "session_ref",
            "metric_version",
            name="uq_usage_baselines_scope",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    actor_id: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    cli_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_ref: Mapped[str] = mapped_column(
        String(255), nullable=False
    )
    metric_version: Mapped[str] = mapped_column(
        String(32), nullable=False
    )
    input_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    output_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    cache_read_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    cache_write_tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    last_run_kind: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    last_platform_run_id: Mapped[str | None] = mapped_column(
        String(36), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="valid"
    )
    updated_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )


class CostReconciliationRecord(Base):
    __tablename__ = "cost_reconciliations"
    __table_args__ = (
        UniqueConstraint(
            "company_id",
            "idempotency_key",
            name="uq_cost_reconciliations_idempotency",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    company_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("companies.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reservation_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("quota_reservations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    tokens: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    evidence_summary: Mapped[str] = mapped_column(
        String(500), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    actor_id: Mapped[str] = mapped_column(
        String(128), nullable=False
    )
    request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        ChatDateTime, nullable=False
    )
