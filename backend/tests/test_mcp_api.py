import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import httpx
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select

from app.db.models import ChatRunRecord, TaskDraftRecord, TaskRecord
from app.runtime.adapters import CodexAgentAdapter, MockAgentAdapter
from app.runtime.config import RuntimeConfig
from app.runtime.models import RunRequest
from app.tasks.errors import TaskServiceError
from app.task_drafts.service import DraftServiceError
from test_chat_api import parse_sse


def _create_session(client) -> str:
    response = client.post("/api/v1/chat/sessions", json={})
    assert response.status_code == 200
    return response.json()["data"]["session_id"]


def _sdk_call(
    port: int,
    token: str,
    tool: str,
    arguments: dict,
):
    async def run():
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}
        ) as http_client:
            transport = streamable_http_client(
                f"http://127.0.0.1:{port}/mcp",
                http_client=http_client,
                terminate_on_close=False,
            )
            async with Client(transport) as sdk:
                return await sdk.call_tool(tool, arguments)

    return asyncio.run(run())


def _sdk_tools(port: int, token: str) -> list[str]:
    async def run():
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}
        ) as http_client:
            transport = streamable_http_client(
                f"http://127.0.0.1:{port}/mcp",
                http_client=http_client,
                terminate_on_close=False,
            )
            async with Client(transport) as sdk:
                result = await sdk.list_tools()
                return [tool.name for tool in result.tools]

    return asyncio.run(run())


def _sdk_legacy_protocol(port: int, token: str) -> tuple[str, list[str]]:
    async def run():
        async with httpx2.AsyncClient(
            headers={"Authorization": f"Bearer {token}"}
        ) as http_client:
            transport = streamable_http_client(
                f"http://127.0.0.1:{port}/mcp",
                http_client=http_client,
                terminate_on_close=False,
            )
            async with Client(transport, mode="legacy") as sdk:
                result = await sdk.list_tools()
                return sdk.protocol_version, [
                    tool.name for tool in result.tools
                ]

    return asyncio.run(run())


def test_chat_confirmation_continue_and_real_task_link(client):
    session_id = _create_session(client)
    before = client.get("/api/v1/tasks").json()["data"]["tasks"]
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "开发会员权益页面"},
    )
    assert sent.status_code == 200
    assert parse_sse(sent.text)[-1]["data"]["status"] == "succeeded"

    drafts = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"]
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft["source_kind"] == "chat"
    assert draft["source_proposal_id"] is None
    assert draft["status"] == "pending"
    assert draft["task_id"] is None
    assert draft["input_template_id"] == "member-feature-code"
    after_proposal = client.get("/api/v1/tasks").json()["data"]["tasks"]
    assert len(after_proposal) == len(before)

    spoofed_confirmation = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={"confirmed": True},
    )
    assert spoofed_confirmation.status_code == 422

    confirmed = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["status"] == "confirmed"
    first_confirmed_at = confirmed.json()["data"]["confirmed_at"]
    repeated = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"]["confirmed_at"] == first_confirmed_at

    continued = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert continued.status_code == 200
    assert parse_sse(continued.text)[-1]["data"]["status"] == "succeeded"
    consumed = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    assert consumed["status"] == "consumed"
    assert consumed["task_id"]

    detail = client.get(
        f"/api/v1/tasks/{consumed['task_id']}"
    )
    assert detail.status_code == 200
    assert detail.json()["data"]["source_draft_id"] == draft["draft_id"]
    assert (
        detail.json()["data"]["input_template_id"]
        == "member-feature-code"
    )

    repeat_continue = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert repeat_continue.status_code == 409
    assert repeat_continue.json()["code"] == "DRAFT_CONSUMED"

    cancel = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/cancel",
        json={},
    )
    assert cancel.status_code == 409
    assert cancel.json()["code"] == "DRAFT_CONSUMED"


def test_real_mcp_protocol_authorization_filter_and_idempotent_create(client):
    session_id = _create_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "编写会员学习路径"},
    )
    assert sent.status_code == 200
    draft = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )

    service = client.app.state.chat_service
    continuation = service._reserve_run_sync(
        session_id,
        f"确认草案 {draft['draft_id']}",
        draft_id=draft["draft_id"],
    )
    port = client.app.state.mcp_test_port
    assert _sdk_tools(port, continuation.mcp_token or "") == [
        "create_task"
    ]

    first = _sdk_call(
        port,
        continuation.mcp_token or "",
        "create_task",
        {"draft_id": draft["draft_id"]},
    )
    second = _sdk_call(
        port,
        continuation.mcp_token or "",
        "create_task",
        {"draft_id": draft["draft_id"]},
    )
    assert first.is_error is False
    assert second.is_error is False
    assert first.structured_content["task_id"] == second.structured_content[
        "task_id"
    ]
    task_id = first.structured_content["task_id"]

    with service.session_factory() as database:
        tasks = list(
            database.scalars(
                select(TaskRecord).where(
                    TaskRecord.source_draft_id == draft["draft_id"]
                )
            )
        )
        assert len(tasks) == 1
        assert tasks[0].id == task_id

    service.mcp_grants.revoke_run(continuation.run_id)
    revoked = httpx.post(
        f"http://127.0.0.1:{port}/mcp/",
        headers={
            "Authorization": f"Bearer {continuation.mcp_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/list",
            "params": {},
        },
    )
    assert revoked.status_code == 401


