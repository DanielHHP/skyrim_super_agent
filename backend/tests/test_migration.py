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
        connection.execute(text("DROP TABLE IF EXISTS system_metadata"))
        connection.execute(text("DROP TABLE IF EXISTS alembic_version"))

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

    second = run_alembic("upgrade", "head")
    assert second.returncode == 0, second.stderr
    assert "Running upgrade" not in second.stderr
    engine.dispose()
