import os
import subprocess
import sys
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
        assert {"version", "current_request_id", "source_proposal_id"} <= task_columns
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