def test_mcp_missing_auth_denies_guessed_tools_and_hides_other_tasks(client):
    port = client.app.state.mcp_test_port
    missing = httpx.post(
        f"http://127.0.0.1:{port}/mcp/",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/list",
            "params": {},
        },
    )
    assert missing.status_code == 401

    session_id = _create_session(client)
    service = client.app.state.chat_service
    discussion = service._reserve_run_sync(session_id, "准备一个任务")
    assert set(
        _sdk_tools(port, discussion.mcp_token or "")
    ) == {"prepare_task", "list_tasks", "get_task"}
    guessed = _sdk_call(
        port,
        discussion.mcp_token or "",
        "create_task",
        {"draft_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert guessed.is_error is True
    spoofed = _sdk_call(
        port,
        discussion.mcp_token or "",
        "prepare_task",
        {
            "title": "伪造身份",
            "goal": "不应接受 owner",
            "acceptance_criteria": "",
            "owner_identity": "another-user",
        },
    )
    assert spoofed.is_error is True

    company_id = client.get("/api/v1/auth/me").json()["data"]["user"][
        "company_id"
    ]
    with service.session_factory.begin() as database:
        other = TaskRecord(
            id="00000000-0000-0000-0000-000000000123",
            company_id=company_id,
            owner_identity="another-user",
            title="不可见任务",
            goal="隐藏",
            acceptance_criteria="",
            source_session_id=None,
            source_draft_id=None,
            input_template_id=None,
            parent_task_id=None,
            status="queued",
            stop_requested=False,
            review_status="pending",
            reviewer=None,
            reviewed_at=None,
            review_comment=None,
            config_snapshot={},
            resource_cleanup_confirmed=None,
            block_reason=None,
        )
        database.merge(other)
    inaccessible = _sdk_call(
        port,
        discussion.mcp_token or "",
        "get_task",
        {"task_id": other.id},
    )
    assert inaccessible.is_error is True
    service.mcp_grants.revoke_run(discussion.run_id)


def test_mcp_legacy_initialize_negotiation_matches_codex_compatible_path(client):
    session_id = _create_session(client)
    service = client.app.state.chat_service
    discussion = service._reserve_run_sync(session_id, "准备一个任务")
    version, tools = _sdk_legacy_protocol(
        client.app.state.mcp_test_port,
        discussion.mcp_token or "",
    )
    assert version == "2025-11-25"
    assert tools == ["prepare_task", "list_tasks", "get_task"]
    service.mcp_grants.revoke_run(discussion.run_id)


def test_mcp_rejects_untrusted_origin(client):
    session_id = _create_session(client)
    service = client.app.state.chat_service
    discussion = service._reserve_run_sync(session_id, "准备一个任务")
    rejected = httpx.post(
        f"http://127.0.0.1:{client.app.state.mcp_test_port}/mcp/",
        headers={
            "Authorization": f"Bearer {discussion.mcp_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Origin": "https://untrusted.example",
        },
        json={
            "jsonrpc": "2.0",
            "id": 7,
            "method": "tools/list",
            "params": {},
        },
    )
    assert rejected.status_code == 403
    service.mcp_grants.revoke_run(discussion.run_id)


def test_runtime_adapters_keep_mcp_token_out_of_argv(tmp_path):
    token = "mcp-secret-token-value"
    request = RunRequest(
        goal="创建任务",
        workspace=tmp_path,
        mcp_server_url="http://127.0.0.1:8000/mcp",
        mcp_token=token,
        mcp_allowed_tools=("prepare_task",),
        mcp_draft_id=None,
    )
    config = RuntimeConfig(allowed_workspace_roots=(tmp_path,))
    mock_launch = MockAgentAdapter(config).build_launch(
        request, "run-1", "local"
    )
    codex_launch = CodexAgentAdapter(config).build_launch(
        request, "run-1", "local"
    )
    for launch in (mock_launch, codex_launch):
        assert token not in launch.program
        assert token not in " ".join(launch.args)
        assert launch.environment["SUPERAGENT_MCP_TOKEN"] == token
    assert "bearer_token_env_var" in " ".join(codex_launch.args)
    assert "default_tools_approval_mode" in " ".join(codex_launch.args)
    assert '"approve"' in " ".join(codex_launch.args)
    assert codex_launch.args.index("-") > max(
        index
        for index, item in enumerate(codex_launch.args)
        if item == "-c"
    )


def test_concurrent_duplicate_create_returns_one_task(client):
    session_id = _create_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "开发会员权益页面"},
    )
    assert sent.status_code == 200
    draft = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    service = client.app.state.chat_service
    continuation = service._reserve_run_sync(
        session_id,
        f"确认草案 {draft['draft_id']}",
        draft_id=draft["draft_id"],
    )
    grant = service.mcp_grants.grant_by_id(
        next(
            grant_id
            for grant_id in service.mcp_grants.active_grant_ids()
            if grant_id
        )
    )
    assert grant is not None
    drafts = service.mcp_platform.drafts
    assert drafts is not None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(
            pool.map(
                lambda _index: drafts._consume_sync(
                    grant, draft["draft_id"]
                ),
                range(2),
            )
        )

    assert {result["task_id"] for result in results} == {
        results[0]["task_id"]
    }
    assert sorted(result["idempotent"] for result in results) == [
        False,
        True,
    ]
    with service.session_factory() as database:
        tasks = list(
            database.scalars(
                select(TaskRecord).where(
                    TaskRecord.source_draft_id == draft["draft_id"]
                )
            )
        )
        assert len(tasks) == 1
    service.mcp_grants.revoke_run(continuation.run_id)


