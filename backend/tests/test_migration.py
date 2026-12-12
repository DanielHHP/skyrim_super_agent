import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

from sqlalchemy import create_engine, text

from app.core.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]


def run_alembic(*args: str) -> subprocess.CompletedProcess[str]:
    settings = Settings()
    env = {
        **os.environ,
        "DB_NAME": settings.db_name,
        "DB_HOST": os.environ.get("DB_HOST", "127.0.0.1"),
        "DB_PORT": os.environ.get("DB_PORT", "3307"),
    }
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(BACKEND_DIR / "alembic.ini"),
            *args,
        ],
        cwd="/tmp",
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_empty_database_upgrade_and_idempotent_rerun():
    engine = create_engine(Settings().database_url())
    with engine.begin() as connection:
        connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        tables = [
            row[0]
            for row in connection.execute(text("SHOW TABLES"))
        ]
        for table in tables:
            connection.execute(text(f"DROP TABLE IF EXISTS `{table}`"))
        connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))

    first = run_alembic("upgrade", "head")
    assert first.returncode == 0, first.stderr

    with engine.connect() as connection:
        columns = [
            row[0]
            for row in connection.execute(
                text("SHOW COLUMNS FROM system_metadata")
            )
        ]
        assert columns == ["id", "key", "value", "created_at"]

        key_indexes = connection.execute(
            text(
                "SHOW INDEX FROM system_metadata "
                "WHERE Column_name = 'key'"
            )
        ).all()
        assert key_indexes
        assert all(row[1] == 0 for row in key_indexes)
        chat_tables = {
            row[0]
            for row in connection.execute(text("SHOW TABLES"))
        }
        assert {
            "chat_sessions",
            "chat_messages",
            "chat_runs",
            "chat_cli_sessions",
            "chat_usage",
            "tasks",
            "task_runs",
            "task_events",
            "task_usage",
            "task_artifacts",
            "automations",
            "automation_runs",
            "task_drafts",
            "mcp_grants",
            "mcp_audit_events",
            "skills",
            "connectors",
            "connector_credentials",
            "connector_tests",
            "connector_tool_invocations",
            "agents",
            "agent_skills",
            "agent_drafts",
            "task_human_requests",
            "inbox_sources",
            "inbox_events",
            "inbox_batches",
            "inbox_batch_events",
            "inbox_runs",
            "inbox_run_events",
            "inbox_proposals",
            "inbox_actions",
            "inbox_work_items",
            "inbox_tracking",
            "inbox_daily_budgets",
            "companies",
            "users",
            "auth_sessions",
            "agent_members",
            "agent_invites",
            "projects",
            "project_invites",
            "project_members",
            "project_items",
            "project_briefs",
            "project_memories",
            "project_repos",
            "project_files",
            "workspace_refs",
            "cli_state_bindings",
            "security_audit_events",
        }.issubset(chat_tables)
        message_columns = {
            row[0]: row[1]
            for row in connection.execute(
                text("SHOW COLUMNS FROM chat_messages")
            )
        }
        assert message_columns["created_at"].startswith("datetime(6)")
        assert message_columns["content"] == "mediumtext"
        task_columns = {
            row[0]
            for row in connection.execute(
                text("SHOW COLUMNS FROM tasks")
            )
        }
        assert "assignee_agent_id" in task_columns
        assert {
            "version",
            "current_request_id",
            "source_proposal_id",
            "company_id",
            "actor_identity",
            "project_id",
        } <= task_columns
        assert connection.execute(
            text(
                "SELECT COUNT(*) FROM agents "
                "WHERE company_id IS NULL"
            )
        ).scalar_one() == 0
        assert connection.execute(
            text("SELECT COUNT(*) FROM users")
        ).scalar_one() >= 1
        task_draft_columns = {
            row[0]: row[1]
            for row in connection.execute(
                text("SHOW COLUMNS FROM task_drafts")
            )
        }
        assert {"source_kind", "source_proposal_id"} <= set(
            task_draft_columns
        )
        assert task_draft_columns["session_id"].startswith("varchar")
        assert task_draft_columns["source_chat_run_id"].startswith(
            "varchar"
        )
        inbox_run_columns = {
            row[0]
            for row in connection.execute(
                text("SHOW COLUMNS FROM inbox_runs")
            )
        }
        assert {
            "agent_id",
            "agent_revision",
            "agent_execution_config_ref",
            "agent_snapshot",
        }.issubset(inbox_run_columns)
        assert connection.execute(
            text(
                "SELECT COUNT(*) FROM agents WHERE kind = 'super' "
                "AND status = 'active'"
            )
        ).scalar_one() == 1
        assert connection.execute(
            text(
                "SELECT current_session_id FROM agents "
                "WHERE kind = 'super' AND status = 'active' LIMIT 1"
            )
        ).scalar_one()

    second = run_alembic("upgrade", "head")
    assert second.returncode == 0, second.stderr
    assert "Running upgrade" not in second.stderr
    with engine.connect() as connection:
        assert connection.execute(
            text(
                "SELECT COUNT(*) FROM agents WHERE kind = 'super' "
                "AND status = 'active'"
            )
        ).scalar_one() == 1

    downgraded = run_alembic("downgrade", "0001")
    assert downgraded.returncode == 0, downgraded.stderr
    with engine.connect() as connection:
        tables_after_downgrade = {
            row[0]
            for row in connection.execute(text("SHOW TABLES"))
        }
        assert "chat_sessions" not in tables_after_downgrade
        assert "tasks" not in tables_after_downgrade
        assert "automations" not in tables_after_downgrade
        assert "task_drafts" not in tables_after_downgrade
        assert "skills" not in tables_after_downgrade
        assert "connectors" not in tables_after_downgrade
        assert "agents" not in tables_after_downgrade
        assert "agent_drafts" not in tables_after_downgrade
        assert "inbox_events" not in tables_after_downgrade
        assert "task_human_requests" not in tables_after_downgrade
        assert "system_metadata" in tables_after_downgrade

    upgraded_again = run_alembic("upgrade", "head")
    assert upgraded_again.returncode == 0, upgraded_again.stderr
    engine.dispose()


