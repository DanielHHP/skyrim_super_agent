import uuid
import time
from datetime import datetime, timedelta, timezone

import pytest

from sqlalchemy import select

from app.db.models import (
    AutomationRecord,
    AutomationRunRecord,
    TaskRecord,
    TaskRunRecord,
)


def set_clock(client, value: datetime) -> None:
    client.app.state.automation_service.clock = lambda: value


def recurring_payload(**overrides):
    return {
        "name": "每日会员简报",
        "goal": "汇总会员功能状态并生成测试记录",
        "acceptance_criteria": "结果和验证记录写入 results/",
        "input_template_id": "member-feature-code",
        "type": "recurring",
        "timezone": "Asia/Shanghai",
        "cron": "0 9 * * *",
        "run_at": None,
        **overrides,
    }


def create_automation(client, payload=None):
    response = client.post(
        "/api/v1/automations", json=payload or recurring_payload()
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def scan(client):
    service = client.app.state.automation_service
    user_id = client.get("/api/v1/auth/me").json()["data"]["user"][
        "user_id"
    ]
    return client.portal.call(service.scan_once, user_id)


def current_user_id(client) -> str:
    return client.get("/api/v1/auth/me").json()["data"]["user"]["user_id"]


def test_automation_crud_preview_revision_and_schedule_preservation(
    automation_client,
):
    client = automation_client
    created = create_automation(client)
    automation_id = created["automation_id"]
    assert created["revision"] == 1
    assert created["enabled"] is True
    assert created["overlap_policy"] == "skip"
    assert created["next_run_at"] == "2026-01-05T01:00:00Z"

    preview = client.post(
        "/api/v1/automations/preview",
        json={
            "type": "recurring",
            "timezone": "Asia/Shanghai",
            "cron": "0 9 * * 1-5",
            "run_at": None,
        },
    )
    assert preview.status_code == 200
    upcoming = preview.json()["data"]["upcoming"]
    assert len(upcoming) == 3
    assert upcoming[0]["local"].startswith("2026-01-05T09:00:00+08:00")
    assert upcoming[0]["utc"] == "2026-01-05T01:00:00Z"

    disabled = client.post(
        f"/api/v1/automations/{automation_id}/disable"
    ).json()["data"]
    assert disabled["revision"] == 2
    assert disabled["enabled"] is False
    assert disabled["next_run_at"] is None
    repeated = client.post(
        f"/api/v1/automations/{automation_id}/disable"
    ).json()["data"]
    assert repeated["revision"] == 2
    assert repeated["next_run_at"] is None

    edited_payload = recurring_payload(name="改名后的计划")
    edited_payload["cron"] = "* * * * *"
    edited = client.put(
        f"/api/v1/automations/{automation_id}",
        json=edited_payload,
    ).json()["data"]
    assert edited["revision"] == 3
    assert edited["enabled"] is False
    assert edited["next_run_at"] is None
    assert edited["cron"] == "* * * * *"

    enabled = client.post(
        f"/api/v1/automations/{automation_id}/enable"
    ).json()["data"]
    assert enabled["revision"] == 4
    assert enabled["next_run_at"] == "2026-01-05T00:01:00Z"
    enabled_again = client.post(
        f"/api/v1/automations/{automation_id}/enable"
    ).json()["data"]
    assert enabled_again["revision"] == 4
    assert enabled_again["next_run_at"] == enabled["next_run_at"]

    listed = client.get("/api/v1/automations").json()["data"]
    assert [item["automation_id"] for item in listed["automations"]] == [
        automation_id
    ]
    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert detail["automation"]["goal"] == edited_payload["goal"]
    assert len(detail["upcoming"]) == 3
    assert detail["runs"] == []


def test_once_validation_future_requirement_and_extra_fields(
    automation_client,
):
    payload = recurring_payload(
        type="once",
        timezone="Asia/Shanghai",
        cron=None,
        run_at="2026-01-05T10:00:00+08:00",
    )
    created = create_automation(automation_client, payload)
    assert created["next_run_at"] == "2026-01-05T02:00:00Z"

    past = dict(payload, run_at="2026-01-04T10:00:00+08:00")
    rejected = automation_client.post(
        "/api/v1/automations", json=past
    )
    assert rejected.status_code == 422
    assert rejected.json()["code"] == "RUN_AT_NOT_FUTURE"

    wrong_offset = dict(payload, run_at="2026-01-05T10:00:00+00:00")
    rejected_offset = automation_client.post(
        "/api/v1/automations", json=wrong_offset
    )
    assert rejected_offset.status_code == 422
    assert rejected_offset.json()["code"] == "INVALID_RUN_AT"

    extra = automation_client.post(
        "/api/v1/automations",
        json=dict(payload, owner="other"),
    )
    assert extra.status_code == 422
    assert extra.json()["code"] == "VALIDATION_ERROR"


def test_due_scan_creates_queued_task_once_and_collapses_missed_runs(
    automation_client,
):
    client = automation_client
    payload = recurring_payload(
        timezone="UTC", cron="0 9 * * *"
    )
    created = create_automation(client, payload)
    automation_id = created["automation_id"]

    set_clock(client, datetime(2026, 1, 7, 10, 0, tzinfo=timezone.utc))
    summary = scan(client)
    assert summary.created == 1
    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert detail["automation"]["next_run_at"] == "2026-01-08T09:00:00Z"
    assert len(detail["runs"]) == 1
    run = detail["runs"][0]
    assert run["result"] == "created"
    assert run["scheduled_at"] == "2026-01-05T09:00:00Z"
    assert run["fired_at"] == "2026-01-07T10:00:00Z"
    assert run["goal"] == payload["goal"]
    assert run["acceptance_criteria"] == payload["acceptance_criteria"]
    assert run["input_template_id"] == payload["input_template_id"]
    assert run["task"]["status"] == "queued"

    with client.app.state.task_service.session_factory() as database:
        task = database.get(TaskRecord, run["task_id"])
        assert task is not None
        assert task.status == "queued"
        assert task.goal == payload["goal"]
        assert task.input_template_id == payload["input_template_id"]

    assert scan(client).processed == 0
    with client.app.state.task_service.session_factory() as database:
        identity = current_user_id(client)
        assert len(
            list(
                database.scalars(
                    select(TaskRecord).where(
                        TaskRecord.owner_identity == identity
                    )
                )
            )
        ) == 1
        assert (
            len(
                list(
                    database.scalars(
                        select(AutomationRunRecord).where(
                            AutomationRunRecord.automation_id
                            == automation_id
                        )
                    )
                )
            )
            == 1
        )


def test_automation_task_runs_through_the_existing_mock_scheduler(
    automation_client,
):
    client = automation_client
    created = create_automation(
        client,
        recurring_payload(
            name="Automation 贯通任务",
            timezone="UTC",
            cron="0 9 * * *",
        ),
    )
    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    assert scan(client).created == 1
    detail = client.get(
        f"/api/v1/automations/{created['automation_id']}"
    ).json()["data"]
    task_id = detail["runs"][0]["task_id"]
    task_service = client.app.state.task_service
    del task_service._claim_next_sync
    task_service.notify()

    task_detail = None
    for _ in range(200):
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200, response.text
        task_detail = response.json()["data"]
        if task_detail["status"] in {"succeeded", "failed", "interrupted"}:
            break
        time.sleep(0.025)
    assert task_detail is not None
    assert task_detail["status"] == "succeeded"
    assert task_detail["run"]["usage"]["source"] == "mock_test_data"

    refreshed = client.get(
        f"/api/v1/automations/{created['automation_id']}"
    ).json()["data"]
    assert refreshed["runs"][0]["task"]["status"] == "succeeded"


def test_overlap_skip_interrupted_resolution_and_next_run(
    automation_client,
):
    client = automation_client
    payload = recurring_payload(timezone="UTC", cron="0 9 * * *")
    created = create_automation(client, payload)
    automation_id = created["automation_id"]

    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    assert scan(client).created == 1
    set_clock(client, datetime(2026, 1, 6, 10, 0, tzinfo=timezone.utc))
    assert scan(client).skipped == 1

    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert detail["blocking"]["task_status"] == "queued"
    runs = detail["runs"]
    assert [item["result"] for item in runs] == ["skipped", "created"]
    assert runs[0]["task_id"] is None
    first_task_id = runs[1]["task_id"]

    with client.app.state.task_service.session_factory.begin() as database:
        task = database.get(TaskRecord, first_task_id)
        assert task is not None
        task.status = "succeeded"

    set_clock(client, datetime(2026, 1, 7, 10, 0, tzinfo=timezone.utc))
    assert scan(client).created == 1
    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    second_created = next(
        item
        for item in detail["runs"]
        if item["result"] == "created"
        and item["task_id"] != first_task_id
    )
    second_task_id = second_created["task_id"]

    with client.app.state.task_service.session_factory.begin() as database:
        task = database.get(TaskRecord, second_task_id)
        assert task is not None
        task.status = "interrupted"
        task.resource_cleanup_confirmed = False

    set_clock(client, datetime(2026, 1, 8, 10, 0, tzinfo=timezone.utc))
    assert scan(client).skipped == 1
    before_resolve = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert before_resolve["blocking"]["task_id"] == second_task_id

    invalid = client.post(
        f"/api/v1/automations/{automation_id}/runs/"
        f"{second_created['run_id']}/resolve-overlap",
        json={"confirmed_stopped": False, "resolution_note": "已检查"},
    )
    assert invalid.status_code == 422

    resolved = client.post(
        f"/api/v1/automations/{automation_id}/runs/"
        f"{second_created['run_id']}/resolve-overlap",
        json={
            "confirmed_stopped": True,
            "resolution_note": "已人工核对进程和容器均不存在",
        },
    )
    assert resolved.status_code == 200, resolved.text
    first_resolution = resolved.json()["data"]
    assert first_resolution["resolved_by"] == current_user_id(client)
    assert first_resolution["overlap_resolved_at"]

    repeated = client.post(
        f"/api/v1/automations/{automation_id}/runs/"
        f"{second_created['run_id']}/resolve-overlap",
        json={
            "confirmed_stopped": True,
            "resolution_note": "不应覆盖第一次说明",
        },
    ).json()["data"]
    assert repeated["resolution_note"] == first_resolution["resolution_note"]
    assert repeated["overlap_resolved_at"] == first_resolution[
        "overlap_resolved_at"
    ]

    set_clock(client, datetime(2026, 1, 9, 10, 0, tzinfo=timezone.utc))
    assert scan(client).created == 1
    with client.app.state.task_service.session_factory() as database:
        task = database.get(TaskRecord, second_task_id)
        assert task is not None
        assert task.status == "interrupted"


def test_resolve_rejects_running_and_skipped_records(
    automation_client,
):
    client = automation_client
    created = create_automation(
        client, recurring_payload(timezone="UTC", cron="0 9 * * *")
    )
    automation_id = created["automation_id"]
    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    assert scan(client).created == 1
    runs = client.get(
        f"/api/v1/automations/{automation_id}/runs"
    ).json()["data"]["runs"]
    created_run = runs[0]

    running = client.post(
        f"/api/v1/automations/{automation_id}/runs/"
        f"{created_run['run_id']}/resolve-overlap",
        json={"confirmed_stopped": True, "resolution_note": "已检查"},
    )
    assert running.status_code == 409
    assert running.json()["code"] == "TASK_NOT_INTERRUPTED"

    set_clock(client, datetime(2026, 1, 6, 10, 0, tzinfo=timezone.utc))
    assert scan(client).skipped == 1
    skipped_run = client.get(
        f"/api/v1/automations/{automation_id}/runs"
    ).json()["data"]["runs"][0]
    assert skipped_run["result"] == "skipped"
    rejected = client.post(
        f"/api/v1/automations/{automation_id}/runs/"
        f"{skipped_run['run_id']}/resolve-overlap",
        json={"confirmed_stopped": True, "resolution_note": "已检查"},
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "OVERLAP_NOT_RESOLVABLE"


def test_trigger_rolls_back_when_template_disappears(
    automation_client, monkeypatch
):
    client = automation_client
    created = create_automation(
        client, recurring_payload(timezone="UTC", cron="0 9 * * *")
    )
    automation_id = created["automation_id"]
    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    catalog = client.app.state.task_service.templates
    original_get = catalog.get

    def missing(_template_id):
        raise KeyError("template disappeared")

    monkeypatch.setattr(catalog, "get", missing)
    summary = scan(client)
    assert summary.failed == 1
    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert detail["automation"]["next_run_at"] == "2026-01-05T09:00:00Z"
    assert detail["runs"] == []
    with client.app.state.task_service.session_factory() as database:
        identity = current_user_id(client)
        assert list(
            database.scalars(
                select(TaskRecord).where(
                    TaskRecord.owner_identity == identity
                )
            )
        ) == []
        assert (
            list(
                database.scalars(
                    select(AutomationRunRecord).where(
                        AutomationRunRecord.automation_id
                        == automation_id
                    )
                )
            )
            == []
        )

    monkeypatch.setattr(catalog, "get", original_get)
    assert scan(client).created == 1


@pytest.mark.parametrize("failure_target", ["task", "run", "next_run"])
def test_each_trigger_write_failure_rolls_back_all_three_records(
    automation_client, monkeypatch, failure_target
):
    client = automation_client
    created = create_automation(
        client, recurring_payload(timezone="UTC", cron="0 9 * * *")
    )
    automation_id = created["automation_id"]
    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    service = client.app.state.automation_service
    task_service = client.app.state.task_service

    if failure_target == "task":
        target = task_service
        attribute = "create_queued_task_in_session"
    elif failure_target == "run":
        target = service
        attribute = "_add_run"
    else:
        target = service
        attribute = "_advance_schedule"
    original = getattr(target, attribute)

    def fail(*_args, **_kwargs):
        raise RuntimeError("injected write failure")

    monkeypatch.setattr(target, attribute, fail)
    assert scan(client).failed == 1
    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert detail["automation"]["next_run_at"] == "2026-01-05T09:00:00Z"
    assert detail["runs"] == []
    with task_service.session_factory() as database:
        identity = current_user_id(client)
        assert list(
            database.scalars(
                select(TaskRecord).where(
                    TaskRecord.owner_identity == identity
                )
            )
        ) == []
        assert (
            list(
                database.scalars(
                    select(AutomationRunRecord).where(
                        AutomationRunRecord.automation_id
                        == automation_id
                    )
                )
            )
            == []
        )

    monkeypatch.setattr(target, attribute, original)
    assert scan(client).created == 1


def test_edit_of_content_preserves_an_overdue_next_run(
    automation_client,
):
    client = automation_client
    created = create_automation(
        client, recurring_payload(timezone="UTC", cron="0 9 * * *")
    )
    automation_id = created["automation_id"]
    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    edited = client.put(
        f"/api/v1/automations/{automation_id}",
        json=recurring_payload(
            name="仅修改名称",
            timezone="UTC",
            cron="0 9 * * *",
        ),
    ).json()["data"]
    assert edited["revision"] == 2
    assert edited["next_run_at"] == "2026-01-05T09:00:00Z"
    assert scan(client).created == 1


def test_processed_once_requires_new_time_before_reenable(
    automation_client,
):
    client = automation_client
    once_payload = recurring_payload(
        type="once",
        timezone="UTC",
        cron=None,
        run_at="2026-01-05T09:30:00+00:00",
    )
    created = create_automation(client, once_payload)
    automation_id = created["automation_id"]
    set_clock(client, datetime(2026, 1, 5, 10, 0, tzinfo=timezone.utc))
    assert scan(client).created == 1
    detail = client.get(
        f"/api/v1/automations/{automation_id}"
    ).json()["data"]
    assert detail["automation"]["enabled"] is False
    assert detail["automation"]["next_run_at"] is None

    content_edit = client.put(
        f"/api/v1/automations/{automation_id}",
        json=dict(once_payload, name="只修改旧计划名称"),
    )
    assert content_edit.status_code == 200, content_edit.text
    assert content_edit.json()["data"]["revision"] == 2

    rejected = client.post(
        f"/api/v1/automations/{automation_id}/enable"
    )
    assert rejected.status_code == 409
    assert rejected.json()["code"] == "ONCE_RUN_AT_EXPIRED"

    new_time = dict(once_payload, run_at="2026-01-06T09:30:00+00:00")
    updated = client.put(
        f"/api/v1/automations/{automation_id}", json=new_time
    ).json()["data"]
    assert updated["enabled"] is False
    assert updated["next_run_at"] is None
    assert updated["revision"] == 3
    enabled = client.post(
        f"/api/v1/automations/{automation_id}/enable"
    ).json()["data"]
    assert enabled["enabled"] is True
    assert enabled["next_run_at"] == "2026-01-06T09:30:00Z"
    assert enabled["revision"] == 4


def test_run_history_cursor_is_stable_and_bound_to_automation(
    automation_client,
):
    client = automation_client
    first = create_automation(client)
    second = create_automation(
        client, recurring_payload(name="第二个计划")
    )
    base = datetime(2026, 1, 5, tzinfo=timezone.utc)
    with client.app.state.task_service.session_factory.begin() as database:
        for index in range(5):
            database.add(
                AutomationRunRecord(
                    id=str(uuid.uuid4()),
                    automation_id=first["automation_id"],
                    scheduled_at=base + timedelta(days=index),
                    fired_at=base + timedelta(days=index),
                    result="skipped",
                    task_id=None,
                    reason="test skip",
                    revision=1,
                    goal_snapshot="goal",
                    acceptance_criteria_snapshot="",
                    input_template_id_snapshot=None,
                    overlap_resolved_at=None,
                    resolved_by=None,
                    resolution_note=None,
                )
            )

    page_one = client.get(
        f"/api/v1/automations/{first['automation_id']}/runs",
        params={"limit": 2},
    ).json()["data"]
    assert len(page_one["runs"]) == 2
    assert page_one["next_cursor"]
    page_two = client.get(
        f"/api/v1/automations/{first['automation_id']}/runs",
        params={"limit": 2, "cursor": page_one["next_cursor"]},
    ).json()["data"]
    assert len(page_two["runs"]) == 2
    assert page_two["runs"][0]["scheduled_at"] < page_one["runs"][-1][
        "scheduled_at"
    ]
    assert {
        item["run_id"] for item in page_two["runs"]
    }.isdisjoint({item["run_id"] for item in page_one["runs"]})

    invalid = client.get(
        f"/api/v1/automations/{second['automation_id']}/runs",
        params={"cursor": page_one["next_cursor"]},
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "INVALID_CURSOR"


def test_automation_visibility_is_scoped_to_server_identity(
    automation_client,
):
    client = automation_client
    other_id = str(uuid.uuid4())
    company_id = client.get("/api/v1/auth/me").json()["data"]["user"][
        "company_id"
    ]
    with client.app.state.task_service.session_factory.begin() as database:
        database.add(
            AutomationRecord(
                id=other_id,
                company_id=company_id,
                owner_identity="another-user",
                name="不可见计划",
                goal="secret",
                acceptance_criteria="",
                input_template_id=None,
                revision=1,
                type="recurring",
                timezone="UTC",
                run_at=None,
                cron="0 9 * * *",
                enabled=True,
                next_run_at=datetime(
                    2026, 1, 6, 9, tzinfo=timezone.utc
                ).replace(tzinfo=None),
                overlap_policy="skip",
                created_at=datetime(2026, 1, 5),
                updated_at=datetime(2026, 1, 5),
            )
        )
    response = client.get(
        f"/api/v1/automations/{other_id}"
    )
    assert response.status_code == 404
    assert response.json()["code"] == "AUTOMATION_NOT_FOUND"
    assert client.get("/api/v1/automations").json()["data"][
        "automations"
    ] == []
