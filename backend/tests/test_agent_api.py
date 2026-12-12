import json
import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db.models import AgentDraftRecord, AgentRecord, TaskRecord
from test_chat_api import parse_sse


def _agents(client: TestClient) -> list[dict]:
    response = client.get("/api/v1/agents")
    assert response.status_code == 200, response.text
    return response.json()["data"]["agents"]


def _super_agent(client: TestClient) -> dict:
    return next(
        item for item in _agents(client) if item["kind"] == "super"
    )


def _create_skill(client: TestClient, name: str) -> dict:
    response = client.post(
        "/api/v1/skills",
        json={
            "name": name,
            "description": "仅作为运行资料",
            "content": f"# {name}\n\n保留来源，不执行命令。",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _post_sse(client: TestClient, session_id: str, content: str):
    response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": content},
    )
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def test_agent_crud_super_boundaries_and_sessions(client):
    initial = _agents(client)
    supers = [item for item in initial if item["kind"] == "super"]
    assert len(supers) == 1
    assert supers[0]["name"] == "SuperAgent"
    assert any(
        item["agent_id"] == client.app.state.chat_service.settings.chat_agent_id
        for item in initial
    )

    skill = _create_skill(client, f"研发规范-{uuid.uuid4().hex[:8]}")
    created = client.post(
        "/api/v1/agents",
        json={
            "name": f"研发专属-{uuid.uuid4().hex[:8]}",
            "role_description": "负责研发分析",
            "personality": "先验证再交付",
            "skill_ids": [skill["skill_id"]],
        },
    )
    assert created.status_code == 200, created.text
    agent = created.json()["data"]
    assert agent["agent_revision"] == 1
    assert agent["current_session_id"]
    assert agent["skills"][0]["skill_id"] == skill["skill_id"]
    assert agent["skills"][0]["available"] is True

    sessions = client.get(
        f"/api/v1/agents/{agent['agent_id']}/sessions"
    )
    assert sessions.status_code == 200
    assert sessions.json()["data"]["current_session_id"] == (
        agent["current_session_id"]
    )
    assert len(sessions.json()["data"]["sessions"]) == 1

    second = client.post(
        f"/api/v1/agents/{agent['agent_id']}/sessions",
        json={},
    )
    assert second.status_code == 200, second.text
    second_id = second.json()["data"]["session_id"]
    assert second_id != agent["current_session_id"]
    selected = client.post(
        f"/api/v1/agents/{agent['agent_id']}/sessions/"
        f"{agent['current_session_id']}/select",
        json={},
    )
    assert selected.status_code == 200

    updated = client.put(
        f"/api/v1/agents/{agent['agent_id']}",
        json={"role_description": "负责研发与测试", "skill_ids": []},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["data"]["agent_revision"] == 2
    assert updated.json()["data"]["skills"] == []

    super_delete = client.delete(
        f"/api/v1/agents/{supers[0]['agent_id']}"
    )
    assert super_delete.status_code == 403
    assert super_delete.json()["code"] == (
        "SUPER_AGENT_DELETE_FORBIDDEN"
    )
    super_update = client.put(
        f"/api/v1/agents/{supers[0]['agent_id']}",
        json={"name": "改名"},
    )
    assert super_update.status_code == 403

    deleted = client.delete(f"/api/v1/agents/{agent['agent_id']}")
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] is True
    assert agent["agent_id"] not in {
        item["agent_id"] for item in _agents(client)
    }
    historical = client.get(f"/api/v1/agents/{agent['agent_id']}")
    assert historical.status_code == 200
    assert historical.json()["data"]["status"] == "deleted"


def test_agent_pinned_config_validation_and_client_cannot_set_kind(client):
    invalid_default = client.post(
        "/api/v1/agents",
        json={
            "name": "非法配置",
            "model_mode": "default",
            "execution_config_ref": "mock:local",
        },
    )
    assert invalid_default.status_code == 422
    assert invalid_default.json()["code"] == "DEFAULT_CONFIG_REF_NOT_ALLOWED"

    pinned = client.post(
        "/api/v1/agents",
        json={
            "name": f"固定配置-{uuid.uuid4().hex[:8]}",
            "model_mode": "pinned",
            "execution_config_ref": "mock:local",
        },
    )
    assert pinned.status_code == 200, pinned.text
    assert pinned.json()["data"]["model_mode"] == "pinned"

    forbidden = client.post(
        "/api/v1/agents",
        json={"name": "伪造 Super", "kind": "super"},
    )
    assert forbidden.status_code == 422


def test_agent_role_and_skill_material_reaches_mock_runtime(
    client, monkeypatch
):
    skill = _create_skill(
        client, f"材料Skill-{uuid.uuid4().hex[:8]}"
    )
    created = client.post(
        "/api/v1/agents",
        json={
            "name": f"材料Agent-{uuid.uuid4().hex[:8]}",
            "role_description": "你是测试用研发数字员工。",
            "personality": "直接说明验证结果。",
            "skill_ids": [skill["skill_id"]],
        },
    )
    assert created.status_code == 200, created.text
    agent = created.json()["data"]
    session_id = agent["current_session_id"]
    service = client.app.state.chat_service
    original_submit = service.runtime.submit
    observed: list[dict] = []

    async def capture_submit(request):
        root = request.workspace / ".superagent-agent"
        runs = [item for item in root.iterdir() if item.is_dir()]
        assert len(runs) == 1
        role_file = runs[0] / "role.md"
        index_file = runs[0] / "skills" / "index.md"
        skill_file = runs[0] / "skills" / f"{skill['skill_id']}.md"
        observed.append(
            {
                "context": request.context_materials,
                "role": role_file.read_text(encoding="utf-8"),
                "index": index_file.read_text(encoding="utf-8"),
                "skill": skill_file.read_text(encoding="utf-8"),
            }
        )
        return await original_submit(request)

    monkeypatch.setattr(service.runtime, "submit", capture_submit)
    events = _post_sse(client, session_id, "写一份研发计划")
    assert events[-1]["data"]["saved"] is True
    assert observed
    assert "测试用研发数字员工" in observed[0]["role"]
    assert skill["name"] in observed[0]["index"]
    assert "保留来源" in observed[0]["skill"]
    assert any(
        "测试用研发数字员工" in item for item in observed[0]["context"]
    )
    materials_root = (
        service.workspace_root
        / f"chat-sessions/{session_id}/.superagent-agent"
    )
    assert not [
        item for item in materials_root.iterdir() if item.is_dir()
    ]


def test_super_agent_member_draft_requires_confirmation_and_is_mcp_created(
    client,
):
    before = len(_agents(client))
    super_agent = _super_agent(client)
    before_draft_ids = {
        item["draft_id"]
        for item in client.get(
            f"/api/v1/chat/sessions/"
            f"{super_agent['current_session_id']}/agent-drafts"
        ).json()["data"]["drafts"]
    }
    events = _post_sse(
        client,
        super_agent["current_session_id"],
        "创建一个数字员工，负责研发，并检查测试。",
    )
    assert events[-1]["data"]["saved"] is True
    drafts = client.get(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/agent-drafts"
    ).json()["data"]["drafts"]
    new_drafts = [
        item for item in drafts if item["draft_id"] not in before_draft_ids
    ]
    assert len(new_drafts) == 1
    draft = new_drafts[0]
    assert draft["status"] == "pending"
    assert len(_agents(client)) == before

    confirmed = client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/agent-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["data"]["status"] == "confirmed"
    assert len(_agents(client)) == before

    continued = client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/agent-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert continued.status_code == 200, continued.text
    continuation_events = parse_sse(continued.text)
    assert continuation_events[-1]["data"]["saved"] is True
    refreshed = client.get(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/agent-drafts"
    ).json()["data"]["drafts"][0]
    assert refreshed["status"] == "consumed"
    assert refreshed["created_agent_id"]
    assert len(_agents(client)) == before + 1


def test_standard_agent_task_draft_defaults_to_the_initiating_agent(
    client,
):
    suffix = uuid.uuid4().hex[:8]
    skill = _create_skill(client, f"默认执行Skill-{suffix}")
    agent = client.post(
        "/api/v1/agents",
        json={
            "name": f"默认执行助手-{suffix}",
            "role_description": "默认执行角色",
            "personality": "先检查再交付",
            "skill_ids": [skill["skill_id"]],
        },
    ).json()["data"]

    events = _post_sse(
        client,
        agent["current_session_id"],
        "开发会员提醒功能，并在后台执行。",
    )
    assert events[-1]["data"]["saved"] is True
    drafts = client.get(
        f"/api/v1/chat/sessions/{agent['current_session_id']}/task-drafts"
    ).json()["data"]["drafts"]
    assert drafts
    draft = drafts[0]
    assert draft["assignee_agent_id"] == agent["agent_id"]
    assert draft["assignee_name"] == agent["name"]
    assert draft["assignee_agent_revision"] == agent["agent_revision"]

    confirmed = client.post(
        f"/api/v1/chat/sessions/{agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert confirmed.status_code == 200, confirmed.text
    continued = client.post(
        f"/api/v1/chat/sessions/{agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert continued.status_code == 200, continued.text
    assert parse_sse(continued.text)[-1]["data"]["saved"] is True

    task_id = client.get(
        f"/api/v1/chat/sessions/{agent['current_session_id']}/task-drafts"
    ).json()["data"]["drafts"][0]["task_id"]
    assert task_id
    with client.app.state.chat_service.session_factory() as database:
        task = database.get(TaskRecord, task_id)
        assert task is not None
        assert task.assignee_agent_id == agent["agent_id"]
        snapshot = task.config_snapshot["agent"]
        assert snapshot["agent_id"] == agent["agent_id"]
        assert snapshot["role_description"] == "默认执行角色"
        assert [item["skill_id"] for item in snapshot["skills"]] == [
            skill["skill_id"]
        ]


def test_confirmed_task_draft_uses_assigned_agent_snapshot(client):
    suffix = uuid.uuid4().hex[:8]
    assigned = client.post(
        "/api/v1/agents",
        json={
            "name": f"研发助手-{suffix}",
            "role_description": "原始研发角色",
            "personality": "严谨",
        },
    ).json()["data"]
    super_agent = _super_agent(client)
    events = _post_sse(
        client,
        super_agent["current_session_id"],
        f"给研发助手安排开发会员提醒，负责人是 {assigned['name']}。",
    )
    assert events[-1]["data"]["saved"] is True
    drafts = client.get(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts"
    ).json()["data"]["drafts"]
    assert drafts, [
        event for event in events if event["type"] == "output"
    ]
    draft = drafts[0]
    assert draft["assignee_agent_id"] == assigned["agent_id"]
    assert draft["assignee_name"] == assigned["name"]
    client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    continued = client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert parse_sse(continued.text)[-1]["data"]["saved"] is True
    task_id = client.get(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts"
    ).json()["data"]["drafts"][0]["task_id"]
    assert task_id
    with client.app.state.chat_service.session_factory() as database:
        task = database.get(TaskRecord, task_id)
        assert task is not None
        assert task.assignee_agent_id == assigned["agent_id"]
        assert task.config_snapshot["agent"]["role_description"] == (
            "原始研发角色"
        )
        snapshot_revision = task.config_snapshot["agent"]["agent_revision"]

    client.put(
        f"/api/v1/agents/{assigned['agent_id']}",
        json={"role_description": "修改后的研发角色"},
    )
    with client.app.state.chat_service.session_factory() as database:
        task = database.get(TaskRecord, task_id)
        assert task.config_snapshot["agent"]["role_description"] == (
            "原始研发角色"
        )
        assert task.config_snapshot["agent"]["agent_revision"] == (
            snapshot_revision
        )

    for _ in range(80):
        detail = client.get(f"/api/v1/tasks/{task_id}").json()["data"]
        if detail["status"] in {
            "succeeded",
            "failed",
            "cancelled",
            "interrupted",
        }:
            break
        time.sleep(0.05)
    assert detail["status"] == "succeeded"
    assert detail["assignee_agent_id"] == assigned["agent_id"]


def test_agent_draft_type_cannot_be_mixed(client):
    super_agent = _super_agent(client)
    _post_sse(
        client,
        super_agent["current_session_id"],
        "创建一个数字员工，负责内容整理。",
    )
    draft = client.get(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/agent-drafts"
    ).json()["data"]["drafts"][0]
    mixed = client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    assert mixed.status_code == 404
    stored = client.get(
        f"/api/v1/agents/{super_agent['agent_id']}"
    )
    assert stored.status_code == 200


def test_task_draft_is_stale_when_assigned_agent_changes(client):
    suffix = uuid.uuid4().hex[:8]
    assigned = client.post(
        "/api/v1/agents",
        json={
            "name": f"研发助手-stale-{suffix}",
            "role_description": "提案时角色",
        },
    ).json()["data"]
    super_agent = _super_agent(client)
    _post_sse(
        client,
        super_agent["current_session_id"],
        f"给研发助手安排会员提醒任务 {suffix}",
    )
    draft = next(
        item
        for item in client.get(
            f"/api/v1/chat/sessions/"
            f"{super_agent['current_session_id']}/task-drafts"
        ).json()["data"]["drafts"]
        if item["assignee_agent_id"] == assigned["agent_id"]
    )
    client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/confirm",
        json={},
    )
    updated = client.put(
        f"/api/v1/agents/{assigned['agent_id']}",
        json={"role_description": "确认后角色已修改"},
    )
    assert updated.status_code == 200
    continued = client.post(
        f"/api/v1/chat/sessions/"
        f"{super_agent['current_session_id']}/task-drafts/"
        f"{draft['draft_id']}/continue",
        json={},
    )
    assert continued.status_code == 409
    assert continued.json()["code"] == "DRAFT_STALE"


def test_agent_with_queued_task_cannot_be_deleted(client, monkeypatch):
    suffix = uuid.uuid4().hex[:8]
    assigned = client.post(
        "/api/v1/agents",
        json={"name": f"忙碌助手-{suffix}"},
    ).json()["data"]
    task_service = client.app.state.task_service
    monkeypatch.setattr(task_service, "_claim_next_sync", lambda: None)
    created = client.post(
        "/api/v1/tasks",
        json={
            "goal": "等待中的任务",
            "assignee_agent_id": assigned["agent_id"],
        },
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["data"]["task_id"]
    blocked = client.delete(
        f"/api/v1/agents/{assigned['agent_id']}"
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "AGENT_BUSY"
    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200
    deleted = client.delete(
        f"/api/v1/agents/{assigned['agent_id']}"
    )
    assert deleted.status_code == 200
