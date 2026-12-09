"""add model routing, token quota, normalized usage and audit linkage

Revision ID: 0012
Revises: 0011
"""

from __future__ import annotations

import json
import uuid

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import mysql

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None

DATETIME = mysql.DATETIME(fsp=6)
TEXT = mysql.MEDIUMTEXT()
TASK_TYPES = (
    "chat",
    "task_generic",
    "task_coding",
    "task_content",
    "inbox_analysis",
    "inbox_advancement",
)
DEFAULT_SENSITIVE_RULES = {
    "credential_assignment": (
        r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|"
        r"access[_-]?key|authorization)\b\s*[:=]\s*"
        r"(?!\[REDACTED\]|redacted|null|none|example|示例)"
        r"[\"']?(?!\s*(?:<|\[|your[-_ ]?))([^\s\"']{4,})"
    ),
    "openai_key": r"(?i)\bsk-[a-z0-9_-]{16,}\b",
    "github_token": r"(?i)\bgh[pousr]_[a-z0-9]{20,}\b",
    "aws_access_key": r"\bAKIA[0-9A-Z]{16}\b",
    "slack_token": r"(?i)\bxox[baprs]-[a-z0-9-]{10,}\b",
}


def _created_columns() -> list[sa.Column]:
    return [
        sa.Column(
            "created_at", DATETIME, server_default=sa.func.now(),
            nullable=False
        ),
        sa.Column(
            "updated_at", DATETIME, server_default=sa.func.now(),
            nullable=False
        ),
    ]


