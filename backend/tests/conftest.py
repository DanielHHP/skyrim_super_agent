import os
import socket
import threading
import time
import uuid
import base64
import hashlib
from datetime import datetime, timezone

import pytest
import uvicorn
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
os.environ.setdefault("AUTH_REQUIRE_ORIGIN", "false")
os.environ.setdefault("AUTH_REQUIRE_CSRF", "false")
os.environ.setdefault("AUTH_BOOTSTRAP_COMPANY_SLUG", "legacy-company")
os.environ.setdefault(
    "AUTH_BOOTSTRAP_COMPANY_NAME", "SuperAgent Test Company"
)
os.environ.setdefault("AUTH_BOOTSTRAP_USERNAME", "local-dev-user")
os.environ.setdefault(
    "AUTH_BOOTSTRAP_PASSWORD", "local-test-password-14"
)
os.environ.setdefault("AGENT_MAX_PER_OWNER", "500")
os.environ.setdefault(
    "CONNECTOR_CREDENTIAL_KEY",
    base64.urlsafe_b64encode(
        b"connector-test-key-32-bytes-0001"
    ).decode("ascii"),
)
TEST_AUTH_PASSWORD = "local-test-password-14"
TEST_COMPANY_SLUG = "legacy-company"


def _login_client(
    test_client: TestClient,
    *,
    identity: str = "local-dev-user",
    organization: str = TEST_COMPANY_SLUG,
) -> None:
    response = test_client.post(
        "/api/v1/auth/login",
        json={
            "organization": organization,
            "username": identity,
            "password": TEST_AUTH_PASSWORD,
        },
    )
    assert response.status_code == 200, response.text


def reset_caches() -> None:
    get_session_factory.cache_clear()
    get_engine.cache_clear()
    get_settings.cache_clear()


class _ForwardMCP:
    def __init__(self, target: object) -> None:
        self.target = target

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            scope = {
                **scope,
                "path": "/",
                "raw_path": b"/",
                "root_path": "",
            }
        await self.target(scope, receive, send)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def client(monkeypatch):
    from app.main import create_app

    port = _free_port()
    monkeypatch.setenv(
        "MCP_SERVER_URL", f"http://127.0.0.1:{port}/mcp"
    )
    monkeypatch.setenv("CONNECTOR_ALLOW_LOOPBACK_HTTP", "true")
    monkeypatch.setenv("CONNECTOR_TEST_ALLOWED_HOSTS", "127.0.0.1")
    monkeypatch.setenv("INBOX_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("AUTH_REQUIRE_ORIGIN", "false")
    monkeypatch.setenv("AUTH_REQUIRE_CSRF", "false")
    monkeypatch.setenv(
        "AUTH_BOOTSTRAP_COMPANY_SLUG", TEST_COMPANY_SLUG
    )
    monkeypatch.setenv(
        "AUTH_BOOTSTRAP_COMPANY_NAME", "SuperAgent Test Company"
    )
    monkeypatch.setenv("AUTH_BOOTSTRAP_USERNAME", "local-dev-user")
    monkeypatch.setenv(
        "AUTH_BOOTSTRAP_PASSWORD", TEST_AUTH_PASSWORD
    )
    reset_caches()
    with TestClient(
        create_app(),
        raise_server_exceptions=False,
    ) as test_client:
        _login_client(test_client)
        server = uvicorn.Server(
            uvicorn.Config(
                _ForwardMCP(test_client.app.state.mcp_http_app),
                host="127.0.0.1",
                port=port,
                lifespan="off",
                log_level="critical",
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.02)
        if not server.started:
            server.should_exit = True
            raise RuntimeError("test MCP endpoint did not start")
        test_client.app.state.mcp_test_port = port
        try:
            yield test_client
        finally:
            server.should_exit = True
            thread.join(timeout=5)
    try:
        get_engine().dispose()
    finally:
        reset_caches()


@pytest.fixture
def external_mcp_server():
    from app.connectors.test_server import create_test_server

    token = "connector-test-token"
    servers: list[tuple[uvicorn.Server, threading.Thread, int]] = []

    def start(expected_token: str | None) -> int:
        port = _free_port()
        server_app, _mcp_server = create_test_server(
            expected_token=expected_token
        )
        server = uvicorn.Server(
            uvicorn.Config(
                server_app,
                host="127.0.0.1",
                port=port,
                lifespan="on",
                log_level="critical",
            )
        )
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.02)
        if not server.started:
            server.should_exit = True
            raise RuntimeError("external MCP test server did not start")
        servers.append((server, thread, port))
        return port

    auth_port = start(token)
    no_auth_port = start(None)
    try:
        yield {
            "url": f"http://127.0.0.1:{auth_port}/mcp",
            "no_auth_url": f"http://127.0.0.1:{no_auth_port}/mcp",
            "redirect_url": f"http://127.0.0.1:{no_auth_port}/redirect",
            "slow_url": f"http://127.0.0.1:{no_auth_port}/slow",
            "token": token,
        }
    finally:
        for server, _thread, _port in servers:
            server.should_exit = True
        for _server, thread, _port in servers:
            thread.join(timeout=5)


@pytest.fixture
def automation_client(monkeypatch):
    from app.main import create_app

    identity = f"automation-test-{uuid.uuid4()}"
    company_slug = f"automation-company-{uuid.uuid4().hex[:10]}"
    monkeypatch.setenv("AUTOMATION_SCHEDULER_ENABLED", "false")
    monkeypatch.setenv("TASK_IDENTITY", identity)
    monkeypatch.setenv("CHAT_IDENTITY", identity)
    monkeypatch.setenv("CONNECTOR_IDENTITY", identity)
    monkeypatch.setenv("CONNECTOR_ADMIN_IDENTITY", identity)
    monkeypatch.setenv("INBOX_IDENTITY", identity)
    monkeypatch.setenv("AUTH_REQUIRE_ORIGIN", "false")
    monkeypatch.setenv("AUTH_REQUIRE_CSRF", "false")
    monkeypatch.setenv(
        "AUTH_BOOTSTRAP_COMPANY_SLUG", company_slug
    )
    monkeypatch.setenv(
        "AUTH_BOOTSTRAP_COMPANY_NAME", "SuperAgent Test Company"
    )
    monkeypatch.setenv("AUTH_BOOTSTRAP_USERNAME", identity)
    monkeypatch.setenv(
        "AUTH_BOOTSTRAP_PASSWORD", TEST_AUTH_PASSWORD
    )
    reset_caches()
    with TestClient(
        create_app(),
        raise_server_exceptions=False,
    ) as test_client:
        _login_client(
            test_client,
            identity=identity,
            organization=company_slug,
        )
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
