"""create external MCP connectors, credentials, tests and invocations

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
MEDIUMTEXT = mysql.MEDIUMTEXT()


def upgrade() -> None:
    op.create_table(
        "connectors",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column(
            "description",
            sa.String(length=1000),
            server_default="",
            nullable=False,
        ),
        sa.Column(
            "protocol",
            sa.String(length=32),
            server_default="streamable_http",
            nullable=False,
        ),
        sa.Column("endpoint", sa.String(length=2048), nullable=False),
        sa.Column(
            "auth_method",
            sa.String(length=32),
            server_default="none",
            nullable=False,
        ),
        sa.Column(
            "enabled",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
        ),
        sa.Column("allowed_tools", sa.JSON(), nullable=False),
        sa.Column(
            "config_revision",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "created_by", sa.String(length=128), nullable=False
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
        sa.CheckConstraint(
            "protocol = 'streamable_http'",
            name="ck_connectors_protocol",
        ),
        sa.CheckConstraint(
            "auth_method IN ('none', 'personal_token')",
            name="ck_connectors_auth_method",
        ),
        sa.CheckConstraint(
            "config_revision > 0",
            name="ck_connectors_config_revision",
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_connectors_deleted_enabled",
        "connectors",
        ["deleted_at", "enabled"],
    )
    op.create_index(
        "ix_connectors_updated",
        "connectors",
        ["updated_at", "id"],
    )

    op.create_table(
        "connector_credentials",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False
        ),
        sa.Column("connector_id", sa.String(length=36), nullable=False),
        sa.Column(
            "owner_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("secret_cipher", MEDIUMTEXT, nullable=True),
        sa.Column(
            "key_version", sa.String(length=32), nullable=True
        ),
        sa.Column(
            "credential_version",
            sa.Integer(),
            server_default="1",
            nullable=False,
        ),
        sa.Column(
            "account_label", sa.String(length=255), nullable=True
        ),
        sa.Column("revoked_at", DATETIME, nullable=True),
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
            ["connector_id"],
            ["connectors.id"],
            ondelete="CASCADE",
        ),
        sa.CheckConstraint(
            "credential_version > 0",
            name="ck_connector_credentials_version",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "connector_id",
            "owner_identity",
            name="uq_connector_credentials_owner",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_connector_credentials_connector",
        "connector_credentials",
        ["connector_id", "updated_at"],
    )

    op.create_table(
        "connector_tests",
        sa.Column(
            "id", sa.Integer(), autoincrement=True, nullable=False
        ),
        sa.Column("connector_id", sa.String(length=36), nullable=False),
        sa.Column(
            "actor_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("config_revision", sa.Integer(), nullable=False),
        sa.Column(
            "credential_version", sa.Integer(), nullable=True
        ),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("checked_at", DATETIME, nullable=False),
        sa.Column("discovered_tools", sa.JSON(), nullable=False),
        sa.Column(
            "tool_count",
            sa.Integer(),
            server_default="0",
            nullable=False,
        ),
        sa.Column("sdk_version", sa.String(length=64), nullable=True),
        sa.Column(
            "protocol_version", sa.String(length=64), nullable=True
        ),
        sa.Column("server_name", sa.String(length=255), nullable=True),
        sa.Column(
            "server_version", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "error_category", sa.String(length=64), nullable=True
        ),
        sa.ForeignKeyConstraint(
            ["connector_id"],
            ["connectors.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "connector_id",
            "actor_identity",
            name="uq_connector_tests_actor",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_connector_tests_status",
        "connector_tests",
        ["connector_id", "status", "checked_at"],
    )

    op.create_table(
        "connector_tool_invocations",
        sa.Column(
            "id", sa.BigInteger(), autoincrement=True, nullable=False
        ),
        sa.Column("connector_id", sa.String(length=36), nullable=False),
        sa.Column(
            "actor_identity", sa.String(length=128), nullable=False
        ),
        sa.Column("chat_run_id", sa.String(length=36), nullable=True),
        sa.Column("task_run_id", sa.String(length=36), nullable=True),
        sa.Column("tool_name", sa.String(length=128), nullable=False),
        sa.Column(
            "result_category", sa.String(length=32), nullable=False
        ),
        sa.Column(
            "called_at",
            DATETIME,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_connector_invocations_connector_called",
        "connector_tool_invocations",
        ["connector_id", "called_at"],
    )
    op.create_index(
        "ix_connector_invocations_actor_called",
        "connector_tool_invocations",
        ["actor_identity", "called_at"],
    )
    op.create_index(
        "ix_connector_invocations_chat_run",
        "connector_tool_invocations",
        ["chat_run_id"],
    )
    op.create_index(
        "ix_connector_invocations_task_run",
        "connector_tool_invocations",
        ["task_run_id"],
    )


def downgrade() -> None:
    op.drop_table("connector_tool_invocations")
    op.drop_table("connector_tests")
    op.drop_table("connector_credentials")
    op.drop_table("connectors")