def upgrade() -> None:
    op.add_column(
        "security_audit_events",
        sa.Column("request_id", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ix_security_audit_company_action_created",
        "security_audit_events",
        ["company_id", "action", "created_at"],
    )
    op.add_column(
        "inbox_events",
        sa.Column(
            "blocked_reason", sa.String(length=128), nullable=True
        ),
    )

    op.create_table(
        "company_cost_settings",
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column(
            "timezone", sa.String(length=128), nullable=False,
            server_default="Asia/Shanghai"
        ),
        sa.Column(
            "unlimited_monthly_tokens", sa.Boolean(), nullable=False,
            server_default=sa.true()
        ),
        sa.Column(
            "monthly_token_limit", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "reserve_chat_tokens", sa.Integer(), nullable=False,
            server_default="4000"
        ),
        sa.Column(
            "reserve_task_tokens", sa.Integer(), nullable=False,
            server_default="20000"
        ),
        sa.Column(
            "reserve_inbox_analysis_tokens", sa.Integer(), nullable=False,
            server_default="4000"
        ),
        sa.Column(
            "reserve_inbox_advancement_tokens", sa.Integer(),
            nullable=False, server_default="4000"
        ),
        sa.Column(
            "version", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        *_created_columns(),
        sa.PrimaryKeyConstraint("company_id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_company_cost_settings_company",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "reserve_chat_tokens > 0 AND reserve_task_tokens > 0 "
            "AND reserve_inbox_analysis_tokens > 0 "
            "AND reserve_inbox_advancement_tokens > 0",
            name="ck_company_cost_reserve_positive",
        ),
        sa.CheckConstraint(
            "unlimited_monthly_tokens = 1 "
            "OR monthly_token_limit IS NOT NULL",
            name="ck_company_cost_limit_defined",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "sensitive_input_policies",
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column(
            "rule_version", sa.String(length=32), nullable=False,
            server_default="sensitive-v1"
        ),
        sa.Column("rules", sa.JSON(), nullable=False),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        *_created_columns(),
        sa.PrimaryKeyConstraint("company_id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_sensitive_input_policies_company",
            ondelete="RESTRICT",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "model_candidates",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("cli_id", sa.String(length=64), nullable=False),
        sa.Column("model_id", sa.String(length=128), nullable=False),
        sa.Column(
            "enabled", sa.Boolean(), nullable=False,
            server_default=sa.true()
        ),
        sa.Column(
            "tier", sa.String(length=16), nullable=False,
            server_default="standard"
        ),
        sa.Column("supported_task_types", sa.JSON(), nullable=False),
        sa.Column("supported_data_scopes", sa.JSON(), nullable=False),
        sa.Column("supported_environments", sa.JSON(), nullable=False),
        sa.Column(
            "admin_order", sa.Integer(), nullable=False,
            server_default="100"
        ),
        sa.Column(
            "supports_model_selection", sa.Boolean(), nullable=False,
            server_default=sa.true()
        ),
        sa.Column(
            "revision", sa.Integer(), nullable=False,
            server_default="1"
        ),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column("updated_by", sa.String(length=128), nullable=False),
        *_created_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_model_candidates_company",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "cli_id", "model_id",
            name="uq_model_candidates_company_cli_model",
        ),
        sa.CheckConstraint(
            "tier IN ('economy', 'standard', 'high')",
            name="ck_model_candidates_tier",
        ),
        sa.CheckConstraint(
            "revision > 0", name="ck_model_candidates_revision"
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_model_candidates_company_enabled_order",
        "model_candidates",
        ["company_id", "enabled", "admin_order"],
    )
    op.create_table(
        "model_price_versions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("candidate_id", sa.String(length=36), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column(
            "input_price", sa.Numeric(18, 8), nullable=False
        ),
        sa.Column(
            "output_price", sa.Numeric(18, 8), nullable=False
        ),
        sa.Column(
            "cache_read_price", sa.Numeric(18, 8), nullable=True
        ),
        sa.Column(
            "cache_write_price", sa.Numeric(18, 8), nullable=True
        ),
        sa.Column(
            "unit_tokens", sa.BigInteger(), nullable=False,
            server_default="1000000"
        ),
        sa.Column("effective_at", DATETIME, nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("billing_semantics", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.String(length=128), nullable=False),
        sa.Column(
            "created_at", DATETIME, server_default=sa.func.now(),
            nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_model_price_versions_company",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["candidate_id"], ["model_candidates.id"],
            name="fk_model_price_versions_candidate",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "candidate_id", "version",
            name="uq_model_price_versions_candidate_version",
        ),
        sa.CheckConstraint(
            "input_price >= 0 AND output_price >= 0 "
            "AND unit_tokens > 0",
            name="ck_model_price_versions_values",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_model_price_versions_candidate_effective",
        "model_price_versions",
        ["candidate_id", "effective_at"],
    )
    op.create_table(
        "routing_rules",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column(
            "default_tier", sa.String(length=16), nullable=False,
            server_default="standard"
        ),
        sa.Column("allowed_tiers", sa.JSON(), nullable=False),
        sa.Column(
            "default_chat_candidate_id", sa.String(length=36),
            nullable=True
        ),
        sa.Column(
            "allow_user_model_selection", sa.Boolean(), nullable=False,
            server_default=sa.false()
        ),
        sa.Column(
            "rule_version", sa.Integer(), nullable=False,
            server_default="1"
        ),
        sa.Column("updated_by", sa.String(length=128), nullable=False),
        *_created_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_routing_rules_company", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["default_chat_candidate_id"], ["model_candidates.id"],
            name="fk_routing_rules_default_candidate",
            ondelete="SET NULL",
        ),
        sa.UniqueConstraint(
            "company_id", "task_type",
            name="uq_routing_rules_company_task_type",
        ),
        sa.CheckConstraint(
            "default_tier IN ('economy', 'standard', 'high')",
            name="ck_routing_rules_default_tier",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "routing_decisions",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("run_kind", sa.String(length=32), nullable=False),
        sa.Column(
            "platform_run_id", sa.String(length=36), nullable=False
        ),
        sa.Column("task_type", sa.String(length=64), nullable=False),
        sa.Column("candidate_snapshot", sa.JSON(), nullable=False),
        sa.Column("excluded_candidates", sa.JSON(), nullable=False),
        sa.Column(
            "selected_candidate_id", sa.String(length=36), nullable=False
        ),
        sa.Column("selected_cli", sa.String(length=64), nullable=False),
        sa.Column(
            "selected_model", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "requested_model", sa.String(length=128), nullable=True
        ),
        sa.Column("selected_tier", sa.String(length=16), nullable=False),
        sa.Column(
            "selection_source", sa.String(length=32), nullable=False
        ),
        sa.Column("rule_version", sa.String(length=64), nullable=True),
        sa.Column("reason_code", sa.String(length=64), nullable=False),
        sa.Column("reason_text", sa.String(length=500), nullable=False),
        sa.Column("price_snapshot", sa.JSON(), nullable=True),
        sa.Column("decided_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_routing_decisions_company",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "run_kind", "platform_run_id",
            name="uq_routing_decisions_platform_run",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "user_quota_periods",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("period_start", DATETIME, nullable=False),
        sa.Column("period_end", DATETIME, nullable=False),
        sa.Column("timezone", sa.String(length=128), nullable=False),
        sa.Column(
            "unlimited", sa.Boolean(), nullable=False,
            server_default=sa.true()
        ),
        sa.Column("limit_tokens", sa.BigInteger(), nullable=True),
        sa.Column(
            "settled_tokens", sa.BigInteger(), nullable=False,
            server_default="0"
        ),
        sa.Column(
            "reserved_tokens", sa.BigInteger(), nullable=False,
            server_default="0"
        ),
        sa.Column(
            "unknown_tokens", sa.BigInteger(), nullable=False,
            server_default="0"
        ),
        sa.Column(
            "reservation_count", sa.Integer(), nullable=False,
            server_default="0"
        ),
        sa.Column(
            "unsettled_count", sa.Integer(), nullable=False,
            server_default="0"
        ),
        sa.Column(
            "unknown_count", sa.Integer(), nullable=False,
            server_default="0"
        ),
        sa.Column(
            "version", sa.Integer(), nullable=False,
            server_default="1"
        ),
        sa.Column("updated_by", sa.String(length=128), nullable=True),
        *_created_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_user_quota_periods_company", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_user_quota_periods_user", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "user_id", "period_start", "period_end",
            name="uq_user_quota_periods_scope",
        ),
        sa.CheckConstraint(
            "settled_tokens >= 0 AND reserved_tokens >= 0 "
            "AND unknown_tokens >= 0",
            name="ck_user_quota_periods_nonnegative",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_user_quota_periods_company_user",
        "user_quota_periods",
        ["company_id", "user_id", "period_start"],
    )
    op.create_table(
        "quota_reservations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column(
            "quota_period_id", sa.String(length=36), nullable=False
        ),
        sa.Column("run_kind", sa.String(length=32), nullable=False),
        sa.Column(
            "platform_run_id", sa.String(length=36), nullable=False
        ),
        sa.Column(
            "runtime_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column("reserved_tokens", sa.BigInteger(), nullable=False),
        sa.Column("final_tokens", sa.BigInteger(), nullable=True),
        sa.Column(
            "status", sa.String(length=16), nullable=False,
            server_default="reserved"
        ),
        sa.Column(
            "overage", sa.Boolean(), nullable=False,
            server_default=sa.false()
        ),
        sa.Column(
            "reservation_version", sa.Integer(), nullable=False,
            server_default="1"
        ),
        sa.Column(
            "settlement_source", sa.String(length=64), nullable=True
        ),
        sa.Column(
            "resolution_key", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "evidence_summary", sa.String(length=500), nullable=True
        ),
        sa.Column(
            "unknown_reason", sa.String(length=255), nullable=True
        ),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("settled_at", DATETIME, nullable=True),
        *_created_columns(),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_quota_reservations_company", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_quota_reservations_user", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["quota_period_id"], ["user_quota_periods.id"],
            name="fk_quota_reservations_period", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "run_kind", "platform_run_id",
            name="uq_quota_reservations_platform_run",
        ),
        sa.CheckConstraint(
            "status IN ('reserved', 'settled', 'unknown', 'released')",
            name="ck_quota_reservations_status",
        ),
        sa.CheckConstraint(
            "reserved_tokens > 0",
            name="ck_quota_reservations_positive",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_quota_reservations_company_status",
        "quota_reservations",
        ["company_id", "status", "created_at"],
    )
    op.create_table(
        "run_usage",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("user_id", sa.String(length=128), nullable=False),
        sa.Column("run_kind", sa.String(length=32), nullable=False),
        sa.Column(
            "platform_run_id", sa.String(length=36), nullable=False
        ),
        sa.Column(
            "runtime_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column("agent_id", sa.String(length=128), nullable=True),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column(
            "related_task_id", sa.String(length=36), nullable=True
        ),
        sa.Column("cli_id", sa.String(length=64), nullable=False),
        sa.Column(
            "requested_model", sa.String(length=128), nullable=True
        ),
        sa.Column(
            "selected_model", sa.String(length=128), nullable=False
        ),
        sa.Column(
            "reported_model", sa.String(length=128), nullable=True
        ),
        sa.Column("usage_model", sa.String(length=128), nullable=True),
        sa.Column(
            "model_match_status", sa.String(length=32), nullable=False,
            server_default="requested_only"
        ),
        sa.Column(
            "usage_scope", sa.String(length=32), nullable=False,
            server_default="run"
        ),
        sa.Column(
            "usage_mode", sa.String(length=32), nullable=False,
            server_default="final"
        ),
        sa.Column(
            "usage_coverage", sa.String(length=32), nullable=False,
            server_default="complete"
        ),
        sa.Column(
            "metric_version", sa.String(length=32), nullable=False,
            server_default="v1"
        ),
        sa.Column("raw_usage", sa.JSON(), nullable=False),
        sa.Column(
            "normalized_input_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "normalized_output_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "cache_read_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "cache_write_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column("reasoning_tokens", sa.BigInteger(), nullable=True),
        sa.Column("total_tokens", sa.BigInteger(), nullable=True),
        sa.Column(
            "usage_complete", sa.Boolean(), nullable=False,
            server_default=sa.false()
        ),
        sa.Column("source", sa.String(length=128), nullable=True),
        sa.Column(
            "is_mock", sa.Boolean(), nullable=False,
            server_default=sa.false()
        ),
        sa.Column(
            "cli_reported_cost", sa.Numeric(18, 8), nullable=True
        ),
        sa.Column(
            "cli_reported_currency", sa.String(length=8), nullable=True
        ),
        sa.Column(
            "estimated_cost", sa.Numeric(18, 8), nullable=True
        ),
        sa.Column(
            "estimated_currency", sa.String(length=8), nullable=True
        ),
        sa.Column("price_version", sa.String(length=128), nullable=True),
        sa.Column("price_source", sa.String(length=255), nullable=True),
        sa.Column(
            "cost_status", sa.String(length=32), nullable=False,
            server_default="unknown"
        ),
        sa.Column(
            "cost_unknown_reason", sa.String(length=255), nullable=True
        ),
        sa.Column(
            "created_at", DATETIME, server_default=sa.func.now(),
            nullable=False
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_run_usage_company", ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"],
            name="fk_run_usage_user", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "run_kind", "platform_run_id",
            name="uq_run_usage_platform_run",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_index(
        "ix_run_usage_company_created",
        "run_usage",
        ["company_id", "created_at"],
    )
    op.create_index(
        "ix_run_usage_user_created",
        "run_usage",
        ["company_id", "user_id", "created_at"],
    )
    op.create_table(
        "usage_components",
        sa.Column(
            "id", sa.BigInteger(), autoincrement=True, nullable=False
        ),
        sa.Column("run_usage_id", sa.String(length=36), nullable=False),
        sa.Column("component_index", sa.Integer(), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column(
            "component", sa.String(length=64), nullable=False,
            server_default="primary"
        ),
        sa.Column("raw_usage", sa.JSON(), nullable=False),
        sa.Column(
            "normalized_input_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "normalized_output_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "cache_read_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column(
            "cache_write_tokens", sa.BigInteger(), nullable=True
        ),
        sa.Column("total_tokens", sa.BigInteger(), nullable=True),
        sa.Column("est_cost", sa.Numeric(18, 8), nullable=True),
        sa.Column("currency", sa.String(length=8), nullable=True),
        sa.Column("price_version", sa.String(length=128), nullable=True),
        sa.Column("price_source", sa.String(length=255), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["run_usage_id"], ["run_usage.id"],
            name="fk_usage_components_run", ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "run_usage_id", "component_index",
            name="uq_usage_components_run_index",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "usage_baselines",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("cli_id", sa.String(length=64), nullable=False),
        sa.Column("session_ref", sa.String(length=255), nullable=False),
        sa.Column("metric_version", sa.String(length=32), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=True),
        sa.Column("output_tokens", sa.BigInteger(), nullable=True),
        sa.Column("cache_read_tokens", sa.BigInteger(), nullable=True),
        sa.Column("cache_write_tokens", sa.BigInteger(), nullable=True),
        sa.Column("last_run_kind", sa.String(length=32), nullable=True),
        sa.Column(
            "last_platform_run_id", sa.String(length=36), nullable=True
        ),
        sa.Column(
            "status", sa.String(length=16), nullable=False,
            server_default="valid"
        ),
        sa.Column("updated_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_usage_baselines_company", ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "actor_id", "cli_id", "session_ref",
            "metric_version",
            name="uq_usage_baselines_scope",
        ),
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "cost_reconciliations",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("company_id", sa.String(length=36), nullable=False),
        sa.Column("reservation_id", sa.String(length=36), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("tokens", sa.BigInteger(), nullable=True),
        sa.Column(
            "evidence_summary", sa.String(length=500), nullable=False
        ),
        sa.Column(
            "idempotency_key", sa.String(length=128), nullable=False
        ),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("created_at", DATETIME, nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.ForeignKeyConstraint(
            ["company_id"], ["companies.id"],
            name="fk_cost_reconciliations_company",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reservation_id"], ["quota_reservations.id"],
            name="fk_cost_reconciliations_reservation",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint(
            "company_id", "idempotency_key",
            name="uq_cost_reconciliations_idempotency",
        ),
        mysql_charset="utf8mb4",
    )

    bind = op.get_bind()
    company_ids = [
        str(row.id)
        for row in bind.execute(sa.text("SELECT id FROM companies"))
    ]
    sensitive_rules = json.dumps(
        DEFAULT_SENSITIVE_RULES, ensure_ascii=False
    )
    for company_id in company_ids:
        mock_id = str(uuid.uuid4())
        codex_id = str(uuid.uuid4())
        bind.execute(
            sa.text(
                "INSERT INTO company_cost_settings "
                "(company_id, timezone, unlimited_monthly_tokens, "
                "monthly_token_limit, reserve_chat_tokens, "
                "reserve_task_tokens, reserve_inbox_analysis_tokens, "
                "reserve_inbox_advancement_tokens, version, "
                "created_at, updated_at) VALUES "
                "(:company_id, 'Asia/Shanghai', 1, NULL, 4000, 20000, "
                "4000, 4000, 1, UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
            ),
            {"company_id": company_id},
        )
        bind.execute(
            sa.text(
                "INSERT INTO sensitive_input_policies "
                "(company_id, rule_version, rules, created_at, updated_at) "
                "VALUES (:company_id, 'sensitive-v1', :rules, "
                "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
            ),
            {"company_id": company_id, "rules": sensitive_rules},
        )
        task_types = json.dumps(list(TASK_TYPES))
        bind.execute(
            sa.text(
                "INSERT INTO model_candidates "
                "(id, company_id, cli_id, model_id, enabled, tier, "
                "supported_task_types, supported_data_scopes, "
                "supported_environments, admin_order, "
                "supports_model_selection, revision, created_by, "
                "updated_by, created_at, updated_at) VALUES "
                "(:id, :company_id, 'mock', 'mock-standard', 1, "
                "'standard', :task_types, '[]', '[]', 100, 1, 1, "
                "'system:migration', 'system:migration', "
                "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
            ),
            {
                "id": mock_id,
                "company_id": company_id,
                "task_types": task_types,
            },
        )
        bind.execute(
            sa.text(
                "INSERT INTO model_candidates "
                "(id, company_id, cli_id, model_id, enabled, tier, "
                "supported_task_types, supported_data_scopes, "
                "supported_environments, admin_order, "
                "supports_model_selection, revision, created_by, "
                "updated_by, created_at, updated_at) VALUES "
                "(:id, :company_id, 'codex', 'codex-default', 0, "
                "'high', :task_types, '[]', '[]', 200, 1, 1, "
                "'system:migration', 'system:migration', "
                "UTC_TIMESTAMP(6), UTC_TIMESTAMP(6))"
            ),
            {
                "id": codex_id,
                "company_id": company_id,
                "task_types": task_types,
            },
        )
        for task_type in TASK_TYPES:
            bind.execute(
                sa.text(
                    "INSERT INTO routing_rules "
                    "(id, company_id, task_type, default_tier, "
                    "allowed_tiers, default_chat_candidate_id, "
                    "allow_user_model_selection, rule_version, "
                    "updated_by, created_at, updated_at) VALUES "
                    "(:id, :company_id, :task_type, 'standard', "
                    ":allowed_tiers, :default_candidate, 0, 1, "
                    "'system:migration', UTC_TIMESTAMP(6), "
                    "UTC_TIMESTAMP(6))"
                ),
                {
                    "id": str(uuid.uuid4()),
                    "company_id": company_id,
                    "task_type": task_type,
                    "allowed_tiers": json.dumps(
                        ["standard", "high"]
                    ),
                    "default_candidate": (
                        mock_id if task_type == "chat" else None
                    ),
                },
            )


def downgrade() -> None:
    op.drop_table("cost_reconciliations")
    op.drop_table("usage_baselines")
    op.drop_table("usage_components")
    op.drop_index(
        "ix_run_usage_user_created", table_name="run_usage"
    )
    op.drop_index(
        "ix_run_usage_company_created", table_name="run_usage"
    )
    op.drop_table("run_usage")
    op.drop_index(
        "ix_quota_reservations_company_status",
        table_name="quota_reservations",
    )
    op.drop_table("quota_reservations")
    op.drop_index(
        "ix_user_quota_periods_company_user",
        table_name="user_quota_periods",
    )
    op.drop_table("user_quota_periods")
    op.drop_table("routing_decisions")
    op.drop_table("routing_rules")
    op.drop_index(
        "ix_model_price_versions_candidate_effective",
        table_name="model_price_versions",
    )
    op.drop_table("model_price_versions")
    op.drop_index(
        "ix_model_candidates_company_enabled_order",
        table_name="model_candidates",
    )
    op.drop_table("model_candidates")
    op.drop_table("sensitive_input_policies")
    op.drop_table("company_cost_settings")
    op.drop_column("inbox_events", "blocked_reason")
    op.drop_index(
        "ix_security_audit_company_action_created",
        table_name="security_audit_events",
    )
    op.drop_column("security_audit_events", "request_id")
