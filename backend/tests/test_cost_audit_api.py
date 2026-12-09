import json
import time
import uuid
from decimal import Decimal

from sqlalchemy import func, select

from app.cost_audit.errors import CostAuditError
from app.db.models import (
    ChatMessageRecord,
    ChatRunRecord,
    QuotaReservationRecord,
    RunUsageRecord,
    SecurityAuditRecord,
)
from app.security.sensitive import SensitiveSegmentBuffer, scan_sensitive


def create_chat_session(client) -> str:
    response = client.post("/api/v1/chat/sessions", json={})
    assert response.status_code == 200, response.text
    return response.json()["data"]["session_id"]


def ensure_unlimited_quota(client) -> None:
    current = client.get("/api/v1/cost/quota").json()["data"]
    if current["unlimited"]:
        return
    response = client.put(
        "/api/v1/admin/cost/quotas/local-dev-user",
        json={
            "unlimited": True,
            "limit_tokens": None,
            "expected_version": current["version"],
        },
    )
    assert response.status_code == 200, response.text


def test_sensitive_input_is_blocked_before_persistence_and_runtime(
    client, monkeypatch
):
    session_id = create_chat_session(client)
    service = client.app.state.chat_service
    submitted: list[str] = []
    original_submit = service.runtime.submit

    async def capture_submit(request):
        submitted.append(request.goal)
        return await original_submit(request)

    monkeypatch.setattr(service.runtime, "submit", capture_submit)
    response = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "请读取 password = secret-test-value"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "SENSITIVE_INPUT"
    assert "secret-test-value" not in response.text
    assert submitted == []
    with service.session_factory() as database:
        assert (
            database.scalar(
                select(func.count(ChatMessageRecord.id)).where(
                    ChatMessageRecord.session_id == session_id
                )
            )
            == 0
        )
        assert (
            database.scalar(
                select(func.count(ChatRunRecord.id)).where(
                    ChatRunRecord.session_id == session_id
                )
            )
            == 0
        )
        blocked = database.scalar(
            select(SecurityAuditRecord)
            .where(
                SecurityAuditRecord.action
                == "security.sensitive_input.blocked"
            )
            .order_by(SecurityAuditRecord.created_at.desc())
        )
        assert blocked is not None
        assert "secret-test-value" not in json.dumps(
            blocked.metadata_json, ensure_ascii=False
        )


def test_chat_route_and_usage_are_settled_as_mock_without_fake_price(client):
    ensure_unlimited_quota(client)
    session_id = create_chat_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "帮我整理本月的会员提醒规则"},
    )
    assert sent.status_code == 200
    for _ in range(100):
        history = client.get(
            f"/api/v1/chat/sessions/{session_id}/messages"
        ).json()["data"]
        if history["messages"] and history["messages"][-1]["status"] == "succeeded":
            break
        time.sleep(0.03)
    assistant = history["messages"][-1]
    assert assistant["route"]["selected_cli"] == "mock"
    assert assistant["route"]["selected_model"] == "mock-standard"
    assert assistant["route"]["quota"]["status"] == "settled"
    assert assistant["normalized_usage"]["input_tokens"] == 12
    assert assistant["normalized_usage"]["output_tokens"] == 34
    assert assistant["normalized_usage"]["total_tokens"] == 46
    assert assistant["normalized_usage"]["is_mock"] is True
    assert assistant["normalized_usage"]["estimated_cost"] is None
    assert assistant["normalized_usage"]["model_match_status"] == "requested_only"

    summary = client.get(
        "/api/v1/cost/usage",
        params={"group_by": "run_kind"},
    )
    assert summary.status_code == 200
    mock_entry = next(
        item
        for item in summary.json()["data"]["entries"]
        if item["group"] == "chat"
    )
    assert mock_entry["known_token_subtotal"] >= 46
    assert mock_entry["mock_count"] >= 1


