from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.response import ok

router = APIRouter()


class CreateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    display_name: str
    password: str
    company_role: Literal["admin", "member"] = "member"


class UpdateUserRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int
    display_name: str | None = None
    company_role: Literal["admin", "member"] | None = None
    status: Literal["active", "disabled"] | None = None
    password: str | None = None


@router.get("/admin/users")
async def list_users(request: Request) -> JSONResponse:
    service = request.app.state.auth_service
    return ok(
        request,
        await asyncio.to_thread(
            service.list_users, request.state.principal
        ),
    )


@router.post("/admin/users")
async def create_user(
    request: Request, payload: CreateUserRequest
) -> JSONResponse:
    service = request.app.state.auth_service
    data = await asyncio.to_thread(
        service.create_user,
        request.state.principal,
        username=payload.username,
        display_name=payload.display_name,
        password=payload.password,
        company_role=payload.company_role,
    )
    return ok(request, data)


@router.patch("/admin/users/{user_id}")
async def update_user(
    request: Request, user_id: str, payload: UpdateUserRequest
) -> JSONResponse:
    service = request.app.state.auth_service
    data = await asyncio.to_thread(
        service.update_user,
        request.state.principal,
        user_id,
        expected_version=payload.expected_version,
        display_name=payload.display_name,
        company_role=payload.company_role,
        status=payload.status,
        password=payload.password,
    )
    return ok(request, data)


@router.get("/directory/users")
async def directory(request: Request) -> JSONResponse:
    service = request.app.state.auth_service
    return ok(
        request,
        await asyncio.to_thread(
            service.directory, request.state.principal
        ),
    )
