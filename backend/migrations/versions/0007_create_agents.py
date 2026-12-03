"""create agents, skill bindings, agent drafts and run associations

Revision ID: 0007
Revises: 0006
"""

from __future__ import annotations

import json
import os
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
MEDIUMTEXT = mysql.MEDIUMTEXT()


def _agent_id(owner: str, kind: str) -> str:
    if kind == "super":
        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"superagent:agent:{owner}:super",
            )
        )
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"superagent:agent:{owner}:legacy-standard",
        )
    )


def _seed_existing_agents(bind: sa.Connection) -> None:
    legacy_owner = os.getenv("CHAT_IDENTITY", "local-dev-user").strip()
    legacy_agent_id = os.getenv(
        "CHAT_AGENT_ID", "superagent.default"
    ).strip()
    task_owner = os.getenv("TASK_IDENTITY", legacy_owner).strip()
    task_agent_id = os.getenv(
        "TASK_AGENT_ID", legacy_agent_id
    ).strip()
    default_adapter = os.getenv(
        "RUNTIME_DEFAULT_ADAPTER", "mock"
    ).strip()
    default_environment = os.getenv(
        "RUNTIME_DEFAULT_ENVIRONMENT", "local"
    ).strip()
    default_model = os.getenv("CHAT_MODEL_ID", "").strip() or None

    session_pairs = list(
        bind.execute(
            sa.text(
                "SELECT owner_identity, agent_id, "
                "MAX(updated_at) AS latest_at "
                "FROM chat_sessions "
                "GROUP BY owner_identity, agent_id"
            )
        )
    )
    pairs: dict[tuple[str, str], object] = {
        (str(row.owner_identity), str(row.agent_id)): row.latest_at
        for row in session_pairs
    }
    pairs.setdefault((legacy_owner, legacy_agent_id), None)
    pairs.setdefault((task_owner, task_agent_id), None)

    existing = {
        str(row.id): str(row.owner_identity)
        for row in bind.execute(
            sa.text("SELECT id, owner_identity FROM agents")
        )
    }
    owners = sorted({owner for owner, _agent_id_value in pairs})
    for owner, configured_agent_id in pairs:
        actual_id = (
            configured_agent_id
            if configured_agent_id not in existing
            else _agent_id(owner, "standard")
        )
        if actual_id in existing and existing[actual_id] != owner:
            raise RuntimeError(
                "Agent migration conflict: the legacy Agent ID is owned "
                "by another identity"
            )
        if actual_id != configured_agent_id:
            duplicate = bind.execute(
                sa.text(
                    "SELECT 1 FROM chat_sessions "
                    "WHERE owner_identity = :owner "
                    "AND agent_id = :agent_id LIMIT 1"
                ),
                {"owner": owner, "agent_id": configured_agent_id},
            ).first()
            if duplicate is None:
                continue
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO agents "
                "(id, owner_identity, kind, name, role_description, "
                "personality, avatar, model_mode, execution_config_ref, "
                "connector_bindings, status, agent_revision, "
                "current_session_id, deleted_by, deleted_at, created_at, "
                "updated_at) VALUES "
                "(:id, :owner, 'standard', :name, '', '', NULL, "
                "'default', NULL, :bindings, 'active', 1, NULL, NULL, "
                "NULL, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
            ),
            {
                "id": actual_id,
                "owner": owner,
                "name": "历史教学 Agent",
                "bindings": "[]",
            },
        )
        if actual_id != configured_agent_id:
            bind.execute(
                sa.text(
                    "UPDATE chat_sessions SET agent_id = :new_id "
                    "WHERE owner_identity = :owner "
                    "AND agent_id = :old_id"
                ),
                {
                    "new_id": actual_id,
                    "owner": owner,
                    "old_id": configured_agent_id,
                },
            )
        existing[actual_id] = owner

        latest = bind.execute(
            sa.text(
                "SELECT id FROM chat_sessions "
                "WHERE owner_identity = :owner AND agent_id = :agent_id "
                "ORDER BY updated_at DESC, id DESC LIMIT 1"
            ),
            {"owner": owner, "agent_id": actual_id},
        ).first()
        if latest is not None:
            bind.execute(
                sa.text(
                    "UPDATE agents SET current_session_id = :session_id "
                    "WHERE id = :agent_id"
                ),
                {
                    "session_id": str(latest.id),
                    "agent_id": actual_id,
                },
            )

    for owner in owners:
        super_id = _agent_id(owner, "super")
        if super_id in existing and existing[super_id] != owner:
            raise RuntimeError(
                "Agent migration conflict: deterministic SuperAgent ID "
                "is owned by another identity"
            )
        bind.execute(
            sa.text(
                "INSERT IGNORE INTO agents "
                "(id, owner_identity, kind, name, role_description, "
                "personality, avatar, model_mode, execution_config_ref, "
                "connector_bindings, status, agent_revision, "
                "current_session_id, deleted_by, deleted_at, created_at, "
                "updated_at) VALUES "
                "(:id, :owner, 'super', 'SuperAgent', :role, :personality, "
                "'✦', 'default', NULL, :bindings, 'active', 1, NULL, NULL, "
                "NULL, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
            ),
            {
                "id": super_id,
                "owner": owner,
                "role": (
                    "理解员工目标，先复用已有数字员工；需要新成员或后台"
                    "任务时，只能提出待人工确认的草案。"
                ),
                "personality": "清晰、审慎，先说明假设和边界。",
                "bindings": "[]",
            },
        )
        existing[super_id] = owner
        super_session = bind.execute(
            sa.text(
                "SELECT id FROM chat_sessions "
                "WHERE owner_identity = :owner AND agent_id = :agent_id "
                "LIMIT 1"
            ),
            {"owner": owner, "agent_id": super_id},
        ).first()
        if super_session is None:
            session_id = str(uuid.uuid4())
            bind.execute(
                sa.text(
                    "INSERT INTO chat_sessions "
                    "(id, owner_identity, agent_id, adapter, environment, "
                    "model_id, title, workspace_ref, current_run_id, status, "
                    "block_reason, config_snapshot, created_at, updated_at) "
                    "VALUES (:id, :owner, :agent_id, :adapter, :environment, "
                    ":model, 'SuperAgent', :workspace_ref, NULL, 'idle', NULL, "
                    ":config, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
                ),
                {
                    "id": session_id,
                    "owner": owner,
                    "agent_id": super_id,
                    "adapter": default_adapter,
                    "environment": default_environment,
                    "model": default_model,
                    "workspace_ref": f"chat-sessions/{session_id}",
                    "config": json.dumps(
                        {
                            "agent_id": super_id,
                            "agent_revision": 1,
                            "agent_kind": "super",
                            "adapter": default_adapter,
                            "environment": default_environment,
                            "model_id": default_model,
                            "execution_config_ref": (
                                f"{default_adapter}:{default_environment}"
                            ),
                            "execution_config_version": (
                                f"{default_adapter}:"
                                f"{default_environment}:"
                                f"{default_model or 'default'}"
                            ),
                        },
                        separators=(",", ":"),
                    ),
                },
            )
            bind.execute(
                sa.text(
                    "UPDATE agents SET current_session_id = :session_id "
                    "WHERE id = :agent_id"
                ),
                {"session_id": session_id, "agent_id": super_id},
            )

