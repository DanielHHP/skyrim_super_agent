import json
import time
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.chat.service import ChatServiceError, UsageAccumulator
from app.db.models import (
    ChatCliSessionRecord,
    ChatMessageRecord,
    ChatRunRecord,
    ChatSessionRecord,
)
from conftest import _login_client, reset_caches


def parse_sse(body: str) -> list[dict]:
    events: list[dict] = []
    for frame in body.replace("\r\n", "\n").split("\n\n"):
        data_lines = [
            line[5:].lstrip()
            for line in frame.split("\n")
            if line.startswith("data:")
        ]
        if data_lines:
            events.append(json.loads("\n".join(data_lines)))
    return events


def create_session(client: TestClient) -> str:
    response = client.post("/api/v1/chat/sessions", json={})
    assert response.status_code == 200, response.text
    return response.json()["data"]["session_id"]


def test_chat_lifecycle_persists_messages_runtime_link_and_usage(client):
    session_id = create_session(client)

    listing = client.get("/api/v1/chat/sessions")
    assert listing.status_code == 200
    assert any(
        item["session_id"] == session_id
        for item in listing.json()["data"]["sessions"]
    )

    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "分析会员提醒规则"},
    )
    assert sent.status_code == 200
    assert sent.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(sent.text)
    assert [event["sequence"] for event in events] == list(
        range(1, len(events) + 1)
    )
    assert events[0]["type"] == "accepted"
    assert events[1]["type"] == "started"
    assert any(event["type"] == "output" for event in events)
    assert events[-1]["type"] == "finished"
    assert events[-1]["data"] == {
        "status": "succeeded",
        "saved": True,
        "truncated": False,
    }
    run_ids = {event["run_id"] for event in events}
    assert len(run_ids) == 1

    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    )
    assert history.status_code == 200
    data = history.json()["data"]
    assert data["title"] == "分析会员提醒规则"
    assert data["status"] == "idle"
    assert [message["role"] for message in data["messages"]] == [
        "user",
        "assistant",
    ]
    assistant = data["messages"][1]
    assert assistant["status"] == "succeeded"
    assert assistant["usage"]["source"] == "mock_test_data"
    assert assistant["usage"]["input_tokens"] == 12
    assert assistant["usage"]["output_tokens"] == 34
    assert "runtime_run_id" not in data
    assert "cli_session_id" not in data

    service = client.app.state.chat_service
    with service.session_factory() as database:
        run = database.scalar(
            select(ChatRunRecord).where(
                ChatRunRecord.session_id == session_id
            )
        )
        assert run is not None
        assert run.runtime_run_id
        assert run.runtime_run_id != run.id
        link = database.scalar(
            select(ChatCliSessionRecord).where(
                ChatCliSessionRecord.session_id == session_id
            )
        )
        assert link is not None
        assert link.cli_session_id is not None
        assert link.cli_session_id.startswith("mock-")


def test_local_chat_second_turn_uses_saved_cli_reference(
    client, monkeypatch
):
    from app.runtime.models import RunRequest

    session_id = create_session(client)
    service = client.app.state.chat_service
    captured: list[RunRequest] = []
    original_submit = service.runtime.submit

    async def capture_submit(request):
        captured.append(request)
        return await original_submit(request)

    monkeypatch.setattr(service.runtime, "submit", capture_submit)
    first = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "第一轮"},
    )
    assert parse_sse(first.text)[-1]["data"]["saved"] is True
    second = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "第二轮"},
    )
    assert parse_sse(second.text)[-1]["data"]["saved"] is True
    chat_requests = [item for item in captured if item.mcp_token]
    assert chat_requests[0].session_ref is None
    assert chat_requests[1].session_ref
    assert chat_requests[1].session_ref.startswith("mock-")


def test_chat_empty_invalid_missing_and_oversized_messages_are_safe(client):
    missing = client.get(
        "/api/v1/chat/sessions/00000000-0000-0000-0000-000000000000/messages"
    )
    assert missing.status_code == 404
    assert missing.json()["code"] == "SESSION_NOT_FOUND"

    session_id = create_session(client)
    blank = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": " \n\t "},
    )
    assert blank.status_code == 422
    assert blank.json()["code"] == "INVALID_MESSAGE"

    oversized = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "x" * (32 * 1024 + 1)},
    )
    assert oversized.status_code == 422
    assert oversized.json()["code"] == "MESSAGE_TOO_LONG"

    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    ).json()["data"]
    assert history["messages"] == []


