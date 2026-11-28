import json
import logging
import time
import uuid

from starlette.types import ASGIApp, Message, Receive, Scope, Send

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
