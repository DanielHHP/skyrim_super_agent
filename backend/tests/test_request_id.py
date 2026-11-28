import json


def test_request_id_is_authoritative_and_logged(client, stdout_logs):
    response = client.get(
        "/api/v1/health/live",
        headers={"X-Request-ID": "client-forged-value"},
    )
    request_id = response.headers["X-Request-ID"]

    assert request_id != "client-forged-value"
    assert response.json()["request_id"] == request_id

    records = [
        json.loads(line)
        for line in stdout_logs.readouterr().out.splitlines()
        if line.strip()
    ]
    request_records = [
        record
        for record in records
        if record.get("request_id") == request_id
    ]

    assert len(request_records) == 1
    record = request_records[0]
    for field in (
        "timestamp",
        "level",
        "service",
        "method",
        "path",
        "status_code",
        "duration_ms",
        "request_id",
    ):
        assert field in record
    assert record["path"] == "/api/v1/health/live"
    assert record["status_code"] == 200


def test_request_ids_are_unique(client):
    first = client.get("/api/v1/health/live").headers["X-Request-ID"]
    second = client.get("/api/v1/health/live").headers["X-Request-ID"]

    assert first != second
