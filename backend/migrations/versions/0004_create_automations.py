"""create automations and immutable trigger history

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
MEDIUMTEXT = mysql.MEDIUMTEXT()


def upgrade() -> None:
    op.create_table(
        "automations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("goal", MEDIUMTEXT, nullable=False),
        sa.Column("acceptance_criteria", MEDIUMTEXT, nullable=False),
        sa.Column(
            "input_template_id", sa.String(length=128), nullable=True
        ),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("timezone", sa.String(length=128), nullable=False),
        sa.Column("run_at", DATETIME, nullable=True),
        sa.Column("cron", sa.String(length=128), nullable=True),
        sa.Column(
            "enabled",
            sa.Boolean(),
            server_default=sa.true(),
            nullable=False,
        ),
        sa.Column("next_run_at", DATETIME, nullable=True),
        sa.Column(
            "overlap_policy",
            sa.String(length=16),
            server_default="skip",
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
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_automations_owner_created",
        "automations",
        ["owner_identity", "created_at", "id"],
    )
    op.create_index(
        "ix_automations_enabled_next",
        "automations",
        ["enabled", "next_run_at", "id"],
    )

    op.create_table(
        "automation_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "automation_id", sa.String(length=36), nullable=False
        ),
        sa.Column("scheduled_at", DATETIME, nullable=False),
        sa.Column("fired_at", DATETIME, nullable=False),
        sa.Column("result", sa.String(length=16), nullable=False),
        sa.Column("task_id", sa.String(length=36), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("goal_snapshot", MEDIUMTEXT, nullable=False),
        sa.Column(
            "acceptance_criteria_snapshot",
            MEDIUMTEXT,
            nullable=False,
        ),
        sa.Column(
            "input_template_id_snapshot",
            sa.String(length=128),
            nullable=True,
        ),
        sa.Column("overlap_resolved_at", DATETIME, nullable=True),
        sa.Column("resolved_by", sa.String(length=128), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(
            ["automation_id"],
            ["automations.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["task_id"], ["tasks.id"], ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "automation_id",
            "scheduled_at",
            name="uq_automation_runs_automation_scheduled",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_automation_runs_history",
        "automation_runs",
        ["automation_id", "scheduled_at", "id"],
    )
    op.create_index(
        "ix_automation_runs_task", "automation_runs", ["task_id"]
    )


def downgrade() -> None:
    op.drop_table("automation_runs")
    op.drop_table("automations")
