import asyncio
import time
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, func, select

from app.db.models import (
    AgentRecord,
    InboxActionRecord,
    InboxBatchEventRecord,
    InboxBatchRecord,
    InboxDailyBudgetRecord,
    InboxEventRecord,
    InboxProposalRecord,
    InboxRunRecord,
    InboxSourceRecord,
    InboxTrackingRecord,
    InboxWorkItemRecord,
    TaskDraftRecord,
    TaskRecord,
    TaskRunRecord,
)


@pytest.fixture(autouse=True)
def clean_inbox(client):
    session_factory = client.app.state.inbox_service.session_factory
    identity = client.app.state.inbox_service.identity
    with session_factory.begin() as database:
        database.execute(
            delete(InboxWorkItemRecord).where(
                InboxWorkItemRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxTrackingRecord).where(
                InboxTrackingRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxActionRecord).where(
                InboxActionRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxRunRecord).where(
                InboxRunRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(TaskDraftRecord).where(
                TaskDraftRecord.owner_identity == identity,
                TaskDraftRecord.source_kind == "inbox",
            )
        )
        database.execute(
            delete(InboxProposalRecord).where(
                InboxProposalRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxBatchEventRecord).where(
                InboxBatchEventRecord.batch_id.in_(
                    select(InboxBatchRecord.id).where(
                        InboxBatchRecord.owner_identity == identity
                    )
                )
            )
        )
        database.execute(
            delete(InboxEventRecord).where(
                InboxEventRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxBatchRecord).where(
                InboxBatchRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxSourceRecord).where(
                InboxSourceRecord.owner_identity == identity
            )
        )
        database.execute(
            delete(InboxDailyBudgetRecord).where(
                InboxDailyBudgetRecord.owner_identity == identity
            )
        )
    yield


def _inject(
    client,
    fixture_id: str,
    *,
    text: str | None = None,
    external_id: str | None = None,
):
    response = client.post(
        "/api/v1/inbox/mock-events",
        json={
            "fixture_id": fixture_id,
            "text": text,
            "external_event_id": external_id or str(uuid.uuid4()),
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _wait_task(client, task_id: str, statuses: set[str]):
    detail = None
    for _ in range(300):
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200, response.text
        detail = response.json()["data"]
        if detail["status"] in statuses:
            return detail
        time.sleep(0.025)
    raise AssertionError(f"task did not reach {statuses}: {detail}")


def test_mock_feature_master_switch_disables_inbox(client):
    service = client.app.state.inbox_service
    response = client.get("/api/v1/inbox/capabilities")
    assert response.status_code == 200
    assert response.json()["data"]["mock_source_enabled"] is True

    service.settings.mock_features_enabled = False
    capabilities = client.get("/api/v1/inbox/capabilities")
    assert capabilities.status_code == 200
    assert capabilities.json()["data"] == {
        "mock_features_enabled": False,
        "mock_source_enabled": False,
    }
    disabled = client.post(
        "/api/v1/inbox/mock-events",
        json={
            "fixture_id": "member-outage",
            "external_event_id": str(uuid.uuid4()),
        },
    )
    assert disabled.status_code == 404
    assert disabled.json()["code"] == "INBOX_SOURCE_DISABLED"
    assert asyncio.run(service.scan_once()).batched == 0


def test_inbox_ingest_filter_fixed_batch_and_six_dispositions(client):
    service = client.app.state.inbox_service
    base = datetime(2026, 2, 3, 1, 5, tzinfo=timezone.utc)
    service.clock = lambda: base

    first_external_id = str(uuid.uuid4())
    first = _inject(
        client,
        "member-outage",
        text="会员到期提醒没有发送，请排查。",
        external_id=first_external_id,
    )
    repeated = _inject(
        client,
        "member-outage",
        text="这段正文不应覆盖原消息。",
        external_id=first_external_id,
    )
    assert repeated["event_id"] == first["event_id"]
    assert repeated["duplicate"] is True

    ignored = _inject(
        client,
        "simple-ack",
        external_id=str(uuid.uuid4()),
    )
    assert ignored["priority"] == "IGNORE"
    assert ignored["status"] == "ignored"

    group = _inject(
        client,
        "group-urgent",
        external_id=str(uuid.uuid4()),
    )
    assert group["priority"] == "P2"
    assert "不升级" in group["triage_reason"]

    existing = client.post(
        "/api/v1/tasks",
        json={
            "title": "已有会员提醒排查",
            "goal": "检查已有会员提醒任务。",
            "acceptance_criteria": "保留原任务记录。",
        },
    )
    assert existing.status_code == 200
    existing_id = existing.json()["data"]["task_id"]
    _wait_task(client, existing_id, {"succeeded"})

    _inject(
        client,
        "member-followup",
        text="补充复现步骤：使用到期前 7 天的测试会员。",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-material",
        text="受控测试资料引用 criteria_id=C1。",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-outage",
        text="请汇总这一批会员问题。",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-outage",
        text="这个已有任务要关联现有工作。",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-outage",
        text="要不要给受影响会员补偿？",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-outage",
        text="这条消息无需处理。",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-outage",
        text="给员工一个站内提醒：查看会员提醒异常。",
        external_id=str(uuid.uuid4()),
    )

    assert client.app.state.inbox_service.settings.inbox_auto_create_task_enabled is False
    assert client.app.state.inbox_service.settings.inbox_advance_mock_clarification_enabled is False

    client.app.state.inbox_service.clock = lambda: base + timedelta(
        seconds=3599
    )
    summary = __import__("asyncio").run(service.scan_once())
    assert summary.batched == 0

    client.app.state.inbox_service.clock = lambda: base + timedelta(
        seconds=3601
    )
    summary = __import__("asyncio").run(service.scan_once())
    assert summary.batched == 1
    assert summary.completed == 1

    proposals_response = client.get(
        "/api/v1/inbox/proposals?limit=100"
    )
    assert proposals_response.status_code == 200
    proposals = proposals_response.json()["data"]["proposals"]
    batch_id = proposals[0]["batch_id"]
    branch_proposals = [
        item for item in proposals if item["batch_id"] == batch_id
    ]
    dispositions = {
        item["disposition"] for item in branch_proposals
    }
    assert {
        "ignore",
        "summary",
        "notify",
        "human_todo",
        "existing_task",
        "task_candidate",
    }.issubset(dispositions)

    batch = client.get(f"/api/v1/inbox/batches/{batch_id}").json()["data"]
    assert batch["status"] == "completed"
    assert batch["summary"]
    assert batch["event_ids"]
    assert batch["runs"][0]["usage"]["source"] == "mock_test_data"
    assert batch["runs"][0]["agent"]["kind"] == "super"
    assert batch["runs"][0]["agent"]["name"] == "SuperAgent"

    work = client.get(
        "/api/v1/inbox/work-items?status=open&limit=100"
    ).json()["data"]["work_items"]
    types = {item["type"] for item in work}
    assert {"batch_summary", "notification", "human_todo", "existing_task"} <= types
    todo = next(item for item in work if item["type"] == "human_todo")
    resolved = client.post(
        f"/api/v1/inbox/todos/{todo['work_item_id']}/resolve",
        json={
            "status": "done",
            "expected_version": todo["version"],
            "request_id": str(uuid.uuid4()),
        },
    )
    assert resolved.status_code == 200
    replay = client.post(
        f"/api/v1/inbox/todos/{todo['work_item_id']}/resolve",
        json={
            "status": "done",
            "expected_version": todo["version"],
            "request_id": str(uuid.uuid4()),
        },
    )
    assert replay.status_code == 409

    candidate = next(
        item
        for item in branch_proposals
        if item["disposition"] == "task_candidate"
    )
    assert candidate["draft_id"]
    assert candidate["source_kind"] == "inbox"
    with service.session_factory() as database:
        draft = database.scalar(
            select(TaskDraftRecord).where(
                TaskDraftRecord.id == candidate["draft_id"]
            )
        )
        assert draft is not None
        assert draft.source_kind == "inbox"
        assert draft.source_proposal_id == candidate["proposal_id"]
        assert draft.status == "pending"
        executor = database.get(AgentRecord, draft.assignee_agent_id)
        assert executor is not None
        assert executor.kind == "standard"
    confirmed = client.post(
        f"/api/v1/inbox/proposals/{candidate['proposal_id']}/confirm",
        json={},
    )
    assert confirmed.status_code == 200, confirmed.text
    task_id = confirmed.json()["data"]["task_id"]
    assert confirmed.json()["data"]["draft_id"] == candidate["draft_id"]
    with service.session_factory() as database:
        task = database.get(TaskRecord, task_id)
        assert task is not None
        assert task.source_draft_id == candidate["draft_id"]
        assert task.source_proposal_id == candidate["proposal_id"]
    replay_confirm = client.post(
        f"/api/v1/inbox/proposals/{candidate['proposal_id']}/confirm",
        json={},
    ).json()["data"]
    assert replay_confirm["task_id"] == task_id
    assert replay_confirm["draft_id"] == candidate["draft_id"]
    assert replay_confirm["reused"] is True

    waiting = _wait_task(client, task_id, {"waiting_confirmation"})
    assert waiting["pending_confirmation"]
    assert waiting["source_proposal_id"] == candidate["proposal_id"]
    assert waiting["source_draft_id"] == candidate["draft_id"]
    with service.session_factory() as database:
        assert (
            database.scalar(
                select(func.count(TaskRunRecord.id)).where(
                    TaskRunRecord.task_id == task_id
                )
            )
            == 1
        )
    tracking = __import__("asyncio").run(service.tracking_once())
    assert tracking.tracked >= 1
    waiting_items = client.get(
        "/api/v1/inbox/work-items?status=open&limit=100"
    ).json()["data"]["work_items"]
    assert any(item["type"] == "task_waiting" for item in waiting_items)

    conflict = client.post(
        f"/api/v1/tasks/{task_id}/answer",
        json={
            "request_id": waiting["pending_confirmation"]["request_id"],
            "content": "按已确认清单 C1 检查",
            "expected_task_version": waiting["version"] - 1,
        },
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "TASK_VERSION_CONFLICT"

    answer = client.post(
        f"/api/v1/tasks/{task_id}/answer",
        json={
            "request_id": waiting["pending_confirmation"]["request_id"],
            "content": "按已确认清单 C1 检查",
            "expected_task_version": waiting["version"],
        },
    )
    assert answer.status_code == 200, answer.text
    replay_answer = client.post(
        f"/api/v1/tasks/{task_id}/answer",
        json={
            "request_id": waiting["pending_confirmation"]["request_id"],
            "content": "按已确认清单 C1 检查",
            "expected_task_version": waiting["version"],
        },
    )
    assert replay_answer.status_code == 200
    assert replay_answer.json()["data"]["reused"] is True
    changed_answer = client.post(
        f"/api/v1/tasks/{task_id}/answer",
        json={
            "request_id": waiting["pending_confirmation"]["request_id"],
            "content": "换一个答案",
            "expected_task_version": waiting["version"],
        },
    )
    assert changed_answer.status_code == 409
    assert changed_answer.json()["code"] == "ANSWER_ALREADY_SUBMITTED"
    succeeded = _wait_task(client, task_id, {"succeeded"})
    assert succeeded["review_status"] == "pending"
    artifacts = client.get(
        f"/api/v1/tasks/{task_id}/artifacts"
    ).json()["data"]["artifacts"]
    assert artifacts
    with service.session_factory() as database:
        assert (
            database.scalar(
                select(func.count(TaskRunRecord.id)).where(
                    TaskRunRecord.task_id == task_id
                )
            )
            == 1
        )


def test_controlled_mock_advancement_is_opt_in_and_reuses_task(client):
    service = client.app.state.inbox_service
    base = datetime(2026, 2, 4, 1, 5, tzinfo=timezone.utc)
    service.clock = lambda: base
    _inject(
        client,
        "member-outage",
        text="会员到期提醒没有发送，请排查。",
        external_id=str(uuid.uuid4()),
    )
    _inject(
        client,
        "member-material",
        text="受控测试资料引用 criteria_id=C1。",
        external_id=str(uuid.uuid4()),
    )
    service.clock = lambda: base + timedelta(seconds=3601)
    summary = __import__("asyncio").run(service.scan_once())
    assert summary.completed == 1

    proposals = client.get(
        "/api/v1/inbox/proposals?limit=100"
    ).json()["data"]["proposals"]
    candidate = next(
        item
        for item in proposals
        if item["disposition"] == "task_candidate"
        and item["draft_status"] == "pending"
    )
    task_id = client.post(
        f"/api/v1/inbox/proposals/{candidate['proposal_id']}/confirm",
        json={},
    ).json()["data"]["task_id"]
    waiting = _wait_task(client, task_id, {"waiting_confirmation"})
    assert waiting["pending_confirmation"]

    service.settings.inbox_advance_mock_clarification_enabled = True
    tracked = __import__("asyncio").run(service.tracking_once())
    assert tracked.advanced == 1
    succeeded = _wait_task(client, task_id, {"succeeded"})
    assert succeeded["pending_confirmation"] is None

    history = client.get(
        f"/api/v1/inbox/tasks/{task_id}/advancements"
    ).json()["data"]
    assert history["advancements"]
    action = history["advancements"][-1]
    assert action["status"] == "applied"
    assert action["action"] == "answer"
    assert action["evidence_refs"] == ["criteria:C1"]

    with service.session_factory() as database:
        assert (
            database.scalar(
                select(func.count(TaskRunRecord.id)).where(
                    TaskRunRecord.task_id == task_id
                )
            )
            == 1
        )


def test_mock_readonly_auto_task_rule_is_opt_in(client):
    service = client.app.state.inbox_service
    service.clock = lambda: datetime(
        2026, 2, 5, 1, 5, tzinfo=timezone.utc
    )
    service.settings.inbox_auto_create_task_enabled = True
    _inject(
        client,
        "urgent-direct",
        external_id=str(uuid.uuid4()),
    )
    summary = __import__("asyncio").run(service.scan_once())
    assert summary.completed == 1

    proposals = client.get(
        "/api/v1/inbox/proposals?limit=100"
    ).json()["data"]["proposals"]
    candidate = next(
        item
        for item in proposals
        if item["disposition"] == "task_candidate"
    )
    assert candidate["draft_status"] == "consumed"
    assert candidate["draft_id"]
    assert candidate["source_kind"] == "inbox"
    assert candidate["task_id"]
    task = _wait_task(
        client,
        candidate["task_id"],
        {"queued", "running", "waiting_confirmation", "succeeded"},
    )
    assert task["source_proposal_id"] == candidate["proposal_id"]
    assert task["source_draft_id"] == candidate["draft_id"]


def test_inbox_cancel_updates_shared_task_draft(client):
    service = client.app.state.inbox_service
    service.clock = lambda: datetime(
        2026, 2, 6, 1, 5, tzinfo=timezone.utc
    )
    _inject(
        client,
        "urgent-direct",
        external_id=str(uuid.uuid4()),
    )
    summary = __import__("asyncio").run(service.scan_once())
    assert summary.completed == 1

    candidate = next(
        item
        for item in client.get(
            "/api/v1/inbox/proposals?limit=100"
        ).json()["data"]["proposals"]
        if item["disposition"] == "task_candidate"
    )
    cancelled = client.post(
        f"/api/v1/inbox/proposals/{candidate['proposal_id']}/cancel",
        json={},
    )
    assert cancelled.status_code == 200, cancelled.text
    payload = cancelled.json()["data"]
    assert payload["draft_id"] == candidate["draft_id"]
    assert payload["draft_status"] == "cancelled"
    with service.session_factory() as database:
        draft = database.get(TaskDraftRecord, candidate["draft_id"])
        proposal = database.get(
            InboxProposalRecord, candidate["proposal_id"]
        )
        assert draft is not None
        assert draft.status == "cancelled"
        assert draft.task_id is None
        assert proposal is not None
        assert proposal.draft_status == "cancelled"
        assert proposal.task_id is None


def test_inbox_analysis_uses_owner_super_agent_runtime_contract(
    client, monkeypatch
):
    service = client.app.state.inbox_service
    base = datetime(2026, 2, 7, 1, 5, tzinfo=timezone.utc)
    service.clock = lambda: base
    _inject(
        client,
        "member-outage",
        text="请分析这个会员提醒异常。",
        external_id=str(uuid.uuid4()),
    )

    requests = []
    original_submit = service.runtime.submit

    async def capture_request(request):
        requests.append(request)
        return await original_submit(request)

    monkeypatch.setattr(service.runtime, "submit", capture_request)
    service.clock = lambda: base + timedelta(seconds=3601)
    summary = asyncio.run(service.scan_once())
    assert summary.completed == 1
    assert len(requests) == 1

    with service.session_factory() as database:
        super_agent = database.scalar(
            select(AgentRecord).where(
                AgentRecord.owner_identity == service.identity,
                AgentRecord.kind == "super",
                AgentRecord.status == "active",
            )
        )
        run = database.scalar(
            select(InboxRunRecord).where(
                InboxRunRecord.owner_identity == service.identity,
                InboxRunRecord.purpose == "inbox_analysis",
            )
        )
        assert super_agent is not None
        assert run is not None
        assert run.agent_id == super_agent.id
        assert run.agent_revision == super_agent.agent_revision
        assert run.agent_execution_config_ref == "mock:local"
        assert run.agent_snapshot is not None
        assert run.agent_snapshot["agent_kind"] == "super"
        assert run.agent_snapshot["name"] == "SuperAgent"

    request = requests[0]
    assert request.allowed_tools == ()
    assert request.mcp_server_url is None
    assert request.external_mcp_servers == ()
    assert "SuperAgent" in request.goal
    assert any(
        "SuperAgent 角色说明" in item
        for item in request.context_materials
    )