def test_rule_selection_and_price_snapshot_are_deterministic(client):
    existing_models = client.get(
        "/api/v1/admin/cost/models"
    ).json()["data"]["models"]
    existing = next(
        (
            item
            for item in existing_models
            if item["cli_id"] == "mock"
            and item["model_id"] == "mock-economy"
        ),
        None,
    )
    if existing is None:
        created = client.post(
            "/api/v1/admin/cost/models",
            json={
                "cli_id": "mock",
                "model_id": "mock-economy",
                "tier": "economy",
                "supported_task_types": ["chat"],
                "supported_data_scopes": [],
                "supported_environments": ["local"],
                "admin_order": 1,
                "enabled": True,
                "supports_model_selection": True,
            },
        )
        assert created.status_code == 200, created.text
        candidate_id = created.json()["data"]["candidate_id"]
    else:
        candidate_id = existing["candidate_id"]
    price_version = f"test-cny-{uuid.uuid4().hex[:10]}"
    priced = client.post(
        f"/api/v1/admin/cost/models/{candidate_id}/prices",
        json={
            "currency": "CNY",
            "input_price": "2",
            "output_price": "3",
            "unit_tokens": 1_000_000,
            "effective_at": "2026-01-01T00:00:00Z",
            "version": price_version,
            "source": "automated-test",
            "billing_semantics": {
                "input": "normalized_non_cached_input",
                "output": "non_reasoning_output_only",
            },
        },
    )
    assert priced.status_code == 200, priced.text
    rules = client.get("/api/v1/admin/cost/rules").json()["data"]["rules"]
    chat_rule = next(item for item in rules if item["task_type"] == "chat")
    changed = client.put(
        "/api/v1/admin/cost/rules/chat",
        json={
            "default_tier": "economy",
            "allowed_tiers": ["economy"],
            "default_chat_candidate_id": candidate_id,
            "allow_user_model_selection": False,
            "expected_version": int(chat_rule["rule_version"].split("-v")[-1]),
        },
    )
    assert changed.status_code == 200, changed.text
    ensure_unlimited_quota(client)
    session_id = create_chat_session(client)
    sent = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "按经济档规则运行"},
    )
    assert sent.status_code == 200
    for _ in range(100):
        history = client.get(
            f"/api/v1/chat/sessions/{session_id}/messages"
        ).json()["data"]
        if history["messages"] and history["messages"][-1]["status"] == "succeeded":
            break
        time.sleep(0.03)
    route = history["messages"][-1]["route"]
    usage = history["messages"][-1]["normalized_usage"]
    assert route["selected_model"] == "mock-economy"
    assert route["selected_tier"] == "economy"
    assert usage["estimated_currency"] == "CNY"
    assert Decimal(usage["estimated_cost"]) == Decimal("0.000126")
    assert usage["price_version"] == price_version
    current = client.get("/api/v1/admin/cost/rules").json()["data"][
        "rules"
    ]
    chat_rule = next(item for item in current if item["task_type"] == "chat")
    client.put(
        "/api/v1/admin/cost/rules/chat",
        json={
            "default_tier": "standard",
            "allowed_tiers": ["standard", "high"],
            "default_chat_candidate_id": None,
            "allow_user_model_selection": False,
            "expected_version": int(chat_rule["rule_version"].split("-v")[-1]),
        },
    )


def test_quota_allows_only_one_competing_reservation(client):
    ensure_unlimited_quota(client)
    own = client.get("/api/v1/cost/quota").json()["data"]
    limited = client.put(
        "/api/v1/admin/cost/quotas/local-dev-user",
        json={
            "unlimited": False,
            "limit_tokens": (
                own["settled_tokens"] + own["reserved_tokens"] + 5_000
            ),
            "expected_version": own["version"],
        },
    )
    assert limited.status_code == 200, limited.text
    service = client.app.state.chat_service
    first_run_id = str(uuid.uuid4())
    second_run_id = str(uuid.uuid4())
    with service.session_factory.begin() as database:
        first = service.cost_audit.admit_run_sync(
            database,
            company_id=own["company_id"],
            user_id=service.identity,
            run_kind="chat",
            platform_run_id=first_run_id,
            task_type="chat",
            adapter="mock",
            environment="local",
            request_id="quota-test-1",
        )
    assert first.platform_run_id == first_run_id
    try:
        with service.session_factory.begin() as database:
            service.cost_audit.admit_run_sync(
                database,
                company_id=own["company_id"],
                user_id=service.identity,
                run_kind="chat",
                platform_run_id=second_run_id,
                task_type="chat",
                adapter="mock",
                environment="local",
                request_id="quota-test-2",
            )
    except CostAuditError as exc:
        assert exc.code == "TOKEN_QUOTA_EXCEEDED"
    else:
        raise AssertionError("the second reservation should be rejected")
    with service.session_factory() as database:
        reservations = list(
            database.scalars(
                select(QuotaReservationRecord).where(
                    QuotaReservationRecord.platform_run_id == first_run_id
                )
            )
        )
        assert len(reservations) == 1
        assert reservations[0].status == "reserved"
    current = client.get("/api/v1/cost/quota").json()["data"]
    client.put(
        "/api/v1/admin/cost/quotas/local-dev-user",
        json={
            "unlimited": True,
            "limit_tokens": None,
            "expected_version": current["version"],
        },
    )


