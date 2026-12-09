import time
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db.models import TaskRunRecord
from app.runtime.models import (
    CleanupOutcome,
    RunEvent,
    RunEventType,
    RunResult,
    RunStatus,
)
from app.tasks.service import TrackedRun, _utc_naive


def create_task(client: TestClient, **overrides):
    payload = {
        "goal": "完成会员功能开发",
        "acceptance_criteria": "提供变更说明和测试记录",
        "input_template_id": "member-feature-code",
        **overrides,
    }
    response = client.post("/api/v1/tasks", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["data"]["task_id"]


def wait_for_status(client: TestClient, task_id: str, statuses: set[str]):
    detail = None
    for _ in range(200):
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200, response.text
        detail = response.json()["data"]
        if detail["status"] in statuses:
            return detail
        time.sleep(0.025)
    raise AssertionError(f"task did not reach {statuses}: {detail}")


def test_task_lifecycle_artifacts_events_usage_and_review(client):
    task_id = create_task(client)
    assert client.get("/api/v1/input-templates").json()["data"][
        "templates"
    ][0]["id"]

    detail = wait_for_status(client, task_id, {"succeeded"})
    assert detail["goal"] == "完成会员功能开发"
    assert detail["acceptance_criteria"] == "提供变更说明和测试记录"
    assert detail["review_status"] == "pending"
    assert detail["run"]["status"] == "succeeded"
    assert detail["run"]["usage"]["source"] == "mock_test_data"
    assert detail["run"]["usage"]["input_tokens"] == 12
    assert "runtime_run_id" not in detail["run"]
    assert "cli_session_id" not in detail["run"]

    event_response = client.get(
        f"/api/v1/tasks/{task_id}/events?limit=100"
    )
    assert event_response.status_code == 200
    events = event_response.json()["data"]["events"]
    assert [item["sequence"] for item in events] == list(
        range(1, len(events) + 1)
    )
    assert events[0]["type"] == "started"
    assert events[-1]["type"] == "finished"
    assert any(item["type"] == "output" for item in events)

    artifact_response = client.get(
        f"/api/v1/tasks/{task_id}/artifacts"
    )
    assert artifact_response.status_code == 200
    artifacts = artifact_response.json()["data"]["artifacts"]
    assert artifacts
    assert {item["name"] for item in artifacts} == {
        "CHANGES.md",
        "tests.txt",
        "member_benefits.py",
    }
    content = client.get(artifacts[0]["download_url"])
    assert content.status_code == 200
    assert "Mock 测试数据" in content.text
    assert content.headers["x-request-id"]

    reviewed = client.post(
        f"/api/v1/tasks/{task_id}/review",
        json={"status": "accepted", "comment": "检查通过"},
    )
    assert reviewed.status_code == 200
    first = reviewed.json()["data"]
    assert first["review_status"] == "accepted"
    assert first["reviewer"] == "local-dev-user"
    repeated = client.post(
        f"/api/v1/tasks/{task_id}/review",
        json={"status": "accepted", "comment": "重复提交"},
    ).json()["data"]
    assert repeated["reviewed_at"] == first["reviewed_at"]
    assert repeated["review_comment"] == "检查通过"

    changed = client.post(
        f"/api/v1/tasks/{task_id}/review",
        json={"status": "changes_requested", "comment": "补充测试"},
    ).json()["data"]
    assert changed["review_status"] == "changes_requested"
    assert changed["reviewed_at"] != first["reviewed_at"]

    child = create_task(
        client,
        goal="补充空状态测试",
        parent_task_id=task_id,
    )
    child_detail = wait_for_status(client, child, {"succeeded"})
    assert child_detail["parent_task_id"] == task_id


def test_queued_cancel_creates_no_run(client, monkeypatch):
    service = client.app.state.task_service
    monkeypatch.setattr(service, "_claim_next_sync", lambda: None)
    task_id = create_task(client)

    cancelled = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["data"] == {
        "task_id": task_id,
        "accepted": True,
        "status": "cancelled",
        "stop_requested": False,
    }
    repeated = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert repeated.json()["data"]["accepted"] is False
    with service.session_factory() as database:
        assert (
            database.scalar(
                select(TaskRunRecord).where(
                    TaskRunRecord.task_id == task_id
                )
            )
            is None
        )


def test_concurrency_cap_stable_admission_and_queued_cancel(
    client, monkeypatch
):
    service = client.app.state.task_service
    service.settings.task_max_concurrency = 1
    submitted: list[str] = []
    original_submit = service.runtime.submit

    def options(claimed):
        return {"task_mode": claimed.artifact_mode, "delay_ms": "350"}

    async def capture_submit(request):
        submitted.append(request.request_id or "")
        return await original_submit(request)

    monkeypatch.setattr(service, "_runtime_options_for_task", options)
    monkeypatch.setattr(service.runtime, "submit", capture_submit)
    first = create_task(client, goal="任务 A")
    second = create_task(client, goal="任务 B")
    third = create_task(client, goal="任务 C")

    running = wait_for_status(client, first, {"running", "succeeded"})
    assert running["status"] in {"running", "succeeded"}
    third_cancel = client.post(f"/api/v1/tasks/{third}/cancel")
    assert third_cancel.status_code == 200
    assert third_cancel.json()["data"]["status"] == "cancelled"

    wait_for_status(client, first, {"succeeded"})
    wait_for_status(client, second, {"succeeded"})
    detail = client.get(f"/api/v1/tasks/{third}").json()["data"]
    assert detail["status"] == "cancelled"
    assert detail["run"] is None
    assert len(submitted) == 2


def test_running_cancel_waits_for_cleanup_and_preserves_events(
    client, monkeypatch
):
    service = client.app.state.task_service

    def slow_options(claimed):
        return {
            "task_mode": claimed.artifact_mode,
            "scenario": "slow",
        }

    monkeypatch.setattr(
        service, "_runtime_options_for_task", slow_options
    )
    task_id = create_task(client, goal="停止慢任务")
    for _ in range(120):
        events = client.get(
            f"/api/v1/tasks/{task_id}/events?limit=100"
        ).json()["data"]["events"]
        if any(item["type"] == "output" for item in events):
            break
        time.sleep(0.025)
    else:
        raise AssertionError("slow task did not emit output")

    response = client.post(f"/api/v1/tasks/{task_id}/cancel")
    assert response.status_code == 200
    assert response.json()["data"]["accepted"] is True
    detail = wait_for_status(client, task_id, {"cancelled"})
    assert detail["run"]["status"] == "cancelled"
    events = client.get(
        f"/api/v1/tasks/{task_id}/events?limit=100"
    ).json()["data"]["events"]
    assert events[-1]["type"] == "finished"


def test_event_cursor_is_bounded_and_bound_to_task(client):
    first = create_task(client, goal="游标测试 A")
    wait_for_status(client, first, {"succeeded"})
    second = create_task(client, goal="游标测试 B")

    page = client.get(
        f"/api/v1/tasks/{first}/events?limit=1"
    )
    assert page.status_code == 200
    body = page.json()["data"]
    assert len(body["events"]) == 1
    assert body["next_cursor"]
    invalid = client.get(
        f"/api/v1/tasks/{second}/events",
        params={"cursor": body["next_cursor"]},
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "INVALID_CURSOR"
    malformed = client.get(
        f"/api/v1/tasks/{first}/events",
        params={"cursor": "not-a-cursor"},
    )
    assert malformed.status_code == 422
    assert malformed.json()["code"] == "INVALID_CURSOR"


def test_task_validation_and_premature_review_are_safe(client, monkeypatch):
    service = client.app.state.task_service
    monkeypatch.setattr(service, "_claim_next_sync", lambda: None)

    blank = client.post("/api/v1/tasks", json={"goal": "   "})
    assert blank.status_code == 422
    assert blank.json()["code"] == "INVALID_GOAL"

    extra = client.post(
        "/api/v1/tasks",
        json={"goal": "valid", "adapter": "codex"},
    )
    assert extra.status_code == 422
    assert extra.json()["code"] == "VALIDATION_ERROR"

    missing_template = client.post(
        "/api/v1/tasks",
        json={"goal": "valid", "input_template_id": "unknown"},
    )
    assert missing_template.status_code == 404
    assert missing_template.json()["code"] == "INPUT_TEMPLATE_NOT_FOUND"

    missing_session = client.post(
        "/api/v1/tasks",
        json={
            "goal": "valid",
            "source_session_id": "00000000-0000-0000-0000-000000000000",
        },
    )
    assert missing_session.status_code == 404
    assert missing_session.json()["code"] == "SOURCE_SESSION_NOT_FOUND"

    queued = create_task(client, goal="尚不能审阅")
    premature = client.post(
        f"/api/v1/tasks/{queued}/review",
        json={"status": "accepted", "comment": ""},
    )
    assert premature.status_code == 409
    assert premature.json()["code"] == "TASK_NOT_FINISHED"


def test_watchdog_warns_once_then_requests_timeout(
    client, monkeypatch
):
    service = client.app.state.task_service
    monkeypatch.setattr(service, "_claim_next_sync", lambda: None)
    task_id = create_task(client, goal="Watchdog 测试")
    original_claim = type(service)._claim_next_sync
    claimed = original_claim(service)
    assert claimed is not None
    old = _utc_naive() - timedelta(minutes=11)
    tracker = TrackedRun(
        claimed=replace(claimed, created_at=old),
        workspace=service.workspace_root / claimed.workspace_ref,
        last_activity_at=old + timedelta(minutes=1),
        submission_complete=True,
    )
    service._active[task_id] = tracker

    client.portal.call(service._watchdog_check, tracker)
    client.portal.call(service._watchdog_check, tracker)
    detail = client.get(f"/api/v1/tasks/{task_id}").json()["data"]
    assert detail["status"] == "running"
    assert detail["stop_requested"] is True
    assert len(detail["run"]["warnings"]) == 1
    assert "没有新的真实事件" in detail["run"]["warnings"][0]["content"]
    assert tracker.stop_reason == "timeout"
    assert tracker.timeout_requested is True
    service._active.pop(task_id, None)


def test_final_save_failure_blocks_admission_until_recovered(
    client, monkeypatch
):
    service = client.app.state.task_service
    service.settings.task_max_concurrency = 1
    service.settings.task_final_save_retry_seconds = 0
    original_save = service._persist_final_sync

    def fail_save(_snapshot):
        raise RuntimeError("simulated final write failure")

    monkeypatch.setattr(service, "_persist_final_sync", fail_save)
    first = create_task(client, goal="最终保存失败任务")
    for _ in range(120):
        if first in service._finalize_markers:
            break
        time.sleep(0.025)
    else:
        raise AssertionError("final save failure marker was not created")
    assert service.scheduler_blocked is True

    second = create_task(client, goal="等待调度的任务")
    time.sleep(0.2)
    second_detail = client.get(f"/api/v1/tasks/{second}").json()["data"]
    assert second_detail["status"] == "queued"
    assert second_detail["run"] is None

    monkeypatch.setattr(service, "_persist_final_sync", original_save)
    service._finalize_markers[first].attempts = 0
    client.portal.call(service._retry_finalize_markers)
    first_detail = client.get(f"/api/v1/tasks/{first}").json()["data"]
    assert first_detail["status"] == "interrupted"
    assert first_detail["run"]["error"]["code"] == "final_state_save_failed"
    service.notify()
    wait_for_status(client, second, {"succeeded"})


def test_unconfirmed_cleanup_is_interrupted_and_blocks_admission(
    client, monkeypatch
):
    service = client.app.state.task_service
    submitted: list[str] = []
    run_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)

    class UnconfirmedHandle:
        status = RunStatus.RUNNING

        def __init__(self):
            self.run_id = run_id

        async def events(self):
            yield RunEvent(
                run_id=self.run_id,
                sequence=1,
                type=RunEventType.STARTED,
                timestamp=now,
                data={"process_started": True},
            )
            yield RunEvent(
                run_id=self.run_id,
                sequence=2,
                type=RunEventType.FINISHED,
                timestamp=now,
                content="finished",
                data={"cleanup_confirmed": False},
            )

        async def wait(self):
            return RunResult(
                run_id=self.run_id,
                status=RunStatus.SUCCEEDED,
                result_text="finished",
                started_at=now,
                ended_at=now,
                cleanup_confirmed=False,
                resource_id="pid:12345",
            )

        async def retry_cleanup(self):
            return CleanupOutcome(
                confirmed=False,
                resource_id="pid:12345",
                detail="still running",
            )

        async def release(self):
            return None

        async def cancel(self):
            return True

    async def submit(_request):
        submitted.append(run_id)
        return UnconfirmedHandle()

    monkeypatch.setattr(service.runtime, "submit", submit)
    first = create_task(client, goal="清理未确认任务")
    first_detail = wait_for_status(client, first, {"interrupted"})
    assert first_detail["run"]["error"]["code"] == "cleanup_unconfirmed"
    assert service.scheduler_blocked is True
    with service.session_factory() as database:
        run = database.scalar(
            select(TaskRunRecord).where(
                TaskRunRecord.runtime_run_id == run_id
            )
        )
        assert run is not None
        assert run.cleanup_confirmed is False
        assert run.resource_id == "pid:12345"

    second = create_task(client, goal="不得提前领取")
    time.sleep(0.2)
    second_detail = client.get(f"/api/v1/tasks/{second}").json()["data"]
    assert second_detail["status"] == "queued"
    assert second_detail["run"] is None
    assert len(submitted) == 1


def test_restart_marks_claimed_run_interrupted_without_retry(monkeypatch):
    from app.main import create_app
    from app.db.session import get_engine
    from conftest import _login_client, reset_caches

    monkeypatch.setenv("TASK_SCHEDULER_SCAN_SECONDS", "60")
    reset_caches()
    with TestClient(create_app(), raise_server_exceptions=False) as first:
        _login_client(first)
        service = first.app.state.task_service
        original_claim = type(service)._claim_next_sync
        monkeypatch.setattr(service, "_claim_next_sync", lambda: None)
        task_id = create_task(first, goal="重启中断测试")
        claimed = original_claim(service)
        assert claimed is not None

    try:
        get_engine().dispose()
    finally:
        reset_caches()

    with TestClient(create_app(), raise_server_exceptions=False) as second:
        _login_client(second)
        detail = second.get(f"/api/v1/tasks/{task_id}").json()["data"]
        assert detail["status"] == "interrupted"
        assert detail["run"]["error"]["code"] == "service_interrupted"
        service = second.app.state.task_service
        with service.session_factory() as database:
            runs = list(
                database.scalars(
                    select(TaskRunRecord).where(
                        TaskRunRecord.task_id == task_id
                    )
                )
            )
        assert len(runs) == 1
        assert runs[0].status == "interrupted"