def test_consume_transaction_rolls_back_task_when_commit_fails(
    client, monkeypatch
):
    session_id = _create_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "开发会员权益页面"},
    )
    assert sent.status_code == 200
    draft = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    service = client.app.state.chat_service
    continuation = service._reserve_run_sync(
        session_id,
        f"确认草案 {draft['draft_id']}",
        draft_id=draft["draft_id"],
    )
    assert service.mcp_platform.tasks is not None
    original_insert = (
        service.mcp_platform.tasks.create_queued_task_in_session
    )

    def insert_then_fail(database, **kwargs):
        original_insert(database, **kwargs)
        raise TaskServiceError(
            500, "SIMULATED_TASK_FAILURE", "simulated transaction failure"
        )

    monkeypatch.setattr(
        service.mcp_platform.tasks,
        "create_queued_task_in_session",
        insert_then_fail,
    )
    grant = next(
        service.mcp_grants.grant_by_id(grant_id)
        for grant_id in service.mcp_grants.active_grant_ids()
    )
    assert grant is not None
    drafts = service.mcp_platform.drafts
    assert drafts is not None
    try:
        drafts._consume_sync(grant, draft["draft_id"])
    except DraftServiceError as exc:
        assert exc.code == "SIMULATED_TASK_FAILURE"
    else:
        raise AssertionError("simulated task failure was not raised")

    with service.session_factory() as database:
        tasks = list(
            database.scalars(
                select(TaskRecord).where(
                    TaskRecord.source_draft_id == draft["draft_id"]
                )
            )
        )
        assert tasks == []
    current = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    assert current["status"] == "confirmed"
    service.mcp_grants.revoke_run(continuation.run_id)


def test_drafts_are_session_scoped_and_busy_continue_creates_no_run(client):
    first_session = _create_session(client)
    second_session = _create_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{first_session}/messages",
        json={"content": "开发会员权益页面"},
    )
    assert sent.status_code == 200
    draft = client.get(
        f"/api/v1/chat/sessions/{first_session}/task-drafts"
    ).json()["data"]["drafts"][0]

    assert client.get(
        f"/api/v1/chat/sessions/{second_session}/task-drafts"
    ).json()["data"]["drafts"] == []
    cross = client.post(
        f"/api/v1/chat/sessions/{second_session}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert cross.status_code == 404
    assert cross.json()["code"] == "DRAFT_NOT_FOUND"

    client.post(
        f"/api/v1/chat/sessions/{first_session}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    service = client.app.state.chat_service
    blocking = service._reserve_run_sync(first_session, "占用会话")
    with service.session_factory() as database:
        count_before = len(
            list(
                database.scalars(
                    select(ChatRunRecord).where(
                        ChatRunRecord.session_id == first_session
                    )
                )
            )
        )
    busy = client.post(
        f"/api/v1/chat/sessions/{first_session}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert busy.status_code == 409
    assert busy.json()["code"] == "AGENT_BUSY"
    with service.session_factory() as database:
        count_after = len(
            list(
                database.scalars(
                    select(ChatRunRecord).where(
                        ChatRunRecord.session_id == first_session
                    )
                )
            )
        )
        stored = database.get(TaskDraftRecord, draft["draft_id"])
        assert stored is not None
        assert stored.status == "confirmed"
    assert count_after == count_before
    service.mcp_grants.revoke_run(blocking.run_id)


def test_expired_draft_cannot_continue_or_revive(client):
    session_id = _create_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "开发会员权益页面"},
    )
    assert sent.status_code == 200
    draft = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    service = client.app.state.chat_service
    with service.session_factory.begin() as database:
        stored = database.get(TaskDraftRecord, draft["draft_id"])
        assert stored is not None
        stored.expires_at = datetime.now(timezone.utc).replace(
            tzinfo=None
        ) - timedelta(seconds=1)

    confirmed = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert confirmed.status_code == 409
    assert confirmed.json()["code"] == "DRAFT_EXPIRED"
    continued = client.post(
        f"/api/v1/chat/sessions/{session_id}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert continued.status_code == 409
    assert continued.json()["code"] == "DRAFT_EXPIRED"
    current = client.get(
        f"/api/v1/chat/sessions/{session_id}/task-drafts"
    ).json()["data"]["drafts"][0]
    assert current["status"] == "expired"
