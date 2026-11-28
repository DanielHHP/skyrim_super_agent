import os

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.logging import setup_logging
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
