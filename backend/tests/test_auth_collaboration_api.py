import time
import uuid
import os

import pytest
from fastapi.testclient import TestClient

from conftest import TEST_AUTH_PASSWORD, _login_client


def _login(client: TestClient, username: str, organization: str = "legacy-company"):
    response = client.post(
        "/api/v1/auth/login",
        json={
            "organization": organization,
            "username": username,
            "password": TEST_AUTH_PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _create_user(client: TestClient, role: str = "member") -> dict:
    username = f"member-{uuid.uuid4().hex[:10]}"
    response = client.post(
        "/api/v1/admin/users",
        json={
            "username": username,
            "display_name": username,
            "password": TEST_AUTH_PASSWORD,
            "company_role": role,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _create_agent(client: TestClient) -> dict:
    response = client.post(
        "/api/v1/agents",
        json={
            "name": f"协作 Agent {uuid.uuid4().hex[:8]}",
            "role_description": "负责项目分析与交付",
            "personality": "先核对权限，再执行。",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _wait_task(client: TestClient, task_id: str) -> dict:
    for _ in range(200):
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        if data["status"] in {"succeeded", "failed", "cancelled", "interrupted"}:
            return data
        time.sleep(0.025)
    raise AssertionError("project task did not finish")


def test_auth_origin_csrf_and_company_login_isolation(client):
    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.json()["data"]["user"]["username"] == "local-dev-user"
    csrf = me.json()["data"]["csrf_token"]
    assert csrf

    client.cookies.clear()
    assert client.get("/api/v1/tasks").status_code == 401

    service = client.app.state.auth_service
    service.settings.auth_require_origin = True
    try:
        rejected = client.post(
            "/api/v1/auth/login",
            json={
                "organization": "legacy-company",
                "username": "local-dev-user",
                "password": TEST_AUTH_PASSWORD,
            },
        )
        assert rejected.status_code == 403
        assert rejected.json()["code"] == "ORIGIN_REJECTED"
    finally:
        service.settings.auth_require_origin = False

    _login_client(client)
    csrf = client.get("/api/v1/auth/me").json()["data"]["csrf_token"]
    service.settings.auth_require_csrf = True
    try:
        no_csrf = client.post("/api/v1/agents", json={"name": "CSRF"})
        assert no_csrf.status_code == 403
        assert no_csrf.json()["code"] == "CSRF_REJECTED"
        accepted = client.post(
            "/api/v1/agents",
            json={"name": f"CSRF-safe-{uuid.uuid4().hex[:6]}"},
            headers={"X-CSRF-Token": csrf},
        )
        assert accepted.status_code == 200, accepted.text
    finally:
        service.settings.auth_require_csrf = False

    shared_username = f"same-name-{uuid.uuid4().hex[:8]}"
    other_slug = f"other-{uuid.uuid4().hex[:8]}"
    service.settings.auth_require_csrf = False
    legacy_user = client.post(
        "/api/v1/admin/users",
        json={
            "username": shared_username,
            "display_name": "Legacy User",
            "password": TEST_AUTH_PASSWORD,
            "company_role": "member",
        },
    )
    assert legacy_user.status_code == 200, legacy_user.text
    service.bootstrap(
        company_slug=other_slug,
        company_name="Other Company",
        username=shared_username,
        display_name="Other User",
        password=TEST_AUTH_PASSWORD,
    )
    legacy_identity = _login(
        client, shared_username, "legacy-company"
    )
    other_identity = _login(client, shared_username, other_slug)
    assert (
        legacy_identity["company"]["company_id"]
        != other_identity["company"]["company_id"]
    )
    assert legacy_identity["user"]["user_id"] != other_identity["user"]["user_id"]
    _login_client(client)


def test_agent_two_step_sharing_access_and_revocation(client, monkeypatch):
    member = _create_user(client)
    agent = _create_agent(client)
    owner_session = agent["current_session_id"]
    owner_message = client.post(
        f"/api/v1/chat/sessions/{owner_session}/messages",
        json={"content": "所有者共享的历史：采用权益版本 C1"},
    )
    assert owner_message.status_code == 200
    assert "event: finished" in owner_message.text

    invite = client.post(
        f"/api/v1/agents/{agent['agent_id']}/invites",
        json={
            "invitee_id": member["user_id"],
            "scope": {"share_existing_history": True},
        },
    )
    assert invite.status_code == 200, invite.text
    invite_id = invite.json()["data"]["invite_id"]
    assert invite.json()["data"]["status"] == "pending_owner_confirmation"
    confirmed = client.post(
        f"/api/v1/agent-invites/{invite_id}/confirm", json={}
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["data"]["status"] == "pending_invitee"

    _login(client, member["username"])
    before = client.get("/api/v1/agents").json()["data"]["agents"]
    assert agent["agent_id"] not in {
        item["agent_id"] for item in before
    }
    mine = client.get("/api/v1/agent-invites/mine").json()["data"][
        "invites"
    ]
    assert any(item["invite_id"] == invite_id for item in mine)
    accepted = client.post(
        f"/api/v1/agent-invites/{invite_id}/accept", json={}
    )
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["data"]["member_active"] is True
    repeated = client.post(
        f"/api/v1/agent-invites/{invite_id}/accept", json={}
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"]["member_active"] is True
    after = client.get("/api/v1/agents").json()["data"]["agents"]
    shared = next(
        item for item in after if item["agent_id"] == agent["agent_id"]
    )
    assert shared["access_role"] == "member"
    assert shared["can_manage"] is False

    history = client.get(
        f"/api/v1/chat/sessions/{owner_session}/messages"
    )
    assert history.status_code == 200
    service = client.app.state.chat_service
    captured = []
    original_submit = service.runtime.submit

    async def capture_submit(run_request):
        captured.append(run_request)
        return await original_submit(run_request)

    monkeypatch.setattr(service.runtime, "submit", capture_submit)
    own_session = client.post(
        f"/api/v1/agents/{agent['agent_id']}/sessions", json={}
    )
    assert own_session.status_code == 200
    sent = client.post(
        f"/api/v1/chat/sessions/{own_session.json()['data']['session_id']}/messages",
        json={"content": "协作成员发起讨论"},
    )
    assert sent.status_code == 200, sent.text
    assert "event: accepted" in sent.text
    chat_requests = [item for item in captured if item.mcp_token]
    assert chat_requests
    assert "所有者共享的历史：采用权益版本 C1" in chat_requests[-1].goal

    _login_client(client)
    removed = client.delete(
        f"/api/v1/agents/{agent['agent_id']}/members/"
        f"{member['user_id']}"
    )
    assert removed.status_code == 200
    _login(client, member["username"])
    assert client.get(
        f"/api/v1/chat/sessions/{owner_session}/messages"
    ).status_code == 404
    replay = client.post(
        f"/api/v1/agent-invites/{invite_id}/accept", json={}
    ).json()["data"]
    assert replay["status"] == "accepted"
    assert replay["member_active"] is False

    super_agent = next(
        item
        for item in client.get("/api/v1/agents").json()["data"]["agents"]
        if item["kind"] == "super"
    )
    forbidden = client.post(
        f"/api/v1/agents/{super_agent['agent_id']}/invites",
        json={"invitee_id": member["user_id"], "scope": {}},
    )
    assert forbidden.status_code in {403, 404}


def test_project_invitation_shared_context_task_and_revocation(
    client, monkeypatch
):
    monkeypatch.setenv("COLLABORATION_REQUIRE_DOCKER", "false")
    # The running app reads the setting at construction. The direct setting is
    # used only for this local Mock acceptance test.
    client.app.state.collaboration_service.settings.collaboration_require_docker = False
    member = _create_user(client)
    lead = _create_agent(client)
    created = client.post(
        "/api/v1/projects",
        json={
            "name": f"协作项目 {uuid.uuid4().hex[:8]}",
            "description": "共同完成会员功能",
            "lead_agent_id": lead["agent_id"],
        },
    )
    assert created.status_code == 200, created.text
    project = created.json()["data"]
    project_id = project["project_id"]
    assert project["can_manage"] is True
    assert project["lead_agent_id"] == lead["agent_id"]

    brief = client.patch(
        f"/api/v1/projects/{project_id}/brief",
        json={
            "goal": "统一会员权益",
            "background": "同一公司内协作",
            "conventions": "资料必须注明来源",
            "terminology": "权益版本 C1",
        },
    )
    assert brief.status_code == 200, brief.text
    invite = client.post(
        f"/api/v1/projects/{project_id}/invites",
        json={"invitee_id": member["user_id"], "scope": {}},
    )
    assert invite.status_code == 200, invite.text
    invite_id = invite.json()["data"]["invite_id"]

    _login(client, member["username"])
    assert client.get(
        f"/api/v1/projects/{project_id}"
    ).status_code == 404
    accepted = client.post(
        f"/api/v1/project-invites/{invite_id}/accept", json={}
    )
    assert accepted.status_code == 200, accepted.text
    detail = client.get(f"/api/v1/projects/{project_id}")
    assert detail.status_code == 200
    assert detail.json()["data"]["access_role"] == "member"

    memory = client.post(
        f"/api/v1/projects/{project_id}/memory",
        json={"content": "采用权益版本 C1", "source": "会议纪要"},
    )
    assert memory.status_code == 200
    file_response = client.post(
        f"/api/v1/projects/{project_id}/files",
        json={
            "name": "requirements.txt",
            "content": "会员权益 C1",
            "media_type": "text/plain",
        },
    )
    assert file_response.status_code == 200, file_response.text
    file_id = file_response.json()["data"]["file_id"]
    assert client.get(
        f"/api/v1/projects/{project_id}/files/{file_id}/content"
    ).content == "会员权益 C1".encode()

    task = client.post(
        f"/api/v1/projects/{project_id}/tasks",
        json={
            "goal": "依据项目上下文形成交付说明",
            "acceptance_criteria": "包含来源与人工确认项",
            "input_template_id": "member-feature-code",
            "assignee_agent_id": lead["agent_id"],
        },
    )
    assert task.status_code == 200, task.text
    task_id = task.json()["data"]["task_id"]
    detail = _wait_task(client, task_id)
    assert detail["status"] == "succeeded"
    assert detail["project_id"] == project_id
    assert detail["actor_identity"] == member["user_id"]
    project_tasks = client.get(
        f"/api/v1/projects/{project_id}/tasks"
    ).json()["data"]["tasks"]
    assert task_id in {item["task_id"] for item in project_tasks}

    _login_client(client)
    removed = client.delete(
        f"/api/v1/projects/{project_id}/members/{member['user_id']}"
    )
    assert removed.status_code == 200
    _login(client, member["username"])
    assert client.get(
        f"/api/v1/projects/{project_id}"
    ).status_code == 404

    _login_client(client)
    archived = client.post(f"/api/v1/projects/{project_id}/archive", json={})
    assert archived.status_code == 200
    assert archived.json()["data"]["status"] == "archived"
    reopened = client.post(f"/api/v1/projects/{project_id}/reopen", json={})
    assert reopened.status_code == 200
    assert reopened.json()["data"]["status"] == "active"


def test_company_admin_last_admin_and_disabled_user_sessions(client):
    suffix = uuid.uuid4().hex[:8]
    company_slug = f"admin-company-{suffix}"
    admin_username = f"admin-{suffix}"
    client.app.state.auth_service.bootstrap(
        company_slug=company_slug,
        company_name="Admin Test Company",
        username=admin_username,
        display_name="Admin Test",
        password=TEST_AUTH_PASSWORD,
    )
    _login(client, admin_username, company_slug)
    me = client.get("/api/v1/auth/me").json()["data"]["user"]
    denied = client.patch(
        f"/api/v1/admin/users/{me['user_id']}",
        json={"expected_version": me["version"], "company_role": "member"},
    )
    assert denied.status_code == 409
    assert denied.json()["code"] == "LAST_ADMIN_REQUIRED"

    member = _create_user(client)
    _login(client, member["username"], company_slug)
    assert client.get("/api/v1/tasks").status_code == 200
    _login(client, admin_username, company_slug)
    disabled = client.patch(
        f"/api/v1/admin/users/{member['user_id']}",
        json={
            "expected_version": member["version"],
            "status": "disabled",
        },
    )
    assert disabled.status_code == 200
    disabled_login = client.post(
        "/api/v1/auth/login",
        json={
            "organization": company_slug,
            "username": member["username"],
            "password": TEST_AUTH_PASSWORD,
        },
    )
    assert disabled_login.status_code == 401
    assert disabled_login.json()["code"] == "AUTHENTICATION_FAILED"


@pytest.mark.skipif(
    os.getenv("RUN_DOCKER_TESTS") != "1",
    reason="set RUN_DOCKER_TESTS=1 to run the Docker project acceptance",
)
def test_project_task_uses_verified_docker_environment(client):
    client.app.state.collaboration_service.settings.collaboration_require_docker = True
    created_agent = client.post(
        "/api/v1/agents",
        json={
            "name": f"Docker 项目 Agent {uuid.uuid4().hex[:8]}",
            "role_description": "在受控容器中完成项目任务",
            "model_mode": "pinned",
            "execution_config_ref": "mock:docker",
        },
    )
    assert created_agent.status_code == 200, created_agent.text
    agent = created_agent.json()["data"]
    project = client.post(
        "/api/v1/projects",
        json={
            "name": f"Docker 项目 {uuid.uuid4().hex[:8]}",
            "description": "验证项目 Task 容器执行",
            "lead_agent_id": agent["agent_id"],
        },
    )
    assert project.status_code == 200, project.text
    project_id = project.json()["data"]["project_id"]
    task = client.post(
        f"/api/v1/projects/{project_id}/tasks",
        json={
            "goal": "验证 Docker 项目工作区",
            "acceptance_criteria": "产出 results 文件",
            "input_template_id": "member-feature-code",
            "assignee_agent_id": agent["agent_id"],
        },
    )
    assert task.status_code == 200, task.text
    detail = _wait_task(client, task.json()["data"]["task_id"])
    assert detail["status"] == "succeeded", detail
    assert detail["run"]["environment"] == "docker"
    assert detail["project_id"] == project_id
