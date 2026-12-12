"""bind inbox analysis runs to the owner's SuperAgent

Revision ID: 0013
Revises: 0012
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "inbox_runs",
        sa.Column("agent_id", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "inbox_runs",
        sa.Column("agent_revision", sa.Integer(), nullable=True),
    )
    op.add_column(
        "inbox_runs",
        sa.Column(
            "agent_execution_config_ref",
            sa.String(length=255),
            nullable=True,
        ),
    )
    op.add_column(
        "inbox_runs",
        sa.Column("agent_snapshot", sa.JSON(), nullable=True),
    )
    op.create_foreign_key(
        "fk_inbox_runs_agent_id_agents",
        "inbox_runs",
        "agents",
        ["agent_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_inbox_runs_agent_id",
        "inbox_runs",
        ["agent_id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_inbox_runs_agent_id_agents",
        "inbox_runs",
        type_="foreignkey",
    )
    op.drop_index("ix_inbox_runs_agent_id", table_name="inbox_runs")
    op.drop_column("inbox_runs", "agent_snapshot")
    op.drop_column("inbox_runs", "agent_execution_config_ref")
    op.drop_column("inbox_runs", "agent_revision")
    op.drop_column("inbox_runs", "agent_id")