def _drop_fk_by_column(
    bind: sa.Connection, table: str, column: str
) -> None:
    inspector = sa.inspect(bind)
    for fk in inspector.get_foreign_keys(table):
        if column in fk.get("constrained_columns", []):
            op.drop_constraint(
                fk["name"], table, type_="foreignkey"
            )
            return


def upgrade() -> None:
    op.create_table(
        "agents",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "kind",
            sa.String(length=16),
            server_default="standard",
            nullable=False,
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("role_description", MEDIUMTEXT, nullable=False),
        sa.Column("personality", MEDIUMTEXT, nullable=False),
        sa.Column("avatar", sa.String(length=32), nullable=True),
        sa.Column(
            "model_mode",
            sa.String(length=16),
            server_default="default",
            nullable=False,
        ),
        sa.Column(
            "execution_config_ref", sa.String(length=255), nullable=True
        ),
        sa.Column("connector_bindings", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "agent_revision",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "current_session_id", sa.String(length=36), nullable=True
        ),
        sa.Column(
            "super_owner_key",
            sa.String(length=128),
            sa.Computed(
                "CASE WHEN kind = 'super' AND deleted_at IS NULL "
                "THEN owner_identity ELSE NULL END",
                persisted=True,
            ),
            nullable=True,
        ),
        sa.Column("deleted_by", sa.String(length=128), nullable=True),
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
        sa.CheckConstraint(
            "kind IN ('standard', 'super')",
            name="ck_agents_kind",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'deleted')",
            name="ck_agents_status",
        ),
        sa.CheckConstraint(
            "model_mode IN ('default', 'pinned')",
            name="ck_agents_model_mode",
        ),
        sa.CheckConstraint(
            "agent_revision > 0",
            name="ck_agents_revision",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "super_owner_key",
            name="uq_agents_one_super_per_owner",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_agents_owner_updated",
        "agents",
        ["owner_identity", "updated_at", "id"],
    )
    op.create_index(
        "ix_agents_current_session",
        "agents",
        ["current_session_id"],
    )

    op.create_table(
        "agent_skills",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False
        ),
        sa.Column("agent_id", sa.String(length=128), nullable=False),
        sa.Column("skill_id", sa.String(length=36), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["agent_id"],
            ["agents.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"],
            ["skills.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "agent_id",
            "skill_id",
            name="uq_agent_skills_agent_skill",
        ),
        sa.UniqueConstraint(
            "agent_id",
            "position",
            name="uq_agent_skills_agent_position",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_agent_skills_skill",
        "agent_skills",
        ["skill_id"],
    )

    op.create_table(
        "agent_drafts",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column(
            "draft_type",
            sa.String(length=16),
            server_default="agent",
            nullable=False,
        ),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "initiator_agent_id", sa.String(length=128), nullable=False
        ),
        sa.Column("session_id", sa.String(length=36), nullable=False),
        sa.Column(
            "source_chat_run_id", sa.String(length=36), nullable=False
        ),
        sa.Column(
            "consuming_chat_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("role_description", MEDIUMTEXT, nullable=False),
        sa.Column("personality", MEDIUMTEXT, nullable=False),
        sa.Column("avatar", sa.String(length=32), nullable=True),
        sa.Column(
            "model_mode",
            sa.String(length=16),
            server_default="default",
            nullable=False,
        ),
        sa.Column(
            "execution_config_ref", sa.String(length=255), nullable=True
        ),
        sa.Column("skill_ids", sa.JSON(), nullable=False),
        sa.Column("skill_snapshots", sa.JSON(), nullable=False),
        sa.Column("connector_bindings", sa.JSON(), nullable=False),
        sa.Column("connector_snapshots", sa.JSON(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="pending",
            nullable=False,
        ),
        sa.Column(
            "confirmed_by", sa.String(length=128), nullable=True
        ),
        sa.Column("confirmed_at", DATETIME, nullable=True),
        sa.Column("consumed_at", DATETIME, nullable=True),
        sa.Column("cancelled_at", DATETIME, nullable=True),
        sa.Column("expires_at", DATETIME, nullable=False),
        sa.Column(
            "created_agent_id", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "created_session_id", sa.String(length=36), nullable=True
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
            "draft_type = 'agent'",
            name="ck_agent_drafts_type",
        ),
        sa.CheckConstraint(
            "model_mode IN ('default', 'pinned')",
            name="ck_agent_drafts_model_mode",
        ),
        sa.CheckConstraint(
            "status IN "
            "('pending', 'confirmed', 'consumed', 'cancelled', 'expired')",
            name="ck_agent_drafts_status",
        ),
        sa.ForeignKeyConstraint(
            ["initiator_agent_id"],
            ["agents.id"],
            ondelete="RESTRICT",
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
            ["created_agent_id"],
            ["agents.id"],
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_session_id"],
            ["chat_sessions.id"],
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "created_agent_id",
            name="uq_agent_drafts_created_agent",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_agent_drafts_session_created",
        "agent_drafts",
        ["session_id", "created_at", "id"],
    )
    op.create_index(
        "ix_agent_drafts_source_run",
        "agent_drafts",
        ["source_chat_run_id"],
    )

    op.add_column(
        "tasks",
        sa.Column(
            "assignee_agent_id", sa.String(length=128), nullable=True
        ),
    )
    op.create_index(
        "ix_tasks_assignee_created",
        "tasks",
        ["assignee_agent_id", "created_at", "id"],
    )

    op.add_column(
        "task_drafts",
        sa.Column(
            "assignee_agent_id", sa.String(length=128), nullable=True
        ),
    )
    op.add_column(
        "task_drafts",
        sa.Column(
            "assignee_agent_revision", sa.Integer(), nullable=True
        ),
    )
    op.add_column(
        "task_drafts",
        sa.Column("assignee_name", sa.String(length=200), nullable=True),
    )
    op.add_column(
        "task_drafts",
        sa.Column("assignee_snapshot", sa.JSON(), nullable=True),
    )

    op.add_column(
        "mcp_grants",
        sa.Column("draft_type", sa.String(length=16), nullable=True),
    )
    bind = op.get_bind()
    _drop_fk_by_column(bind, "mcp_grants", "draft_id")
    bind.execute(
        sa.text(
            "UPDATE mcp_grants SET draft_type = 'task' "
            "WHERE draft_id IS NOT NULL"
        )
    )
    op.create_check_constraint(
        "ck_mcp_grants_draft_type",
        "mcp_grants",
        "draft_type IS NULL OR draft_type IN ('task', 'agent')",
    )

    _seed_existing_agents(bind)

    op.create_foreign_key(
        "fk_chat_sessions_agent",
        "chat_sessions",
        "agents",
        ["agent_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_tasks_assignee_agent",
        "tasks",
        "agents",
        ["assignee_agent_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_task_drafts_assignee_agent",
        "task_drafts",
        "agents",
        ["assignee_agent_id"],
        ["id"],
        ondelete="RESTRICT",
    )


def downgrade() -> None:
    op.drop_constraint(
        "fk_task_drafts_assignee_agent",
        "task_drafts",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_tasks_assignee_agent",
        "tasks",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_chat_sessions_agent",
        "chat_sessions",
        type_="foreignkey",
    )
    op.drop_index(
        "ix_tasks_assignee_created",
        table_name="tasks",
    )
    op.drop_column("tasks", "assignee_agent_id")
    op.drop_column("task_drafts", "assignee_snapshot")
    op.drop_column("task_drafts", "assignee_name")
    op.drop_column("task_drafts", "assignee_agent_revision")
    op.drop_column("task_drafts", "assignee_agent_id")

    op.drop_constraint(
        "ck_mcp_grants_draft_type",
        "mcp_grants",
        type_="check",
    )
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "UPDATE mcp_grants SET draft_id = NULL "
            "WHERE draft_type = 'agent'"
        )
    )
    op.drop_column("mcp_grants", "draft_type")
    op.create_foreign_key(
        "mcp_grants_draft_id",
        "mcp_grants",
        "task_drafts",
        ["draft_id"],
        ["id"],
        ondelete="SET NULL",
    )

    op.drop_table("agent_drafts")
    op.drop_table("agent_skills")
    op.drop_index(
        "ix_agents_current_session", table_name="agents"
    )
    op.drop_index(
        "ix_agents_owner_updated", table_name="agents"
    )
    op.drop_table("agents")
