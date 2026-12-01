import os
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
from app.db.models import (
    AutomationRecord,
    AutomationRunRecord,
    TaskArtifactRecord,
    TaskEventRecord,
    TaskRecord,
    TaskRunRecord,
    TaskUsageRecord,
)
from app.db.session import get_engine, get_session_factory

# Must be set before the application creates its cached runtime settings.
os.environ["DB_NAME"] = Settings().test_db_name


def reset_caches() -> None:
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    get_settings.cache_clear()


@pytest.fixture
def client():
    from app.main import create_app

    reset_caches()
    with TestClient(
        create_app(),
        raise_server_exceptions=False,
    ) as test_client:
        yield test_client
    try:
        get_engine().dispose()
    finally:
        reset_caches()


@pytest.fixture
def automation_client(monkeypatch):
    from app.main import create_app

    monkeypatch.setenv("AUTOMATION_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("TASK_IDENTITY", f"automation-test-{uuid.uuid4()}")
    reset_caches()
    with TestClient(
        create_app(),
        raise_server_exceptions=False,
    ) as test_client:
        service = test_client.app.state.automation_service
        identity = service.identity
        service.clock = lambda: datetime(
            2026, 1, 5, 0, 0, tzinfo=timezone.utc
        )
        test_client.app.state.task_service._claim_next_sync = lambda: None
        yield test_client
        with get_session_factory().begin() as database:
            automation_ids = list(
                database.scalars(
                    select(AutomationRecord.id).where(
                        AutomationRecord.owner_identity == identity
                    )
                )
            )
            task_ids = list(
                database.scalars(
                    select(TaskRecord.id).where(
                        TaskRecord.owner_identity == identity
                    )
                )
            )
            if automation_ids:
                database.execute(
                    delete(AutomationRunRecord).where(
                        AutomationRunRecord.automation_id.in_(
                            automation_ids
                        )
                    )
                )
                database.execute(
                    delete(AutomationRecord).where(
                        AutomationRecord.owner_identity == identity
                    )
                )
            if task_ids:
                run_ids = list(
                    database.scalars(
                        select(TaskRunRecord.id).where(
                            TaskRunRecord.task_id.in_(task_ids)
                        )
                    )
                )
                if run_ids:
                    database.execute(
                        delete(TaskArtifactRecord).where(
                            TaskArtifactRecord.task_run_id.in_(run_ids)
                        )
                    )
                    database.execute(
                        delete(TaskEventRecord).where(
                            TaskEventRecord.task_run_id.in_(run_ids)
                        )
                    )
                    database.execute(
                        delete(TaskUsageRecord).where(
                            TaskUsageRecord.task_run_id.in_(run_ids)
                        )
                    )
                    database.execute(
                        delete(TaskRunRecord).where(
                            TaskRunRecord.id.in_(run_ids)
                        )
                    )
                database.execute(
                    delete(TaskRecord).where(
                        TaskRecord.owner_identity == identity
                    )
                )
    try:
        get_engine().dispose()
    finally:
        reset_caches()


@pytest.fixture
def db_down(monkeypatch):
    monkeypatch.setenv("DB_HOST", "127.0.0.1")
    monkeypatch.setenv("DB_PORT", "1")
    reset_caches()
    yield
    reset_caches()


@pytest.fixture
def stdout_logs(capsys):
    settings = get_settings()
    setup_logging(settings.log_level, settings.service_name)
    return capsys
