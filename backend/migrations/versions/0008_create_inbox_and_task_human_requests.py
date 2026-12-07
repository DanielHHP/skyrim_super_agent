"""create inbox processing, proposals, tracking and task human requests

Revision ID: 0008
Revises: 0007
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
MEDIUMTEXT = mysql.MEDIUMTEXT()


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column(
            "source_proposal_id", sa.String(length=36), nullable=True
        ),
    )
    op.add_column(
        "tasks",
        sa.Column(
            "version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
    )
    op.add_column(
        "tasks",
        sa.Column(
            "current_request_id", sa.String(length=36), nullable=True
        ),
    )
    op.create_index(
        "ix_tasks_source_proposal", "tasks", ["source_proposal_id"]
    )
    op.create_index(
        "ix_tasks_current_request", "tasks", ["current_request_id"]
    )
    op.create_unique_constraint(
        "uq_tasks_source_proposal_id",
        "tasks",
        ["source_proposal_id"],
    )

    op.create_table(
        "inbox_sources",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("source_key", sa.String(length=64), nullable=False),
        sa.Column(
            "source_type", sa.String(length=32), nullable=False
        ),
        sa.Column(
            "enabled",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column(
            "fixture_version", sa.String(length=32), nullable=False
        ),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_identity",
            "source_key",
            name="uq_inbox_sources_owner_source",
        ),
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "inbox_batches",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "source_instance_id", sa.String(length=36), nullable=False
        ),
        sa.Column("priority", sa.String(length=8), nullable=False),
        sa.Column("thread_id", sa.String(length=255), nullable=True),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="processing",
            nullable=False,
        ),
        sa.Column(
            "active_attempt",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "attempt_count",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column("next_retry_at", DATETIME, nullable=True),
        sa.Column("input_cutoff", DATETIME, nullable=False),
        sa.Column(
            "processor_version", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "input_bytes",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("summary", MEDIUMTEXT, nullable=True),
        sa.Column("started_at", DATETIME, nullable=False),
        sa.Column("finished_at", DATETIME, nullable=True),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
        sa.CheckConstraint(
            "priority IN ('P0', 'P1', 'P2')",
            name="ck_inbox_batches_priority",
        ),
        sa.CheckConstraint(
            "status IN "
            "('processing', 'completed', 'failed', 'interrupted')",
            name="ck_inbox_batches_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_instance_id"],
            ["inbox_sources.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_batches_status_retry",
        "inbox_batches",
        ["status", "next_retry_at", "id"],
    )
    op.create_index(
        "ix_inbox_batches_owner_source_priority",
        "inbox_batches",
        ["owner_identity", "source_instance_id", "priority", "status"],
    )

    op.create_table(
        "inbox_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "source_instance_id", sa.String(length=36), nullable=False
        ),
        sa.Column(
            "external_event_id", sa.String(length=255), nullable=False
        ),
        sa.Column("chat_id", sa.String(length=255), nullable=False),
        sa.Column("thread_id", sa.String(length=255), nullable=True),
        sa.Column("sender_id", sa.String(length=255), nullable=False),
        sa.Column("text", MEDIUMTEXT, nullable=False),
        sa.Column("original_length", sa.Integer(), nullable=False),
        sa.Column(
            "mentioned",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "direct_message",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column(
            "urgent_signal",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("occurred_at", DATETIME, nullable=False),
        sa.Column("received_at", DATETIME, nullable=False),
        sa.Column("priority", sa.String(length=8), nullable=False),
        sa.Column(
            "triage_reason", sa.String(length=255), nullable=False
        ),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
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
        sa.Column(
            "updated_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.CheckConstraint(
            "priority IN ('P0', 'P1', 'P2', 'IGNORE')",
            name="ck_inbox_events_priority",
        ),
        sa.CheckConstraint(
            "status IN "
            "('pending', 'processing', 'processed', 'ignored', 'failed')",
            name="ck_inbox_events_status",
        ),
        sa.ForeignKeyConstraint(
            ["source_instance_id"],
            ["inbox_sources.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["inbox_batches.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_identity",
            "source_instance_id",
            "external_event_id",
            name="uq_inbox_events_business_key",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_events_owner_source_priority_status",
        "inbox_events",
        [
            "owner_identity",
            "source_instance_id",
            "priority",
            "status",
            "received_at",
            "id",
        ],
    )
    op.create_index(
        "ix_inbox_events_batch",
        "inbox_events",
        ["batch_id", "id"],
    )

    op.create_table(
        "inbox_batch_events",
        sa.Column(
            "id", sa.BigInteger(), autoincrement=True, nullable=False
        ),
        sa.Column("batch_id", sa.String(length=36), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["inbox_batches.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["event_id"],
            ["inbox_events.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "event_id", name="uq_inbox_batch_events_event"
        ),
        sa.UniqueConstraint(
            "batch_id",
            "ordinal",
            name="uq_inbox_batch_events_batch_ordinal",
        ),
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "task_human_requests",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column("request_id", sa.String(length=36), nullable=False),
        sa.Column(
            "request_type", sa.String(length=32), nullable=False
        ),
        sa.Column("question", MEDIUMTEXT, nullable=False),
        sa.Column(
            "content_version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "expected_task_version", sa.Integer(), nullable=False
        ),
        sa.Column("allowed_actions", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("answer_content", MEDIUMTEXT, nullable=True),
        sa.Column(
            "answered_by", sa.String(length=128), nullable=True
        ),
        sa.Column("answered_at", DATETIME, nullable=True),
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
        sa.UniqueConstraint(
            "task_id",
            "request_id",
            name="uq_task_human_requests_task_request",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_task_human_requests_task_status",
        "task_human_requests",
        ["task_id", "status", "created_at"],
    )

    op.create_table(
        "inbox_proposals",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("batch_id", sa.String(length=36), nullable=False),
        sa.Column(
            "proposal_key", sa.String(length=100), nullable=False
        ),
        sa.Column(
            "disposition", sa.String(length=32), nullable=False
        ),
        sa.Column("source_refs", sa.JSON(), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("explanation", MEDIUMTEXT, nullable=False),
        sa.Column(
            "draft_status",
            sa.String(length=16),
            server_default="none",
            nullable=False,
        ),
        sa.Column("draft_expires_at", DATETIME, nullable=True),
        sa.Column("draft_config", sa.JSON(), nullable=True),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("confirmed_at", DATETIME, nullable=True),
        sa.Column("consumed_at", DATETIME, nullable=True),
        sa.Column("cancelled_at", DATETIME, nullable=True),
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
        sa.CheckConstraint(
            "disposition IN "
            "('ignore', 'summary', 'notify', 'human_todo', "
            "'existing_task', 'task_candidate')",
            name="ck_inbox_proposals_disposition",
        ),
        sa.CheckConstraint(
            "draft_status IN "
            "('none', 'pending', 'consumed', 'cancelled', 'expired')",
            name="ck_inbox_proposals_draft_status",
        ),
        sa.ForeignKeyConstraint(
            ["batch_id"],
            ["inbox_batches.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id",
            "proposal_key",
            name="uq_inbox_proposals_batch_key",
        ),
        sa.UniqueConstraint(
            "task_id", name="uq_inbox_proposals_task"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_proposals_owner_created",
        "inbox_proposals",
        ["owner_identity", "created_at", "id"],
    )
    op.create_index(
        "ix_inbox_proposals_draft_status",
        "inbox_proposals",
        ["owner_identity", "draft_status", "draft_expires_at"],
    )

    op.create_table(
        "inbox_actions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("proposal_id", sa.String(length=36), nullable=True),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column(
            "human_request_id", sa.String(length=36), nullable=True
        ),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column(
            "idempotency_key", sa.String(length=255), nullable=False
        ),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("target_id", sa.String(length=128), nullable=True),
        sa.Column("expected_version", sa.Integer(), nullable=True),
        sa.Column("policy_id", sa.String(length=128), nullable=True),
        sa.Column("policy_version", sa.String(length=64), nullable=True),
        sa.Column("question_version", sa.Integer(), nullable=True),
        sa.Column("evidence_refs", sa.JSON(), nullable=False),
        sa.Column("judgment", sa.String(length=255), nullable=True),
        sa.Column(
            "actual_action", sa.String(length=64), nullable=True
        ),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
        sa.CheckConstraint(
            "status IN "
            "('pending', 'running', 'applied', 'escalated', "
            "'obsolete', 'failed', 'unknown', 'cancelled')",
            name="ck_inbox_actions_status",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["inbox_proposals.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["human_request_id"],
            ["task_human_requests.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_identity",
            "idempotency_key",
            name="uq_inbox_actions_owner_idempotency",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_actions_proposal_kind",
        "inbox_actions",
        ["proposal_id", "kind"],
    )
    op.create_index(
        "ix_inbox_actions_task_status",
        "inbox_actions",
        ["task_id", "status", "created_at"],
    )

    op.create_table(
        "inbox_work_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("detail", MEDIUMTEXT, nullable=False),
        sa.Column(
            "source_proposal_id", sa.String(length=36), nullable=True
        ),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column(
            "human_request_id", sa.String(length=36), nullable=True
        ),
        sa.Column("action_id", sa.String(length=36), nullable=True),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="open",
            nullable=False,
        ),
        sa.Column(
            "version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "idempotency_key", sa.String(length=255), nullable=False
        ),
        sa.Column("resolved_at", DATETIME, nullable=True),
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
            ["source_proposal_id"],
            ["inbox_proposals.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["human_request_id"],
            ["task_human_requests.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["action_id"],
            ["inbox_actions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_identity",
            "idempotency_key",
            name="uq_inbox_work_items_owner_idempotency",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_work_items_owner_status_created",
        "inbox_work_items",
        ["owner_identity", "status", "created_at", "id"],
    )
    op.create_index(
        "ix_inbox_work_items_task",
        "inbox_work_items",
        ["task_id", "type"],
    )

    op.create_table(
        "inbox_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("batch_id", sa.String(length=36), nullable=True),
        sa.Column("action_id", sa.String(length=36), nullable=True),
        sa.Column("attempt_no", sa.Integer(), nullable=False),
        sa.Column("runtime_ref", sa.String(length=255), nullable=True),
        sa.Column("cli", sa.String(length=64), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("environment", sa.String(length=64), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="starting",
            nullable=False,
        ),
        sa.Column("started_at", DATETIME, nullable=True),
        sa.Column("finished_at", DATETIME, nullable=True),
        sa.Column("cleanup_confirmed", sa.Boolean(), nullable=True),
        sa.Column("input_tokens", sa.Integer(), nullable=True),
        sa.Column("output_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_read_tokens", sa.Integer(), nullable=True),
        sa.Column("cache_write_tokens", sa.Integer(), nullable=True),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=True),
        sa.Column(
            "usage_source", sa.String(length=128), nullable=True
        ),
        sa.Column("cost", sa.Float(), nullable=True),
        sa.Column("currency", sa.String(length=16), nullable=True),
        sa.Column("error_code", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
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
            ["batch_id"],
            ["inbox_batches.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["action_id"],
            ["inbox_actions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "batch_id",
            "purpose",
            "attempt_no",
            name="uq_inbox_runs_batch_purpose_attempt",
        ),
        sa.UniqueConstraint(
            "action_id",
            "purpose",
            "attempt_no",
            name="uq_inbox_runs_action_purpose_attempt",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_runs_status_created",
        "inbox_runs",
        ["status", "created_at"],
    )

    op.create_table(
        "inbox_run_events",
        sa.Column(
            "id", sa.BigInteger(), autoincrement=True, nullable=False
        ),
        sa.Column("run_id", sa.String(length=36), nullable=False),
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
            ["run_id"], ["inbox_runs.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "run_id",
            "sequence",
            name="uq_inbox_run_events_run_sequence",
        ),
        mysql_charset="utf8mb4",
    )

    op.create_table(
        "inbox_tracking",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("task_id", sa.String(length=36), nullable=False),
        sa.Column(
            "source_proposal_id", sa.String(length=36), nullable=True
        ),
        sa.Column(
            "last_observed_version",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("next_check_at", DATETIME, nullable=False),
        sa.Column(
            "current_request_id", sa.String(length=36), nullable=True
        ),
        sa.Column("work_item_id", sa.String(length=36), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["source_proposal_id"],
            ["inbox_proposals.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["work_item_id"],
            ["inbox_work_items.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_identity",
            "task_id",
            name="uq_inbox_tracking_owner_task",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_inbox_tracking_due",
        "inbox_tracking",
        ["next_check_at", "id"],
    )

    op.create_table(
        "inbox_daily_budgets",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("usage_date", sa.String(length=10), nullable=False),
        sa.Column(
            "advancement_attempts",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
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
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_identity",
            "usage_date",
            name="uq_inbox_daily_budgets_owner_date",
        ),
        mysql_charset="utf8mb4",
    )


def downgrade() -> None:
    op.drop_table("inbox_daily_budgets")
    op.drop_table("inbox_tracking")
    op.drop_table("inbox_run_events")
    op.drop_table("inbox_runs")
    op.drop_table("inbox_work_items")
    op.drop_table("inbox_actions")
    op.drop_table("inbox_proposals")
    op.drop_table("task_human_requests")
    op.drop_table("inbox_batch_events")
    op.drop_table("inbox_events")
    op.drop_table("inbox_batches")
    op.drop_table("inbox_sources")
    op.drop_constraint(
        "uq_tasks_source_proposal_id", "tasks", type_="unique"
    )
    op.drop_index("ix_tasks_current_request", table_name="tasks")
    op.drop_index("ix_tasks_source_proposal", table_name="tasks")
    op.drop_column("tasks", "current_request_id")
    op.drop_column("tasks", "version")
    op.drop_column("tasks", "source_proposal_id")
