from sqlalchemy import select

from app.db.models import SkillRecord


def test_skill_crud_soft_delete_and_content_is_not_executed(client):
    content = (
        "# 工作说明\n\n"
        "<script>window.__skillExecuted = true</script>\n\n"
        "只作为文本保存。"
    )
    created = client.post(
        "/api/v1/skills",
        json={
            "name": "内容审阅规范",
            "description": "保留来源并标注不确定性",
            "content": content,
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["request_id"] == created.headers["X-Request-ID"]
    skill_id = body["data"]["skill_id"]
    assert body["data"]["content"] == content

    listing = client.get("/api/v1/skills")
    assert listing.status_code == 200
    item = next(
        row
        for row in listing.json()["data"]["skills"]
        if row["skill_id"] == skill_id
    )
    assert item["name"] == "内容审阅规范"
    assert "content" not in item

    detail = client.get(f"/api/v1/skills/{skill_id}")
    assert detail.status_code == 200
    assert detail.json()["data"]["content"] == content

    updated = client.put(
        f"/api/v1/skills/{skill_id}",
        json={
            "name": "内容审阅规范 v2",
            "description": "更新后的说明",
            "content": "新的工作步骤。",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["content"] == "新的工作步骤。"

    deleted = client.delete(f"/api/v1/skills/{skill_id}")
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] is True
    assert client.get(f"/api/v1/skills/{skill_id}").status_code == 404
    assert all(
        row["skill_id"] != skill_id
        for row in client.get("/api/v1/skills").json()["data"]["skills"]
    )

    with client.app.state.skill_service.session_factory() as database:
        record = database.scalar(
            select(SkillRecord).where(SkillRecord.id == skill_id)
        )
        assert record is not None
        assert record.deleted_at is not None
        assert record.deleted_by == "local-dev-user"


def test_skill_validation_limits_and_safe_missing_errors(client):
    blank = client.post(
        "/api/v1/skills",
        json={"name": " ", "description": "", "content": "x"},
    )
    assert blank.status_code == 422
    assert blank.json()["code"] == "SKILL_NAME_REQUIRED"

    too_large = client.post(
        "/api/v1/skills",
        json={
            "name": "超限",
            "description": "",
            "content": "x" * (200 * 1024 + 1),
        },
    )
    assert too_large.status_code == 422
    assert too_large.json()["code"] == "SKILL_CONTENT_TOO_LONG"

    unknown = client.get(
        "/api/v1/skills/00000000-0000-0000-0000-000000000000"
    )
    assert unknown.status_code == 404
    assert unknown.json()["code"] == "SKILL_NOT_FOUND"

    owner_spoof = client.post(
        "/api/v1/skills",
        json={
            "name": "越权",
            "description": "",
            "content": "x",
            "owner_identity": "another-user",
        },
    )
    assert owner_spoof.status_code == 422
