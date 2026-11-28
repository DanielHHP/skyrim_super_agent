from fastapi.testclient import TestClient

from app.main import create_app


def make_client() -> TestClient:
    app = create_app()

    @app.get("/boom")
    def boom():
        raise RuntimeError("secret-detail-xyz")

    @app.get("/needs-int")
    def needs_int(n: int):
        return {"n": n}

    return TestClient(app, raise_server_exceptions=False)


def assert_error_response(response, status_code: int, code: str) -> None:
    body = response.json()

    assert response.status_code == status_code
    assert set(body) == {"code", "message", "data", "request_id"}
    assert body["code"] == code
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert "Traceback" not in response.text
    assert "secret-detail-xyz" not in response.text


def test_not_found_uses_common_response(client):
    assert_error_response(
        client.get("/api/v1/unknown"),
        404,
        "NOT_FOUND",
    )


def test_validation_error_uses_common_response():
    assert_error_response(
        make_client().get("/needs-int?n=not-an-integer"),
        422,
        "VALIDATION_ERROR",
    )


def test_unhandled_error_hides_details_and_keeps_request_id():
    assert_error_response(
        make_client().get("/boom"),
        500,
        "INTERNAL_ERROR",
    )
