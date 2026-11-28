from fastapi.testclient import TestClient

from app.main import create_app


def test_live_does_not_require_database(client):
    response = client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json()["code"] == "OK"
    assert response.json()["data"] == {"status": "alive"}


def test_ready_when_database_is_available(client):
    response = client.get("/api/v1/health/ready")

    assert response.status_code == 200
    assert response.json()["data"] == {
        "status": "ready",
        "database": "up",
    }


def test_ready_returns_safe_503_when_database_is_unavailable(db_down):
    with TestClient(
        create_app(),
        raise_server_exceptions=False,
    ) as test_client:
        response = test_client.get("/api/v1/health/ready")

    assert response.status_code == 503
    assert response.json()["code"] == "DEPENDENCY_UNAVAILABLE"
    assert response.json()["data"] == {
        "status": "not_ready",
        "database": "down",
    }
    assert "127.0.0.1" not in response.text
    assert "Traceback" not in response.text


def test_app_starts_and_live_works_when_database_is_unavailable(db_down):
    with TestClient(create_app()) as test_client:
        response = test_client.get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json()["data"] == {"status": "alive"}