def test_agent_single_turn_lock_spans_sessions(client):
    service = client.app.state.chat_service
    first = create_session(client)
    second = create_session(client)

    reserved = service._reserve_run_sync(first, "first")
    with pytest.raises(ChatServiceError) as busy:
        service._reserve_run_sync(first, "second")
    assert busy.value.status_code == 409
    assert busy.value.code == "SESSION_BUSY"

    with pytest.raises(ChatServiceError) as agent_busy:
        service._reserve_run_sync(second, "other")
    assert agent_busy.value.status_code == 409
    assert agent_busy.value.code == "AGENT_BUSY"
    with service.session_factory() as database:
        first_runs = list(
            database.scalars(
                select(ChatRunRecord).where(
                    ChatRunRecord.session_id == first
                )
            )
        )
        assert len(first_runs) == 1


def test_missing_workspace_blocks_chat_without_creating_message_or_runtime(
    client, monkeypatch
):
    session_id = create_session(client)
    service = client.app.state.chat_service
    with service.session_factory() as database:
        session = database.get(ChatSessionRecord, session_id)
        workspace = service.workspace_root / session.workspace_ref
    workspace.rmdir()

    submitted: list[object] = []
    original_submit = service.runtime.submit

    async def capture_submit(request):
        submitted.append(request)
        return await original_submit(request)

    monkeypatch.setattr(service.runtime, "submit", capture_submit)
    response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "workspace missing"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "WORKSPACE_UNAVAILABLE"
    assert [item for item in submitted if item.mcp_token] == []
    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    ).json()["data"]
    assert history["status"] == "blocked"
    assert history["messages"] == []


def test_transient_started_update_failure_does_not_abandon_runtime_reader(
    client, monkeypatch
):
    session_id = create_session(client)
    service = client.app.state.chat_service

    def fail_progress_update(*_args, **_kwargs):
        raise RuntimeError("simulated transient write failure")

    monkeypatch.setattr(
        service, "_mark_running_sync", fail_progress_update
    )
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "progress write failure"},
    )
    events = parse_sse(sent.text)
    assert events[-1]["data"]["saved"] is True
    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    ).json()["data"]
    assert history["messages"][1]["status"] == "succeeded"
    with service.session_factory() as database:
        run = database.scalar(
            select(ChatRunRecord).where(
                ChatRunRecord.session_id == session_id
            )
        )
        assert run is not None
        assert run.started_at is not None
        assert run.runtime_run_id


def test_message_content_column_supports_configured_one_mib_reply_budget(
    client,
):
    session_id = create_session(client)
    service = client.app.state.chat_service
    content = "会" * 70_000
    message_id = str(uuid.uuid4())
    with service.session_factory.begin() as database:
        database.add(
            ChatMessageRecord(
                id=message_id,
                session_id=session_id,
                run_id=str(uuid.uuid4()),
                role="assistant",
                content=content,
                status="succeeded",
                truncated=False,
                error_code=None,
                error_message=None,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
    with service.session_factory() as database:
        stored = database.get(
            ChatMessageRecord,
            message_id,
        )
        assert stored is not None
        assert stored.content == content


def test_save_failure_blocks_send_and_later_retry_persists(
    client, monkeypatch
):
    session_id = create_session(client)
    service = client.app.state.chat_service
    original_save = service._persist_final_sync

    def fail_save(_snapshot):
        raise RuntimeError("simulated write failure")

    monkeypatch.setattr(service, "_persist_final_sync", fail_save)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "保存失败测试"},
    )
    events = parse_sse(sent.text)
    assert any(
        event["type"] == "error"
        and event["data"]["code"] == "save_failed"
        for event in events
    )
    assert events[-1]["data"]["saved"] is False

    sessions = client.get("/api/v1/chat/sessions").json()["data"][
        "sessions"
    ]
    failed = next(
        item for item in sessions if item["session_id"] == session_id
    )
    assert failed["status"] == "save_failed"

    blocked = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "不应再次执行"},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "SAVE_FAILED"

    monkeypatch.setattr(service, "_persist_final_sync", original_save)
    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    )
    assert history.status_code == 200
    assert history.json()["data"]["status"] in {"idle", "blocked"}
    assert len(history.json()["data"]["messages"]) == 2


