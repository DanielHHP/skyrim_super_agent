"""add identity, collaboration, projects and tenant ownership

Revision ID: 0010
Revises: 0009
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
TEXT = mysql.MEDIUMTEXT()


def _legacy_users(bind: sa.Connection) -> tuple[str, list[tuple[str, str]]]:
    rows = bind.execute(
        sa.text(
            """
            SELECT owner_identity AS identity FROM agents
            UNION SELECT owner_identity FROM chat_sessions
            UNION SELECT owner_identity FROM tasks
            UNION SELECT owner_identity FROM automations
            UNION SELECT owner_identity FROM skills
            UNION SELECT created_by FROM connectors
            UNION SELECT owner_identity FROM inbox_sources
            UNION SELECT owner_identity FROM task_drafts
            UNION SELECT owner_identity FROM mcp_grants
            """
        )
    )
    identities = sorted(
        {
            str(row.identity).strip()
            for row in rows
            if row.identity is not None and str(row.identity).strip()
        }
    )
    if not identities:
        identities = [
            os.getenv("CHAT_IDENTITY", "local-dev-user").strip()
            or "local-dev-user"
        ]
    names: set[str] = set()
    result: list[tuple[str, str]] = []
    for identity in identities:
        raw = identity.casefold()
        candidate = re.sub(r"\s+", "-", raw)[:64]
        if not candidate:
            candidate = "user-" + hashlib.sha256(
                identity.encode("utf-8")
            ).hexdigest()[:12]
        unique = candidate
        ordinal = 2
        while unique in names:
            suffix = f"-{ordinal}"
            unique = candidate[: 64 - len(suffix)] + suffix
            ordinal += 1
        names.add(unique)
        result.append((identity, unique))
    return identities[0], result


def _add_company_column(table: str, *, nullable: bool) -> None:
    op.add_column(
        table,
        sa.Column(
            "company_id",
            sa.String(length=36),
            nullable=nullable,
        ),
    )


def upgrade() -> None:
    op.create_table(
        "companies",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("slug", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="active",
            nullable=False,
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("slug", name="uq_companies_slug"),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')",
            name="ck_companies_status",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "users",
        sa.Column("id", sa.String(length=128), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column(
            "username_normalized", sa.String(length=64), nullable=False
        ),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column(
            "company_role",
            sa.String(length=16),
            server_default="member",
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.String(length=16),
            server_default="active",
            nullable=False,
        ),
        sa.Column(
            "auth_version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_users_company",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id",
            "username_normalized",
            name="uq_users_company_username",
        ),
        sa.CheckConstraint(
            "company_role IN ('admin', 'member')",
            name="ck_users_company_role",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')",
            name="ck_users_status",
        ),
        sa.CheckConstraint(
            "auth_version > 0", name="ck_users_auth_version"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_users_company_status",
        "users",
        ["company_id", "status"],
    )
    op.create_table(
        "auth_sessions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("token_digest", sa.String(length=64), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("auth_version", sa.Integer(), nullable=False),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("last_activity_at", DATETIME, nullable=False),
        sa.Column("expires_at", DATETIME, nullable=False),
        sa.Column("revoked_at", DATETIME, nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"],
            ["companies.id"],
            name="fk_auth_sessions_company",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_auth_sessions_user",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "token_digest", name="uq_auth_sessions_token_digest"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_auth_sessions_user_expiry",
        "auth_sessions",
        ["user_id", "expires_at"],
    )
    op.create_table(
        "security_audit_events",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("resource_type", sa.String(length=64), nullable=False),
        sa.Column("resource_id", sa.String(length=128), nullable=True),
        sa.Column(
            "result_category", sa.String(length=32), nullable=False
        ),
        sa.Column("metadata_json", sa.JSON(), nullable=False),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_security_audit_company_created",
        "security_audit_events",
        ["company_id", "created_at"],
    )

    bind = op.get_bind()
    legacy_owner, legacy_users = _legacy_users(bind)
    company_id = str(uuid.uuid4())
    bind.execute(
        sa.text(
            "INSERT INTO companies "
            "(id, slug, name, status, created_at, updated_at) "
            "VALUES (:id, :slug, :name, 'active', "
            "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
        ),
        {
            "id": company_id,
            "slug": (
                os.getenv("LEGACY_COMPANY_SLUG", "legacy-company")
                .strip()
                .casefold()
                or "legacy-company"
            )[:64],
            "name": os.getenv(
                "LEGACY_COMPANY_NAME", "SuperAgent Legacy Company"
            ).strip()[:200]
            or "SuperAgent Legacy Company",
        },
    )
    for identity, username in legacy_users:
        bind.execute(
            sa.text(
                "INSERT INTO users "
                "(id, company_id, username_normalized, display_name, "
                "password_hash, company_role, status, auth_version, "
                "created_at, updated_at) VALUES "
                "(:id, :company_id, :username, :display_name, '!', "
                "'member', 'active', 1, UTC_TIMESTAMP(6), "
                "UTC_TIMESTAMP(6))"
            ),
            {
                "id": identity[:128],
                "company_id": company_id,
                "username": username,
                "display_name": identity[:100],
            },
        )

    company_tables = [
        "agents",
        "agent_drafts",
        "chat_sessions",
        "automations",
        "skills",
        "task_drafts",
        "mcp_grants",
    ]
    for table in company_tables:
        _add_company_column(table, nullable=True)
    for table in company_tables:
        bind.execute(
            sa.text(
                f"UPDATE `{table}` AS r JOIN users AS u "
                "ON u.id = r.owner_identity SET r.company_id = u.company_id"
            )
        )
        op.alter_column(
            table,
            "company_id",
            existing_type=sa.String(length=36),
            nullable=False,
        )
    _add_company_column("connectors", nullable=True)
    bind.execute(
        sa.text(
            "UPDATE connectors AS r JOIN users AS u "
            "ON u.id = r.created_by SET r.company_id = u.company_id"
        )
    )
    op.alter_column(
        "connectors",
        "company_id",
        existing_type=sa.String(length=36),
        nullable=False,
    )

    for table in [
        "inbox_sources",
        "inbox_batches",
        "inbox_events",
        "inbox_proposals",
        "inbox_actions",
        "inbox_work_items",
        "inbox_runs",
        "inbox_tracking",
        "inbox_daily_budgets",
        "mcp_audit_events",
    ]:
        _add_company_column(table, nullable=True)
        bind.execute(
            sa.text(
                f"UPDATE `{table}` AS r JOIN users AS u "
                "ON u.id = r.owner_identity SET r.company_id = u.company_id"
            )
        )

    op.add_column(
        "chat_sessions",
        sa.Column("created_by", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "chat_sessions",
        sa.Column("project_id", sa.String(length=36), nullable=True),
    )
    bind.execute(
        sa.text(
            "UPDATE chat_sessions SET created_by = owner_identity "
            "WHERE created_by IS NULL"
        )
    )
    op.add_column(
        "chat_messages",
        sa.Column("actor_identity", sa.String(length=128), nullable=True),
    )
    bind.execute(
        sa.text(
            "UPDATE chat_messages AS m "
            "JOIN chat_sessions AS s ON s.id = m.session_id "
            "SET m.actor_identity = CASE "
            "WHEN m.role = 'user' THEN s.owner_identity ELSE NULL END "
            "WHERE m.actor_identity IS NULL"
        )
    )
    for column in [
        sa.Column("company_id", sa.String(length=36), nullable=True),
        sa.Column("actor_identity", sa.String(length=128), nullable=True),
        sa.Column(
            "scope_revision",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column("auth_digest", sa.String(length=64), nullable=True),
        sa.Column(
            "context_mode",
            sa.String(length=32),
            server_default="resume",
            nullable=False,
        ),
    ]:
        op.add_column("chat_cli_sessions", column)
    bind.execute(
        sa.text(
            "UPDATE chat_cli_sessions AS c "
            "JOIN chat_sessions AS s ON s.id = c.session_id "
            "SET c.company_id = s.company_id, "
            "c.actor_identity = s.owner_identity"
        )
    )

    for column in [
        sa.Column("company_id", sa.String(length=36), nullable=True),
        sa.Column("actor_identity", sa.String(length=128), nullable=True),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("workspace_ref", sa.String(length=255), nullable=True),
    ]:
        op.add_column("tasks", column)
    bind.execute(
        sa.text(
            "UPDATE tasks AS t JOIN users AS u "
            "ON u.id = t.owner_identity "
            "SET t.company_id = u.company_id, "
            "t.actor_identity = t.owner_identity "
            "WHERE t.company_id IS NULL OR t.actor_identity IS NULL"
        )
    )

    op.create_table(
        "agent_members",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("agent_id", sa.String(length=128), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("added_by", sa.String(length=128), nullable=False),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"],
            name="fk_agent_members_agent", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_agent_members_user", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint(
            "company_id", "agent_id", "user_id",
            name="uq_agent_members_scope"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_agent_members_user_active",
        "agent_members",
        ["company_id", "user_id", "active"],
    )
    op.create_table(
        "agent_invites",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("agent_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("invitee_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("scope_revision", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("expires_at", DATETIME, nullable=False),
        sa.Column("owner_confirmed_at", DATETIME, nullable=True),
        sa.Column("accepted_at", DATETIME, nullable=True),
        sa.Column("declined_at", DATETIME, nullable=True),
        sa.Column("cancelled_at", DATETIME, nullable=True),
        sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False
        ),
        sa.Column(
            "open_key",
            sa.String(length=300),
            nullable=True,
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["agent_id"], ["agents.id"],
            name="fk_agent_invites_agent", ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["invitee_id"], ["users.id"],
            name="fk_agent_invites_invitee", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint(
            "open_key", name="uq_agent_invites_open_scope"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_agent_invites_agent_status",
        "agent_invites",
        ["company_id", "agent_id", "status"],
    )
    op.create_index(
        "ix_agent_invites_invitee_status",
        "agent_invites",
        ["company_id", "invitee_id", "status"],
    )

    op.create_table(
        "projects",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", TEXT, nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            server_default="active",
            nullable=False,
        ),
        sa.Column("lead_agent_id", sa.String(length=128), nullable=False),
        sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["lead_agent_id"], ["agents.id"],
            name="fk_projects_lead", ondelete="RESTRICT"
        ),
        sa.CheckConstraint(
            "status IN ('creating', 'active', 'archived')",
            name="ck_projects_status",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_projects_company_owner_status",
        "projects",
        ["company_id", "owner_id", "status"],
    )
    op.create_table(
        "project_invites",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("inviter_id", sa.String(length=128), nullable=False),
        sa.Column("invitee_id", sa.String(length=128), nullable=False),
        sa.Column("scope", sa.JSON(), nullable=False),
        sa.Column("scope_revision", sa.Integer(), nullable=False),
        sa.Column(
            "status",
            sa.String(length=32),
            server_default="pending",
            nullable=False,
        ),
        sa.Column("expires_at", DATETIME, nullable=False),
        sa.Column("accepted_at", DATETIME, nullable=True),
        sa.Column("declined_at", DATETIME, nullable=True),
        sa.Column("cancelled_at", DATETIME, nullable=True),
        sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False
        ),
        sa.Column(
            "open_key",
            sa.String(length=300),
            nullable=True,
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"],
            name="fk_project_invites_project", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["invitee_id"], ["users.id"],
            name="fk_project_invites_invitee", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint(
            "open_key", name="uq_project_invites_open_scope"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_project_invites_project_status",
        "project_invites",
        ["company_id", "project_id", "status"],
    )
    op.create_table(
        "project_members",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("added_by", sa.String(length=128), nullable=False),
        sa.Column(
            "active", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("scope_revision", sa.Integer(), nullable=False),
        sa.Column(
            "version", sa.Integer(), server_default="1", nullable=False
        ),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"],
            name="fk_project_members_project", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_project_members_user", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint(
            "company_id", "project_id", "user_id",
            name="uq_project_members_scope"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_project_members_user_active",
        "project_members",
        ["company_id", "user_id", "active"],
    )
    op.create_table(
        "project_items",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=24), nullable=False),
        sa.Column("item_id", sa.String(length=128), nullable=False),
        sa.Column(
            "agent_slot",
            sa.String(length=128),
            nullable=True,
        ),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"],
            name="fk_project_items_project", ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "company_id", "project_id", "kind", "item_id",
            name="uq_project_items_scope"
        ),
        sa.UniqueConstraint(
            "agent_slot", name="uq_project_items_one_agent"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_project_items_project_kind",
        "project_items",
        ["company_id", "project_id", "kind"],
    )
    for table, columns in {
        "project_briefs": [
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("goal", TEXT, nullable=False),
            sa.Column("background", TEXT, nullable=False),
            sa.Column("conventions", TEXT, nullable=False),
            sa.Column("terminology", TEXT, nullable=False),
            sa.Column(
                "version", sa.Integer(), server_default="1", nullable=False
            ),
            sa.Column("updated_by", sa.String(length=128), nullable=False),
            sa.Column("created_at", DATETIME, nullable=False),
            sa.Column("updated_at", DATETIME, nullable=False),
        ],
        "project_memories": [
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("content", TEXT, nullable=False),
            sa.Column("source", sa.String(length=500), nullable=False),
            sa.Column("actor_id", sa.String(length=128), nullable=False),
            sa.Column(
                "version", sa.Integer(), server_default="1", nullable=False
            ),
            sa.Column("created_at", DATETIME, nullable=False),
            sa.Column("updated_at", DATETIME, nullable=False),
        ],
        "project_repos": [
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("reference", sa.String(length=1000), nullable=False),
            sa.Column("default_branch", sa.String(length=200), nullable=False),
            sa.Column("purpose", sa.String(length=1000), nullable=False),
            sa.Column("delivery_mode", sa.String(length=200), nullable=False),
            sa.Column("created_by", sa.String(length=128), nullable=False),
            sa.Column("created_at", DATETIME, nullable=False),
        ],
        "project_files": [
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("project_id", sa.String(length=36), nullable=False),
            sa.Column("name", sa.String(length=255), nullable=False),
            sa.Column("media_type", sa.String(length=128), nullable=False),
            sa.Column("storage_ref", sa.String(length=255), nullable=False),
            sa.Column("size_bytes", sa.Integer(), nullable=False),
            sa.Column("sha256", sa.String(length=64), nullable=False),
            sa.Column("created_by", sa.String(length=128), nullable=False),
            sa.Column("mounted_at", DATETIME, nullable=False),
        ],
        "workspace_refs": [
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("scope_type", sa.String(length=32), nullable=False),
            sa.Column("scope_id", sa.String(length=128), nullable=False),
            sa.Column("actor_id", sa.String(length=128), nullable=False),
            sa.Column(
                "revision", sa.Integer(), server_default="1", nullable=False
            ),
            sa.Column("root_ref", sa.String(length=255), nullable=False),
            sa.Column(
                "status",
                sa.String(length=24),
                server_default="active",
                nullable=False,
            ),
            sa.Column("created_at", DATETIME, nullable=False),
            sa.Column("updated_at", DATETIME, nullable=False),
        ],
        "cli_state_bindings": [
            sa.Column("id", sa.String(length=36), nullable=False),
            sa.Column("company_id", sa.String(length=36), nullable=False),
            sa.Column("agent_id", sa.String(length=128), nullable=False),
            sa.Column("session_id", sa.String(length=36), nullable=False),
            sa.Column("actor_id", sa.String(length=128), nullable=False),
            sa.Column("cli_type", sa.String(length=64), nullable=False),
            sa.Column("environment_key", sa.String(length=64), nullable=False),
            sa.Column("scope_revision", sa.Integer(), nullable=False),
            sa.Column("auth_digest", sa.String(length=64), nullable=True),
            sa.Column("state_ref", sa.String(length=255), nullable=False),
            sa.Column("message_cursor", sa.String(length=64), nullable=True),
            sa.Column(
                "context_mode",
                sa.String(length=32),
                server_default="resume",
                nullable=False,
            ),
            sa.Column("created_at", DATETIME, nullable=False),
            sa.Column("updated_at", DATETIME, nullable=False),
        ],
    }.items():
        project_fk = (
            sa.ForeignKeyConstraint(
                ["project_id"],
                ["projects.id"],
                name=f"fk_{table}_project",
                ondelete="CASCADE",
            )
            if any(item.name == "project_id" for item in columns)
            else None
        )
        op.create_table(
            table,
            *columns,
            sa.PrimaryKeyConstraint("id"),
            *([project_fk] if project_fk is not None else []),
            mysql_charset="utf8mb4",
        )

    op.create_unique_constraint(
        "uq_project_briefs_project",
        "project_briefs",
        ["project_id"],
    )
    op.create_index(
        "ix_project_memories_project_created",
        "project_memories",
        ["company_id", "project_id", "created_at"],
    )
    op.create_index(
        "ix_project_repos_project",
        "project_repos",
        ["company_id", "project_id"],
    )
    op.create_index(
        "ix_project_files_project_created",
        "project_files",
        ["company_id", "project_id", "mounted_at"],
    )
    op.create_index(
        "ix_workspace_refs_scope",
        "workspace_refs",
        ["company_id", "scope_type", "scope_id"],
    )
    op.create_unique_constraint(
        "uq_cli_state_bindings_scope",
        "cli_state_bindings",
        [
            "company_id",
            "agent_id",
            "session_id",
            "actor_id",
            "cli_type",
            "environment_key",
        ],
    )

    # Legacy chat/task aggregates receive explicit tenant and actor metadata.
    op.create_index(
        "ix_chat_sessions_company_owner",
        "chat_sessions",
        ["company_id", "owner_identity", "updated_at"],
    )
    op.create_index(
        "ix_tasks_company_actor",
        "tasks",
        ["company_id", "actor_identity", "created_at"],
    )
    op.create_index(
        "ix_tasks_project_created",
        "tasks",
        ["company_id", "project_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_tasks_project_created", table_name="tasks")
    op.drop_index("ix_tasks_company_actor", table_name="tasks")
    op.drop_index("ix_chat_sessions_company_owner", table_name="chat_sessions")
    op.drop_table("cli_state_bindings")
    op.drop_index(
        "ix_workspace_refs_scope", table_name="workspace_refs"
    )
    op.drop_table("workspace_refs")
    op.drop_index(
        "ix_project_files_project_created", table_name="project_files"
    )
    op.drop_table("project_files")
    op.drop_index("ix_project_repos_project", table_name="project_repos")
    op.drop_table("project_repos")
    op.drop_index(
        "ix_project_memories_project_created",
        table_name="project_memories",
    )
    op.drop_table("project_memories")
    op.drop_table("project_briefs")
    op.drop_index(
        "ix_project_items_project_kind", table_name="project_items"
    )
    op.drop_table("project_items")
    op.drop_index(
        "ix_project_members_user_active", table_name="project_members"
    )
    op.drop_table("project_members")
    op.drop_index(
        "ix_project_invites_project_status",
        table_name="project_invites",
    )
    op.drop_table("project_invites")
    op.drop_index(
        "ix_projects_company_owner_status", table_name="projects"
    )
    op.drop_table("projects")
    op.drop_index(
        "ix_agent_invites_invitee_status",
        table_name="agent_invites",
    )
    op.drop_index(
        "ix_agent_invites_agent_status", table_name="agent_invites"
    )
    op.drop_table("agent_invites")
    op.drop_index(
        "ix_agent_members_user_active", table_name="agent_members"
    )
    op.drop_table("agent_members")

    op.drop_column("tasks", "workspace_ref")
    op.drop_column("tasks", "project_id")
    op.drop_column("tasks", "actor_identity")
    op.drop_column("tasks", "company_id")
    for column in [
        "context_mode",
        "auth_digest",
        "scope_revision",
        "actor_identity",
        "company_id",
    ]:
        op.drop_column("chat_cli_sessions", column)
    op.drop_column("chat_messages", "actor_identity")
    op.drop_column("chat_sessions", "project_id")
    op.drop_column("chat_sessions", "created_by")
    for table in [
        "mcp_audit_events",
        "inbox_daily_budgets",
        "inbox_tracking",
        "inbox_runs",
        "inbox_work_items",
        "inbox_actions",
        "inbox_proposals",
        "inbox_events",
        "inbox_batches",
        "inbox_sources",
    ]:
        op.drop_column(table, "company_id")
    for table in reversed(
        [
            "agents",
            "agent_drafts",
            "chat_sessions",
            "automations",
            "skills",
            "connectors",
            "task_drafts",
            "mcp_grants",
        ]
    ):
        op.drop_column(table, "company_id")
    op.drop_table("security_audit_events")
    op.drop_table("auth_sessions")
    op.drop_table("users")
    op.drop_table("companies")
