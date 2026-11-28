from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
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
    agent_id: Mapped[str] = mapped_column(String(128), nullable=False)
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
