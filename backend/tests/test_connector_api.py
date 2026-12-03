from __future__ import annotations

import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from app.connectors.address_policy import ConnectorAddressPolicy
from app.connectors.crypto import ConnectorCredentialCipher
from app.connectors.errors import ConnectorServiceError
from app.db.models import (
    ChatRunRecord,
    ConnectorCredentialRecord,
    ConnectorToolInvocationRecord,
)
from app.runtime.adapters import CodexAgentAdapter
from app.runtime.config import RuntimeConfig
from app.runtime.models import ExternalMcpServerConfig, RunRequest
from test_chat_api import parse_sse


def create_connector(
    client,
    *,
    endpoint: str,
    auth_method: str,
    name: str | None = None,
    allowed_tools: list[str] | None = None,
):
    response = client.post(
        "/api/v1/connectors",
        json={
            "name": name or f"Connector {uuid.uuid4()}",
            "description": "Connector protocol test",
            "endpoint": endpoint,
            "auth_method": auth_method,
            "allowed_tools": allowed_tools or [],
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def enable_and_test(client, connector_id: str):
    enabled = client.post(f"/api/v1/connectors/{connector_id}/enable")
    assert enabled.status_code == 200, enabled.text
    tested = client.post(f"/api/v1/connectors/{connector_id}/test")
    assert tested.status_code == 200, tested.text
    return tested.json()["data"]


def test_connector_crud_credentials_discovery_and_versions(
    client, external_mcp_server
):
    connector = create_connector(
        client,
        endpoint=external_mcp_server["url"],
        auth_method="personal_token",
    )
    connector_id = connector["connector_id"]
    assert connector["enabled"] is False
    assert connector["test_status"] == "disabled"
    assert connector["authorized"] is False

    disabled_test = client.post(
        f"/api/v1/connectors/{connector_id}/test"
    )
    assert disabled_test.status_code == 409
    assert disabled_test.json()["code"] == "CONNECTOR_DISABLED"

    token = external_mcp_server["token"]
    saved = client.put(
        f"/api/v1/connectors/{connector_id}/credential",
        json={"token": token},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["data"]["authorized"] is True
    assert (
        saved.json()["data"]["credential_state"]
        == "configured_unverified"
    )
    assert token not in saved.text

    service = client.app.state.connector_service
    with service.session_factory() as database:
        stored = database.scalar(
            select(ConnectorCredentialRecord).where(
                ConnectorCredentialRecord.connector_id == connector_id
            )
        )
        assert stored is not None
        assert stored.secret_cipher
        assert token not in stored.secret_cipher
        assert (
            service.cipher.decrypt(
                stored.secret_cipher, stored.key_version
            )
            == token
        )
        first_credential_version = stored.credential_version

    tested = enable_and_test(client, connector_id)
    assert tested["test_status"] == "available"
    assert {tool["name"] for tool in tested["discovered_tools"]} == {
        "search_documents",
        "read_document",
    }
    assert tested["usable_tool_count"] == 0
    assert tested["server_name"] == "superagent-connector-test"
    assert tested["protocol_version"]

    allowed = client.put(
        f"/api/v1/connectors/{connector_id}",
        json={
            "name": tested["name"],
            "description": tested["description"],
            "endpoint": tested["endpoint"],
            "auth_method": "personal_token",
            "allowed_tools": ["search_documents", "read_document"],
        },
    )
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["data"]["test_status"] == "stale"
    retested = client.post(
        f"/api/v1/connectors/{connector_id}/test"
    ).json()["data"]
    assert retested["usable_tool_count"] == 2

    revoked = client.delete(
        f"/api/v1/connectors/{connector_id}/credential"
    )
    assert revoked.status_code == 200
    assert revoked.json()["data"]["authorized"] is False
    assert revoked.json()["data"]["credential_state"] == "revoked"
    assert revoked.json()["data"]["test_status"] == "stale"
    with service.session_factory() as database:
        stored = database.scalar(
            select(ConnectorCredentialRecord).where(
                ConnectorCredentialRecord.connector_id == connector_id
            )
        )
        assert stored is not None
        assert stored.secret_cipher is None
        assert stored.credential_version > first_credential_version

    client.put(
        f"/api/v1/connectors/{connector_id}/credential",
        json={"token": token},
    )
    changed = client.put(
        f"/api/v1/connectors/{connector_id}",
        json={
            "name": retested["name"],
            "description": retested["description"],
            "endpoint": external_mcp_server["no_auth_url"],
            "auth_method": "none",
            "allowed_tools": ["search_documents"],
        },
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["data"]["authorized"] is True
    assert changed.json()["data"]["credential_state"] == "not_required"

    removed = client.delete(f"/api/v1/connectors/{connector_id}")
    assert removed.status_code == 200
    assert removed.json()["data"]["deleted"] is True
    listed = client.get("/api/v1/connectors").json()["data"]["connectors"]
    assert connector_id not in {
        item["connector_id"] for item in listed
    }

    builtin = client.get("/api/v1/connectors/superagent")
    assert builtin.status_code == 200
    assert builtin.json()["data"]["is_builtin"] is True
    reserved = client.delete("/api/v1/connectors/superagent")
    assert reserved.status_code == 403
    assert reserved.json()["code"] == "CONNECTOR_RESERVED"


def test_no_auth_invalid_token_and_identity_scoped_authorization(
    client, external_mcp_server
):
    public = create_connector(
        client,
        endpoint=external_mcp_server["no_auth_url"],
        auth_method="none",
        allowed_tools=["search_documents"],
    )
    public_result = enable_and_test(
        client, public["connector_id"]
    )
    assert public_result["test_status"] == "available"
    assert public_result["authorized"] is True
    assert public_result["credential_state"] == "not_required"

    redirect = create_connector(
        client,
        endpoint=external_mcp_server["redirect_url"],
        auth_method="none",
    )
    redirect_result = enable_and_test(
        client, redirect["connector_id"]
    )
    assert redirect_result["test_status"] == "unreachable"
    assert redirect_result["test_error_category"] == "redirect_denied"

    slow = create_connector(
        client,
        endpoint=external_mcp_server["slow_url"],
        auth_method="none",
    )
    service = client.app.state.connector_service
    original_timeout = service.discovery._read_timeout
    service.discovery._read_timeout = 0.1
    try:
        slow_result = enable_and_test(client, slow["connector_id"])
    finally:
        service.discovery._read_timeout = original_timeout
    assert slow_result["test_status"] == "unreachable"
    assert slow_result["test_error_category"] == "timeout_or_unreachable"

    protected = create_connector(
        client,
        endpoint=external_mcp_server["url"],
        auth_method="personal_token",
        allowed_tools=["search_documents"],
    )
    invalid = client.put(
        f"/api/v1/connectors/{protected['connector_id']}/credential",
        json={"token": "wrong-token"},
    )
    assert invalid.status_code == 200
    failed = enable_and_test(client, protected["connector_id"])
    assert failed["test_status"] == "authorization_required"
    assert failed["test_error_category"] == "remote_unauthorized"
    assert failed["usable_tool_count"] == 0

    other_identity = f"other-{uuid.uuid4()}"
    client.put(
        f"/api/v1/connectors/{protected['connector_id']}/credential",
        json={"token": external_mcp_server["token"]},
    )
    service._save_credential_sync(
        protected["connector_id"],
        other_identity,
        service.cipher.encrypt("other-secret-token"),
        service.cipher.key_version,
    )
    listed = client.get("/api/v1/connectors").json()["data"]["connectors"]
    protected_summary = next(
        item
        for item in listed
        if item["connector_id"] == protected["connector_id"]
    )
    assert protected_summary["authorized"] is True
    assert protected_summary["discovered_tools"] == []
    assert other_identity not in str(listed)

    # The API never accepts an owner. A different internal actor has no
    # credential for the same connector.
    with service.session_factory() as database:
        credentials = list(
            database.scalars(
                select(ConnectorCredentialRecord).where(
                    ConnectorCredentialRecord.connector_id
                    == protected["connector_id"]
                )
            )
        )
        assert {
            credential.owner_identity for credential in credentials
        } == {
            service.identity,
            other_identity,
        }
        credential = next(
            item
            for item in credentials
            if item.owner_identity == service.identity
        )
        assert credential.owner_identity == service.identity


def test_address_policy_rejects_private_metadata_and_plain_http():
    policy = ConnectorAddressPolicy(
        allowed_hosts="",
        test_allowed_hosts="",
        allow_loopback_http=False,
    )
    for endpoint in (
        "https://127.0.0.1/mcp",
        "https://10.0.0.1/mcp",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/mcp",
        "https://[fe80::1]/mcp",
        "http://example.com/mcp",
    ):
        try:
            policy.resolve(endpoint)
        except ConnectorServiceError:
            pass
        else:
            raise AssertionError(f"unsafe endpoint accepted: {endpoint}")

    test_policy = ConnectorAddressPolicy(
        allowed_hosts="",
        test_allowed_hosts="127.0.0.1:8765",
        allow_loopback_http=True,
    )
    target = test_policy.resolve("http://127.0.0.1:8765/mcp")
    assert target.ip_address == "127.0.0.1"

    metadata_policy = ConnectorAddressPolicy(
        allowed_hosts="169.254.169.254",
        test_allowed_hosts="",
        allow_loopback_http=False,
    )
    with pytest.raises(ConnectorServiceError) as caught:
        metadata_policy.resolve("https://169.254.169.254/latest/meta-data")
    assert caught.value.code == "ENDPOINT_METADATA_DENIED"


def test_credential_encryption_never_falls_back_to_plaintext():
    unavailable = ConnectorCredentialCipher("", "v1")
    try:
        unavailable.encrypt("secret")
    except ConnectorServiceError as exc:
        assert exc.code == "CONNECTOR_CREDENTIAL_KEY_UNAVAILABLE"
    else:
        raise AssertionError("missing encryption key was accepted")

    from cryptography.fernet import Fernet

    first = ConnectorCredentialCipher(
        Fernet.generate_key().decode("ascii"), "v1"
    )
    first_ciphertext = first.encrypt("secret-token")
    assert "secret-token" not in first_ciphertext
    assert first.decrypt(first_ciphertext, "v1") == "secret-token"

    second = ConnectorCredentialCipher(
        Fernet.generate_key().decode("ascii"), "v1"
    )
    try:
        second.decrypt(first_ciphertext, "v1")
    except ConnectorServiceError as exc:
        assert exc.code == "CONNECTOR_CREDENTIAL_DECRYPT_FAILED"
    else:
        raise AssertionError("credential was readable with another key")


def test_required_missing_task_connector_is_preserved_and_fails_closed(
    client,
):
    service = client.app.state.connector_service
    missing_id = str(uuid.uuid4())
    service.task_allowlist = (missing_id,)
    service.task_required = (missing_id,)
    with service.session_factory() as database:
        snapshots = service.task_snapshots_sync(database)
        assert snapshots == [
            {
                "connector_id": missing_id,
                "name": "Unavailable",
                "endpoint": None,
                "auth_method": None,
                "config_revision": 0,
                "credential_version": None,
                "allowed_tools": [],
                "required": True,
            }
        ]
        with pytest.raises(ConnectorServiceError) as caught:
            service.prepare_task_sync(database, snapshots)
        assert caught.value.code == "CONNECTOR_UNAVAILABLE"


def test_codex_external_mcp_uses_hard_tool_filter_and_env_token(
    tmp_path: Path,
):
    adapter = CodexAgentAdapter(
        RuntimeConfig.from_settings(
            client_settings_for_codex(tmp_path)
        )
    )
    secret = "connector-secret-value"
    request = RunRequest(
        goal="read sample documents",
        workspace=tmp_path,
        adapter="codex",
        external_mcp_servers=(
            ExternalMcpServerConfig(
                connector_id="connector-id",
                display_name="Documents",
                server_name="connector_abc123",
                url="https://mcp.example.com/mcp",
                token=secret,
                allowed_tools=("search_documents", "read_document"),
            ),
        ),
    )
    launch = adapter.build_launch(request, "run-1", "local")
    args = "\n".join(launch.args)
    assert "enabled_tools" in args
    assert "search_documents" in args
    assert "read_document" in args
    assert secret not in args
    token_var = "SUPERAGENT_CONNECTOR_TOKEN_CONNECTOR_ABC123"
    assert launch.environment[token_var] == secret


def client_settings_for_codex(tmp_path: Path):
    from app.core.config import Settings

    return Settings(
        runtime_allowed_workspace_roots=str(tmp_path),
        connector_credential_key="",
    )


def test_chat_runs_external_connector_through_real_mcp_protocol(
    client, external_mcp_server
):
    connector = create_connector(
        client,
        endpoint=external_mcp_server["url"],
        auth_method="personal_token",
        allowed_tools=["search_documents", "read_document"],
    )
    connector_id = connector["connector_id"]
    client.put(
        f"/api/v1/connectors/{connector_id}/credential",
        json={"token": external_mcp_server["token"]},
    )
    tested = enable_and_test(client, connector_id)
    assert tested["usable_tool_count"] == 2

    connector_service = client.app.state.connector_service
    connector_service.chat_allowlist = (connector_id,)
    connector_service.chat_required = (connector_id,)

    created = client.post("/api/v1/chat/sessions", json={})
    session_id = created.json()["data"]["session_id"]
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "读取会员样例资料并总结"},
    )
    assert sent.status_code == 200, sent.text
    events = parse_sse(sent.text)
    assert events[-1]["data"]["status"] == "succeeded"
    tool_events = [event for event in events if event["type"] == "tool"]
    assert len(tool_events) >= 2
    assert external_mcp_server["token"] not in sent.text
    assert "SRC-101" in sent.text

    service = client.app.state.chat_service
    with service.session_factory() as database:
        run = database.scalar(
            select(ChatRunRecord).where(
                ChatRunRecord.session_id == session_id
            )
        )
        assert run is not None
        assert external_mcp_server["token"] not in str(
            run.config_snapshot
        )
        invocations = list(
            database.scalars(
                select(ConnectorToolInvocationRecord).where(
                    ConnectorToolInvocationRecord.chat_run_id == run.id
                )
            )
        )
        assert {item.tool_name for item in invocations} == {
            "search_documents",
            "read_document",
        }
        assert all(item.result_category == "success" for item in invocations)

    detail = client.get(
        f"/api/v1/connectors/{connector_id}"
    ).json()["data"]
    assert detail["recent_invocations"]
    assert external_mcp_server["token"] not in str(detail)


def test_task_snapshot_and_worker_use_external_connector_without_token(
    client, external_mcp_server
):
    connector = create_connector(
        client,
        endpoint=external_mcp_server["url"],
        auth_method="personal_token",
        allowed_tools=["search_documents", "read_document"],
    )
    connector_id = connector["connector_id"]
    client.put(
        f"/api/v1/connectors/{connector_id}/credential",
        json={"token": external_mcp_server["token"]},
    )
    enable_and_test(client, connector_id)

    service = client.app.state.connector_service
    service.task_allowlist = (connector_id,)
    service.task_required = (connector_id,)

    created = client.post(
        "/api/v1/tasks",
        json={
            "goal": "读取会员外部 Connector 样例资料并形成交付说明",
            "acceptance_criteria": "展示真实 MCP 返回的样例来源。",
        },
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["data"]["task_id"]
    client.app.state.task_service.notify()

    detail = None
    for _ in range(80):
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200
        detail = response.json()["data"]
        if detail["status"] in {
            "succeeded",
            "failed",
            "cancelled",
            "interrupted",
        }:
            break
        time.sleep(0.1)
    assert detail is not None
    assert detail["status"] == "succeeded", detail

    events = client.get(
        f"/api/v1/tasks/{task_id}/events"
    ).json()["data"]["events"]
    tool_events = [event for event in events if event["type"] == "tool"]
    assert len(tool_events) >= 2
    assert external_mcp_server["token"] not in str(detail)

    with client.app.state.task_service.session_factory() as database:
        from app.db.models import TaskRecord, TaskRunRecord

        task = database.get(TaskRecord, task_id)
        assert task is not None
        snapshots = task.config_snapshot["external_connectors"]
        assert snapshots[0]["connector_id"] == connector_id
        assert snapshots[0]["required"] is True
        assert external_mcp_server["token"] not in str(
            task.config_snapshot
        )
        run = database.scalar(
            select(TaskRunRecord).where(TaskRunRecord.task_id == task_id)
        )
        assert run is not None
        invocations = list(
            database.scalars(
                select(ConnectorToolInvocationRecord).where(
                    ConnectorToolInvocationRecord.task_run_id == run.id
                )
            )
        )
        assert {item.tool_name for item in invocations} == {
            "search_documents",
            "read_document",
        }
