import json
import logging
import time
import uuid
import asyncio

from sqlalchemy.exc import SQLAlchemyError
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.security.context import (
    reset_current_principal,
    reset_current_request_id,
    set_current_principal,
    set_current_request_id,
)

access_log = logging.getLogger("superagent.access")
app_log = logging.getLogger("superagent.app")


class RequestContextMiddleware:
    """Create the trusted request ID and add it to the response, JSON and logs."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(
        self, scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        request_id = uuid.uuid4().hex
        scope.setdefault("state", {})["request_id"] = request_id
        started_at = time.perf_counter()
        status_code = 500
        response_started = False
        principal_token = None
        request_id_token = set_current_request_id(request_id)

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, response_started
            if message["type"] == "http.response.start":
                status_code = message["status"]
                response_started = True
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() != b"x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message["headers"] = headers
            await send(message)

        try:
            try:
                auth_response = await self._authenticate(scope)
                if auth_response is not None:
                    body, response_status = auth_response
                    await send_with_request_id(
                        {
                            "type": "http.response.start",
                            "status": response_status,
                            "headers": [
                                (b"content-type", b"application/json"),
                                (
                                    b"content-length",
                                    str(len(body)).encode("ascii"),
                                ),
                            ],
                        }
                    )
                    await send_with_request_id(
                        {"type": "http.response.body", "body": body}
                    )
                    return
                principal = scope.get("state", {}).get("principal")
                if principal is not None:
                    principal_token = set_current_principal(principal)
                await self.app(scope, receive, send_with_request_id)
            except Exception as exc:
                app_log.error(
                    "unhandled error",
                    extra={
                        "error_type": type(exc).__name__,
                        "request_id": request_id,
                    },
                )
                if response_started:
                    raise
                body = json.dumps(
                    {
                        "code": "INTERNAL_ERROR",
                        "message": "internal server error",
                        "data": {},
                        "request_id": request_id,
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
                await send_with_request_id(
                    {
                        "type": "http.response.start",
                        "status": 500,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii")),
                        ],
                    }
                )
                await send_with_request_id(
                    {"type": "http.response.body", "body": body}
                )
        finally:
            if principal_token is not None:
                reset_current_principal(principal_token)
            reset_current_request_id(request_id_token)
            access_log.info(
                "request",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status_code": status_code,
                    "duration_ms": round(
                        (time.perf_counter() - started_at) * 1000
                    ),
                    "request_id": request_id,
                },
            )

    async def _authenticate(
        self, scope: Scope
    ) -> tuple[bytes, int] | None:
        path = str(scope.get("path") or "")
        if (
            not path.startswith("/api/v1/")
            or path in {
                "/api/v1/health/live",
                "/api/v1/health/ready",
                "/api/v1/auth/login",
            }
        ):
            return None
        app = scope.get("app")
        service = getattr(getattr(app, "state", None), "auth_service", None)
        if service is None:
            return self._auth_error(scope, 503, "AUTH_UNAVAILABLE")
        method = str(scope.get("method") or "GET").upper()
        headers = {
            name.decode("latin-1").lower(): value.decode("latin-1")
            for name, value in scope.get("headers", [])
        }
        origin = headers.get("origin")
        if (
            method not in {"GET", "HEAD", "OPTIONS"}
            and not service.origin_allowed(origin)
        ):
            return self._auth_error(scope, 403, "ORIGIN_REJECTED")
        cookie_name = service.settings.auth_session_cookie
        token = _cookie_value(headers.get("cookie", ""), cookie_name)
        if not token:
            return self._auth_error(
                scope, 401, "AUTHENTICATION_REQUIRED"
            )
        try:
            principal = service.validate_session(token)
        except SQLAlchemyError:
            # Background workers can briefly hold database rows while they
            # commit a terminal run. One bounded retry keeps a read-only
            # identity check from surfacing that transient contention.
            await asyncio.sleep(0.03)
            try:
                principal = service.validate_session(token)
            except SQLAlchemyError:
                return self._auth_error(
                    scope, 503, "AUTH_UNAVAILABLE"
                )
        if principal is None:
            return self._auth_error(
                scope, 401, "AUTHENTICATION_REQUIRED"
            )
        if method not in {"GET", "HEAD", "OPTIONS"} and not service.check_csrf(
            token, headers.get("x-csrf-token")
        ):
            return self._auth_error(scope, 403, "CSRF_REJECTED")
        scope.setdefault("state", {}).update(
            {
                "principal": principal,
                "auth_token": token,
            }
        )
        return None

    @staticmethod
    def _auth_error(
        scope: Scope, status_code: int, code: str
    ) -> tuple[bytes, int]:
        body = json.dumps(
            {
                "code": code,
                "message": (
                    "authentication is required"
                    if status_code == 401
                    else "request was rejected"
                    if status_code == 403
                    else "authentication service is unavailable"
                ),
                "data": {},
                "request_id": str(
                    scope.get("state", {}).get("request_id", "")
                ),
            },
            separators=(",", ":"),
        ).encode("utf-8")
        return body, status_code


def _cookie_value(raw: str, name: str) -> str | None:
    for part in raw.split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key == name:
            return value
    return None
