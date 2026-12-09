"""harden tenant foreign keys and task company ownership

Revision ID: 0011
Revises: 0010
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


TABLES = (
    "agents",
    "agent_drafts",
    "chat_sessions",
    "automations",
    "connectors",
    "skills",
    "task_drafts",
    "mcp_grants",
    "tasks",
)


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE tasks AS t JOIN users AS u "
            "ON u.id = t.owner_identity "
            "SET t.company_id = u.company_id "
            "WHERE t.company_id IS NULL"
        )
    )
    missing = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM tasks WHERE company_id IS NULL"
        )
    ).scalar_one()
    if missing:
        raise RuntimeError(
            "task tenant migration stopped: an existing task has no "
            "unambiguous company/user mapping"
        )
    for table in TABLES:
        op.create_foreign_key(
            f"fk_{table}_company",
            table,
            "companies",
            ["company_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    op.alter_column(
        "tasks",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )


def downgrade() -> None:
    op.alter_column(
        "tasks",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )
    for table in reversed(TABLES):
        op.drop_constraint(
            f"fk_{table}_company", table, type_="foreignkey"
        )
