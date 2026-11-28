"""create task scheduling, runs, events, usage and artifacts

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
MEDIUMTEXT = mysql.MEDIUMTEXT()


def upgrade() -> None:
    op.create_table(
        "tasks",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("goal", MEDIUMTEXT, nullable=False),
        sa.Column("acceptance_criteria", MEDIUMTEXT, nullable=False),
        sa.Column(
            "source_session_id", sa.String(length=36), nullable=True
        ),
        sa.Column(
            "input_template_id", sa.String(length=128), nullable=True
        ),
        sa.Column("parent_task_id", sa.String(length=36), nullable=True),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="queued",
            nullable=False,
        ),
        sa.Column(
            "stop_requested",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "review_status",
            sa.String(length=32),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("reviewer", sa.String(length=128), nullable=True),
        sa.Column("reviewed_at", DATETIME, nullable=True),
        sa.Column("review_comment", sa.Text(), nullable=True),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.Column(
            "resource_cleanup_confirmed", sa.Boolean(), nullable=True
        ),
        sa.Column("block_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["source_session_id"],
            ["chat_sessions.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["parent_task_id"],
            ["tasks.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_tasks_owner_created",
        "tasks",
        ["owner_identity", "created_at", "id"],
    )
    op.create_index(
        "ix_tasks_status_created",
        "tasks",
        ["status", "created_at", "id"],
    )
    op.create_index(
        "ix_tasks_source_session", "tasks", ["source_session_id"]
    )
    op.create_index("ix_tasks_parent", "tasks", ["parent_task_id"])

    op.create_table(
        "task_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column(
            "runtime_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column(
            "cli_session_id", sa.String(length=255), nullable=True
        ),
        sa.Column("cli", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("environment", sa.String(length=64), nullable=False),
        sa.Column("workspace_ref", sa.String(length=255), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="starting",
            nullable=False,
        ),
        sa.Column("config_snapshot", sa.JSON(), nullable=False),
        sa.Column("result", MEDIUMTEXT, nullable=True),
        sa.Column(
            "result_truncated",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "events_truncated",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "event_bytes",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "next_event_sequence",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "error_category", sa.String(length=64), nullable=True
        ),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("stop_reason", sa.String(length=64), nullable=True),
        sa.Column(
            "no_output_warned",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "timeout_requested",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("last_event_at", DATETIME, nullable=True),
        sa.Column("started_at", DATETIME, nullable=True),
        sa.Column("finished_at", DATETIME, nullable=True),
        sa.Column("cleanup_confirmed", sa.Boolean(), nullable=True),
        sa.Column("resource_id", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("task_id", name="uq_task_runs_task_id"),
        sa.UniqueConstraint(
            "runtime_run_id", name="uq_task_runs_runtime_run_id"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_task_runs_status_created",
        "task_runs",
        ["status", "created_at"],
    )

    op.create_table(
        "task_events",
        sa.Column(
            "id", sa.BigInteger(), autoincrement=True, nullable=False
        ),
        sa.Column("task_run_id", sa.String(length=36), nullable=False),
        sa.Column("sequence", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("content", MEDIUMTEXT, nullable=False),
        sa.Column(
            "truncated",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_run_id"],
            ["task_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_run_id",
            "sequence",
            name="uq_task_events_run_sequence",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_task_events_run_sequence",
        "task_events",
        ["task_run_id", "sequence"],
    )

    op.create_table(
        "task_usage",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False
        ),
        sa.Column("task_run_id", sa.String(length=36), nullable=False),
        sa.Column("cli", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=True),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=128), nullable=True),
        sa.Column("cost", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=True),
        sa.Column(
            "cost_source", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "estimated",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "price_source", sa.String(length=255), nullable=True
        ),
        sa.Column(
            "price_version", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_run_id"],
            ["task_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_run_id", name="uq_task_usage_task_run_id"
        ),
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "task_artifacts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("task_run_id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=128), nullable=False),
        sa.Column(
            "artifact_type", sa.String(length=32), nullable=False
        ),
        sa.Column(
            "relative_path", sa.String(length=512), nullable=False
        ),
        sa.Column("size", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["task_run_id"],
            ["task_runs.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_run_id",
            "relative_path",
            name="uq_task_artifacts_run_path",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_task_artifacts_run",
        "task_artifacts",
        ["task_run_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_table("task_artifacts")
    op.drop_table("task_usage")
    op.drop_table("task_events")
    op.drop_table("task_runs")
    op.drop_table("tasks")