def test_stop_waits_for_confirmed_runtime_exit_and_persists_cancelled(
    monkeypatch,
):
    from app.main import create_app

    monkeypatch.setenv("RUNTIME_MOCK_SCENARIO", "slow")
    reset_caches()
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        _login_client(client)
        session_id = create_session(client)
        with client.stream(
            "POST",
            f"/api/v1/chat/sessions/{session_id}/messages",
            json={"content": "停止慢输出"},
        ) as response:
            assert response.status_code == 200
            for line in response.iter_lines():
                if line.startswith("data:") and '"type":"output"' in line:
                    break
            stopped = client.post(
                f"/api/v1/chat/sessions/{session_id}/stop",
                json={},
            )
            assert stopped.status_code == 200
            assert stopped.json()["data"]["accepted"] is True
            assert stopped.json()["data"]["status"] == "stopping"

        history = client.get(
            f"/api/v1/chat/sessions/{session_id}/messages"
        ).json()["data"]
        for _ in range(20):
            if history["status"] != "running":
                break
            time.sleep(0.05)
            history = client.get(
                f"/api/v1/chat/sessions/{session_id}/messages"
            ).json()["data"]
        assert history["status"] == "idle"
        assert history["messages"][1]["status"] == "cancelled"


def test_display_disconnect_does_not_cancel_or_duplicate_the_run(client):
    session_id = create_session(client)
    with client.stream(
        "POST",
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "断线后仍需保存"},
    ) as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("event: accepted"):
                break
    # Leaving the response context closes only the display connection.

    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    ).json()["data"]
    for _ in range(30):
        if history["status"] != "running":
            break
        time.sleep(0.05)
        history = client.get(
            f"/api/v1/chat/sessions/{session_id}/messages"
        ).json()["data"]
    assert history["status"] == "idle"
    assert len(history["messages"]) == 2
    assert history["messages"][1]["status"] == "succeeded"


def test_interrupted_run_is_recovered_without_reexecution(monkeypatch):
    from app.main import create_app

    reset_caches()
    with TestClient(create_app(), raise_server_exceptions=False) as first:
        _login_client(first)
        session_id = create_session(first)
        service = first.app.state.chat_service
        reserved = service._reserve_run_sync(session_id, "will be interrupted")

    reset_caches()
    with TestClient(create_app(), raise_server_exceptions=False) as second:
        _login_client(second)
        history = second.get(
            f"/api/v1/chat/sessions/{session_id}/messages"
        )
        assert history.status_code == 200
        data = history.json()["data"]
        assert data["status"] == "blocked"
        assert data["error"]["code"] == "SESSION_BLOCKED"
        assistant = data["messages"][1]
        assert assistant["status"] == "failed"
        assert assistant["error"]["code"] == "service_interrupted"
        service = second.app.state.chat_service
        with service.session_factory() as database:
            run = database.get(ChatRunRecord, reserved.run_id)
            assert run is not None
            assert run.status == "failed"
            assert run.error_code == "service_interrupted"
            assert run.cleanup_confirmed is False


def test_usage_accumulator_handles_cumulative_and_incremental_values():
    cumulative = UsageAccumulator()
    cumulative.merge(
        {
            "input_tokens": 1000,
            "output_tokens": 100,
            "is_cumulative": True,
        }
    )
    cumulative.merge(
        {
            "input_tokens": 1300,
            "output_tokens": 220,
            "is_cumulative": True,
        },
        authoritative=True,
    )
    assert cumulative.input_tokens == 1300
    assert cumulative.output_tokens == 220

    incremental = UsageAccumulator()
    incremental.merge(
        {"input_tokens": 7, "output_tokens": 2, "is_cumulative": False}
    )
    incremental.merge(
        {"input_tokens": 5, "output_tokens": 3, "is_cumulative": False},
        authoritative=True,
    )
    assert incremental.input_tokens == 12
    assert incremental.output_tokens == 5
