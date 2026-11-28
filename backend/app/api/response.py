from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse


def request_id_of(request: Request) -> str:
    return str(request.scope.get("state", {}).get("request_id", ""))


def respond(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    data: Any | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "code": code,
            "message": message,
            "data": {} if data is None else data,
            "request_id": request_id_of(request),
        },
    )


def ok(request: Request, data: Any | None = None) -> JSONResponse:
    return respond(request, 200, "OK", "success", data)