def test_unify_existing_inbox_task_candidate_draft():
    engine = create_engine(Settings().database_url())
    with engine.begin() as connection:
        connection.execute(text("SET FOREIGN_KEY_CHECKS=0"))
        tables = [
            row[0]
            for row in connection.execute(text("SHOW TABLES"))
        ]
        for table in tables:
            connection.execute(text(f"DROP TABLE IF EXISTS `{table}`"))
        connection.execute(text("SET FOREIGN_KEY_CHECKS=1"))

    to_inbox = run_alembic("upgrade", "0008")
    assert to_inbox.returncode == 0, to_inbox.stderr
    owner = f"migration-{uuid.uuid4()}"
    source_id = str(uuid.uuid4())
    batch_id = str(uuid.uuid4())
    proposal_id = str(uuid.uuid4())
    now = "2026-12-08 00:00:00.000000"
    payload = {
        "title": "迁移中的任务草案",
        "goal": "验证已有 Inbox 候选回填",
        "acceptance_criteria": "升级后仍可确认",
    }
    config = {
        "assignee_agent_id": None,
        "assignee_snapshot": {"name": "迁移执行者"},
        "input_template_id": "member-feature-code",
        "config_version": "migration",
    }
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                INSERT INTO inbox_sources (
                    id, owner_identity, source_key, source_type,
                    enabled, fixture_version, created_at, updated_at
                ) VALUES (
                    :id, :owner, 'migration', 'mock',
                    1, 'v1', :now, :now
                )
                """
            ),
            {"id": source_id, "owner": owner, "now": now},
        )
        connection.execute(
            text(
                """
                INSERT INTO inbox_batches (
                    id, owner_identity, source_instance_id, priority,
                    thread_id, status, active_attempt, attempt_count,
                    next_retry_at, input_cutoff, processor_version,
                    input_bytes, summary, started_at, finished_at,
                    error_code, error_message, created_at, updated_at
                ) VALUES (
                    :id, :owner, :source_id, 'P1',
                    NULL, 'processing', 1, 1,
                    NULL, :now, 'v1',
                    0, NULL, :now, NULL,
                    NULL, NULL, :now, :now
                )
                """
            ),
            {
                "id": batch_id,
                "owner": owner,
                "source_id": source_id,
                "now": now,
            },
        )
        connection.execute(
            text(
                """
                INSERT INTO inbox_proposals (
                    id, owner_identity, batch_id, proposal_key,
                    disposition, source_refs, payload, explanation,
                    draft_status, draft_expires_at, draft_config,
                    task_id, confirmed_at, consumed_at, cancelled_at,
                    created_at, updated_at
                ) VALUES (
                    :id, :owner, :batch_id, 'p1',
                    'task_candidate', :refs, :payload, '迁移候选',
                    'pending', :expires, :config,
                    NULL, NULL, NULL, NULL,
                    :now, :now
                )
                """
            ),
            {
                "id": proposal_id,
                "owner": owner,
                "batch_id": batch_id,
                "refs": json.dumps([]),
                "payload": json.dumps(payload, ensure_ascii=False),
                "config": json.dumps(config, ensure_ascii=False),
                "expires": "2026-12-08 00:30:00.000000",
                "now": now,
            },
        )

    upgraded = run_alembic("upgrade", "head")
    assert upgraded.returncode == 0, upgraded.stderr
    with engine.connect() as connection:
        draft = dict(connection.execute(
            text(
                """
                SELECT source_kind, source_proposal_id, title, goal,
                       input_template_id, assignee_name, status
                FROM task_drafts
                WHERE owner_identity = :owner
                """
            ),
            {"owner": owner},
        ).mappings().one())
        assert draft == {
            "source_kind": "inbox",
            "source_proposal_id": proposal_id,
            "title": payload["title"],
            "goal": payload["goal"],
            "input_template_id": "member-feature-code",
            "assignee_name": "迁移执行者",
            "status": "pending",
        }

    downgraded = run_alembic("downgrade", "0008")
    assert downgraded.returncode == 0, downgraded.stderr
    with engine.connect() as connection:
        assert connection.execute(
            text(
                "SELECT COUNT(*) FROM inbox_proposals "
                "WHERE id = :id"
            ),
            {"id": proposal_id},
        ).scalar_one() == 1
        columns = {
            row[0]
            for row in connection.execute(
                text("SHOW COLUMNS FROM task_drafts")
            )
        }
        assert "source_kind" not in columns
    restored = run_alembic("upgrade", "head")
    assert restored.returncode == 0, restored.stderr
    engine.dispose()