def test_admin_reconciliation_and_audit_are_idempotent(client):
    ensure_unlimited_quota(client)
    own = client.get("/api/v1/cost/quota").json()["data"]
    session_id = create_chat_session(client)
    service = client.app.state.chat_service
    reserved = service._reserve_run_sync(session_id, "待人工核对运行")
    with service.session_factory.begin() as database:
        service.cost_audit.mark_unknown_sync(
            database,
            company_id=own["company_id"],
            run_kind="chat",
            platform_run_id=reserved.run_id,
            reason="test_runtime_lost",
        )
    listing = client.get(
        "/api/v1/admin/cost/reservations",
        params={"status": "unknown"},
    )
    assert listing.status_code == 200, listing.text
    item = next(
        row
        for row in listing.json()["data"]["reservations"]
        if row["platform_run_id"] == reserved.run_id
    )
    key = f"manual-test-{reserved.run_id}"
    payload = {
        "action": "settle",
        "final_tokens": 123,
        "evidence": "运行时日志证明发生了调用，测试记录",
        "idempotency_key": key,
        "expected_version": item["reservation_version"],
    }
    first = client.post(
        f"/api/v1/admin/cost/reservations/{item['reservation_id']}/resolve",
        json=payload,
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["status"] == "settled"
    assert first.json()["data"]["settlement_source"] == "manual_reconciled"
    repeated = client.post(
        f"/api/v1/admin/cost/reservations/{item['reservation_id']}/resolve",
        json=payload,
    )
    assert repeated.status_code == 200
    assert repeated.json()["data"]["final_tokens"] == 123
    audit = client.get(
        "/api/v1/admin/cost/audit",
        params={"action": "cost.reservation.reconcile"},
    )
    assert audit.status_code == 200
    assert any(
        row["resource_id"] == item["reservation_id"]
        for row in audit.json()["data"]["events"]
    )


def test_quota_block_keeps_chat_unsaved_and_task_queued_without_run(client):
    ensure_unlimited_quota(client)
    current = client.get("/api/v1/cost/quota").json()["data"]
    exhausted_limit = (
        current["settled_tokens"] + current["reserved_tokens"]
    )
    blocked = client.put(
        "/api/v1/admin/cost/quotas/local-dev-user",
        json={
            "unlimited": False,
            "limit_tokens": exhausted_limit,
            "expected_version": current["version"],
        },
    )
    assert blocked.status_code == 200, blocked.text
    session_id = create_chat_session(client)
    chat = client.post(
        f"/api/v1/chat/sessions/{session_id}/messages",
        json={"content": "额度不足时不应保存这条消息"},
    )
    assert chat.status_code == 429
    assert chat.json()["code"] == "TOKEN_QUOTA_EXCEEDED"
    history = client.get(
        f"/api/v1/chat/sessions/{session_id}/messages"
    ).json()["data"]
    assert history["messages"] == []

    task = client.post(
        "/api/v1/tasks",
        json={"goal": "额度不足时保持排队"},
    )
    assert task.status_code == 200, task.text
    task_id = task.json()["data"]["task_id"]
    for _ in range(40):
        detail = client.get(f"/api/v1/tasks/{task_id}").json()["data"]
        if detail["status"] == "queued" and not detail["run"]:
            break
        time.sleep(0.03)
    assert detail["status"] == "queued"
    assert detail["run"] is None
    with client.app.state.chat_service.session_factory() as database:
        run_count = database.scalar(
            select(func.count(ChatRunRecord.id)).where(
                ChatRunRecord.session_id == session_id
            )
        )
        assert run_count == 0

    current = client.get("/api/v1/cost/quota").json()["data"]
    restored = client.put(
        "/api/v1/admin/cost/quotas/local-dev-user",
        json={
            "unlimited": True,
            "limit_tokens": None,
            "expected_version": current["version"],
        },
    )
    assert restored.status_code == 200


def test_sensitive_scanner_cases_and_cross_chunk_redaction():
    assert scan_sensitive("普通需求说明可以继续").blocked is False
    assert scan_sensitive("password = secret-test-value").blocked is True
    assert scan_sensitive("api_key: sk-ABCDEFGHIJKLMNOP1234").blocked is True
    assert scan_sensitive("token=[REDACTED]").blocked is False
    buffer = SensitiveSegmentBuffer(max_bytes=64 * 1024)
    assert buffer.feed("前缀 sk-ABCDEFGH") == []
    emitted = buffer.feed("IJKLMNOP1234 后缀\n后续正常文本")
    assert "sk-ABCDEFGHIJKLMNOP1234" not in "".join(emitted)
    assert "[REDACTED]" in "".join(emitted)
    assert buffer.flush() == ["后续正常文本"]
