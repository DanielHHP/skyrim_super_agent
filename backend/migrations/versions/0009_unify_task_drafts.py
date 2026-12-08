"""unify chat and inbox task drafts

Revision ID: 0009
Revises: 0008
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "task_drafts",
        sa.Column(
            "source_kind",
            sa.String(length=16),
            server_default="chat",
            nullable=False,
        ),
    )
    op.add_column(
        "task_drafts",
        sa.Column(
            "source_proposal_id", sa.String(length=36), nullable=True
        ),
    )
    op.alter_column(
        "task_drafts",
        "agent_id",
        existing_type=sa.String(length=128),
        nullable=True,
    )
    op.alter_column(
        "task_drafts",
        "session_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )
    op.alter_column(
        "task_drafts",
        "source_chat_run_id",
        existing_type=sa.String(length=36),
        nullable=True,
    )

    bind = op.get_bind()
    bind.execute(
        sa.text(
            """
            INSERT INTO task_drafts (
                id,
                source_kind,
                owner_identity,
                agent_id,
                session_id,
                source_chat_run_id,
                consuming_chat_run_id,
                source_proposal_id,
                title,
                goal,
                acceptance_criteria,
                input_template_id,
                assignee_agent_id,
                assignee_agent_revision,
                assignee_name,
                assignee_snapshot,
                status,
                task_id,
                confirmed_by,
                confirmed_at,
                consumed_at,
                cancelled_at,
                expires_at,
                created_at,
                updated_at
            )
            SELECT
                UUID(),
                'inbox',
                p.owner_identity,
                NULL,
                NULL,
                NULL,
                NULL,
                p.id,
                JSON_UNQUOTE(JSON_EXTRACT(p.payload, '$.title')),
                JSON_UNQUOTE(JSON_EXTRACT(p.payload, '$.goal')),
                JSON_UNQUOTE(
                    JSON_EXTRACT(p.payload, '$.acceptance_criteria')
                ),
                NULLIF(
                    JSON_UNQUOTE(
                        JSON_EXTRACT(
                            p.draft_config, '$.input_template_id'
                        )
                    ),
                    'null'
                ),
                NULLIF(
                    JSON_UNQUOTE(
                        JSON_EXTRACT(
                            p.draft_config, '$.assignee_agent_id'
                        )
                    ),
                    'null'
                ),
                CAST(
                    JSON_EXTRACT(
                        p.draft_config, '$.assignee_snapshot.agent_revision'
                    )
                    AS UNSIGNED
                ),
                NULLIF(
                    JSON_UNQUOTE(
                        JSON_EXTRACT(
                            p.draft_config, '$.assignee_snapshot.name'
                        )
                    ),
                    'null'
                ),
                JSON_EXTRACT(
                    p.draft_config, '$.assignee_snapshot'
                ),
                CASE p.draft_status
                    WHEN 'pending' THEN 'pending'
                    WHEN 'consumed' THEN 'consumed'
                    WHEN 'cancelled' THEN 'cancelled'
                    WHEN 'expired' THEN 'expired'
                    ELSE 'expired'
                END,
                p.task_id,
                NULL,
                p.confirmed_at,
                p.consumed_at,
                p.cancelled_at,
                COALESCE(
                    p.draft_expires_at,
                    DATE_ADD(p.created_at, INTERVAL 30 MINUTE)
                ),
                p.created_at,
                p.updated_at
            FROM inbox_proposals AS p
            WHERE p.disposition = 'task_candidate'
            """
        )
    )
    bind.execute(
        sa.text(
            """
            UPDATE tasks AS t
            JOIN task_drafts AS d
              ON d.source_proposal_id = t.source_proposal_id
            SET t.source_draft_id = d.id
            WHERE t.source_draft_id IS NULL
            """
        )
    )

    op.create_foreign_key(
        "fk_task_drafts_source_proposal",
        "task_drafts",
        "inbox_proposals",
        ["source_proposal_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_unique_constraint(
        "uq_task_drafts_source_proposal",
        "task_drafts",
        ["source_proposal_id"],
    )
    op.create_index(
        "ix_task_drafts_owner_kind_created",
        "task_drafts",
        ["owner_identity", "source_kind", "created_at", "id"],
    )
    op.create_check_constraint(
        "ck_task_drafts_source_kind",
        "task_drafts",
        "source_kind IN ('chat', 'inbox')",
    )
    op.create_check_constraint(
        "ck_task_drafts_source_fields",
        "task_drafts",
        "(source_kind = 'chat' AND session_id IS NOT NULL "
        "AND source_chat_run_id IS NOT NULL "
        "AND source_proposal_id IS NULL) OR "
        "(source_kind = 'inbox' AND session_id IS NULL "
        "AND source_chat_run_id IS NULL "
        "AND source_proposal_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_task_drafts_source_fields",
        "task_drafts",
        type_="check",
    )
    op.drop_constraint(
        "ck_task_drafts_source_kind",
        "task_drafts",
        type_="check",
    )
    op.drop_index(
        "ix_task_drafts_owner_kind_created",
        table_name="task_drafts",
    )
    op.drop_constraint(
        "fk_task_drafts_source_proposal",
        "task_drafts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "uq_task_drafts_source_proposal",
        "task_drafts",
        type_="unique",
    )
    op.execute(
        """
        UPDATE tasks AS t
        JOIN task_drafts AS d
          ON d.id = t.source_draft_id
        SET t.source_draft_id = NULL
        WHERE d.source_kind = 'inbox'
        """
    )
    op.execute("DELETE FROM task_drafts WHERE source_kind = 'inbox'")
    op.drop_column("task_drafts", "source_proposal_id")
    op.drop_column("task_drafts", "source_kind")
    op.alter_column(
        "task_drafts",
        "source_chat_run_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )
    op.alter_column(
        "task_drafts",
        "session_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )
    op.alter_column(
        "task_drafts",
        "agent_id",
        existing_type=sa.String(length=128),
        nullable=False,
    )
