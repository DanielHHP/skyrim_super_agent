from __future__ import annotations

from fastapi import APIRouter, Body, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.response import ok
from app.security.errors import AuthServiceError
from app.security.service import AuthService

router = APIRouter(prefix="/auth")


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    organization: str
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str
    new_password: str


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _service(request: Request) -> AuthService:
    return request.app.state.auth_service


@router.post("/login")
async def login(
    request: Request, payload: LoginRequest
) -> JSONResponse:
    service = _service(request)
    origin = request.headers.get("origin")
    if not service.origin_allowed(origin):
        raise AuthServiceError(
            403, "ORIGIN_REJECTED", "request origin is not trusted"
        )
    client_key = request.client.host if request.client else "unknown"
    result = await _run_login(
        service,
        organization=payload.organization,
        username=payload.username,
        password=payload.password,
        client_key=client_key,
    )
    try:
        agent_service = request.app.state.agent_service
        await agent_service.ensure_super_agent(owner_identity=result.principal.user_id)
    except Exception:
        pass
    response = ok(
        request,
        {
            "user": {
                "user_id": result.principal.user_id,
                "username": result.principal.username,
                "display_name": result.principal.display_name,
                "company_role": result.principal.company_role,
            },
            "company": {
                "company_id": result.principal.company_id,
                "slug": result.principal.company_slug,
            },
            "csrf_token": result.csrf_token,
        },
    )
    response.set_cookie(
        service.settings.auth_session_cookie,
        result.token,
        max_age=service.settings.auth_session_absolute_seconds,
        path="/",
        httponly=True,
        secure=service.settings.auth_cookie_secure,
        samesite="lax",
    )
    return response


@router.post("/logout")
async def logout(
    request: Request,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    service = _service(request)
    principal = request.state.principal
    await _run_logout(service, principal)
    response = ok(request, {"logged_out": True})
    response.delete_cookie(
        service.settings.auth_session_cookie,
        path="/",
        secure=service.settings.auth_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/me")
async def me(request: Request) -> JSONResponse:
    service = _service(request)
    return ok(
        request,
        await _run_me(
            service,
            request.state.principal,
            request.state.auth_token,
        ),
    )


@router.post("/password")
async def change_password(
    request: Request, payload: ChangePasswordRequest
) -> JSONResponse:
    service = _service(request)
    await _run_password(
        service,
        request.state.principal,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )
    return ok(request, {"password_changed": True, "login_required": True})


async def _run_login(service: AuthService, **kwargs):
    import asyncio

    return await asyncio.to_thread(service.login, **kwargs)


async def _run_logout(service: AuthService, principal) -> None:
    import asyncio

    await asyncio.to_thread(service.logout, principal)


async def _run_me(service: AuthService, principal, token: str):
    import asyncio

    return await asyncio.to_thread(service.me, principal, token)


async def _run_password(service: AuthService, principal, **kwargs) -> None:
    import asyncio

    await asyncio.to_thread(
        service.change_password, principal, **kwargs
    )
