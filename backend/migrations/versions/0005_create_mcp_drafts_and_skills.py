"""create task drafts, MCP grants, audit and skill storage

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
MEDIUMTEXT = mysql.MEDIUMTEXT()


def upgrade() -> None:
    op.add_column(
        "tasks",
        sa.Column(
            "source_draft_id", sa.String(length=36), nullable=True
        ),
    )
    op.create_index(
        "ix_tasks_source_draft", "tasks", ["source_draft_id"]
    )

    op.create_table(
        "skills",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "description", sa.String(length=1000), nullable=False
        ),
        sa.Column("content", MEDIUMTEXT, nullable=False),
        sa.Column(
            "created_by", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "updated_by", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "deleted_by", sa.String(length=128), nullable=True
        ),
        sa.Column("deleted_at", DATETIME, nullable=True),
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
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_skills_owner_updated",
        "skills",
        ["owner_identity", "updated_at", "id"],
    )

    op.create_table(
        "task_drafts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "agent_id", sa.String(length=128), nullable=False
        ),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column(
            "source_chat_run_id", sa.String(length=36), nullable=False
        ),
        sa.Column(
            "consuming_chat_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("goal", MEDIUMTEXT, nullable=False),
        sa.Column(
            "acceptance_criteria", MEDIUMTEXT, nullable=False
        ),
        sa.Column(
            "input_template_id", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column(
            "confirmed_by", sa.String(length=128), nullable=True
        ),
        sa.Column("confirmed_at", DATETIME, nullable=True),
        sa.Column("consumed_at", DATETIME, nullable=True),
        sa.Column("cancelled_at", DATETIME, nullable=True),
        sa.Column("expires_at", DATETIME, nullable=False),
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
            ["session_id"],
            ["chat_sessions.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["source_chat_run_id"],
            ["chat_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["consuming_chat_run_id"],
            ["chat_runs.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "task_id", name="uq_task_drafts_task_id"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_task_drafts_session_created",
        "task_drafts",
        ["session_id", "created_at", "id"],
    )
    op.create_index(
        "ix_task_drafts_source_run",
        "task_drafts",
        ["source_chat_run_id"],
    )

    op.create_table(
        "mcp_grants",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "token_digest", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "agent_id", sa.String(length=128), nullable=False
        ),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column(
            "chat_run_id", sa.String(length=36), nullable=False
        ),
        sa.Column("draft_id", sa.String(length=36), nullable=True),
        sa.Column("allowed_tools", sa.JSON(), nullable=False),
        sa.Column("expires_at", DATETIME, nullable=False),
        sa.Column("revoked_at", DATETIME, nullable=True),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["chat_sessions.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["chat_run_id"],
            ["chat_runs.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["draft_id"],
            ["task_drafts.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "token_digest", name="uq_mcp_grants_token_digest"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_mcp_grants_run", "mcp_grants", ["chat_run_id"]
    )
    op.create_index(
        "ix_mcp_grants_expiry", "mcp_grants", ["expires_at"]
    )

    op.create_table(
        "mcp_audit_events",
        sa.Column(
            "id", sa.BigInteger(), autoincrement=True, nullable=False
        ),
        sa.Column("grant_id", sa.String(length=36), nullable=True),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "agent_id", sa.String(length=128), nullable=False
        ),
        sa.Column("session_id", sa.String(length=36), nullable=True),
        sa.Column(
            "chat_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column(
            "tool_name", sa.String(length=64), nullable=False
        ),
        sa.Column(
            "result_category", sa.String(length=32), nullable=False
        ),
        sa.Column("draft_id", sa.String(length=36), nullable=True),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column(
            "called_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["grant_id"],
            ["mcp_grants.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_mcp_audit_run_called",
        "mcp_audit_events",
        ["chat_run_id", "called_at"],
    )


def downgrade() -> None:
    op.drop_table("mcp_audit_events")
    op.drop_table("mcp_grants")
    op.drop_table("task_drafts")
    op.drop_table("skills")
    op.drop_index("ix_tasks_source_draft", table_name="tasks")
    op.drop_column("tasks", "source_draft_id")
