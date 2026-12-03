from typing import Literal

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.response import ok
from app.connectors.service import ConnectorService

router = APIRouter(prefix="/connectors")


class ConnectorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    endpoint: str
    auth_method: Literal["none", "personal_token"] = "none"
    allowed_tools: list[str] = Field(default_factory=list)


class CredentialRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str


def _service(request: Request) -> ConnectorService:
    return request.app.state.connector_service


@router.post("")
async def create_connector(
    request: Request, payload: ConnectorRequest
) -> JSONResponse:
    data = await _service(request).create(
        name=payload.name,
        description=payload.description,
        endpoint=payload.endpoint,
        auth_method=payload.auth_method,
        allowed_tools=payload.allowed_tools,
    )
    return ok(request, data)


@router.get("")
async def list_connectors(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list_connectors())


@router.get("/{connector_id}")
async def get_connector(
    request: Request, connector_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).detail(connector_id),
    )


@router.put("/{connector_id}")
async def update_connector(
    request: Request,
    connector_id: str,
    payload: ConnectorRequest,
) -> JSONResponse:
    data = await _service(request).update(
        connector_id,
        name=payload.name,
        description=payload.description,
        endpoint=payload.endpoint,
        auth_method=payload.auth_method,
        allowed_tools=payload.allowed_tools,
    )
    return ok(request, data)


@router.post("/{connector_id}/enable")
async def enable_connector(
    request: Request,
    connector_id: str,
    _payload: dict[str, object] | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).set_enabled(connector_id, True),
    )


@router.post("/{connector_id}/disable")
async def disable_connector(
    request: Request,
    connector_id: str,
    _payload: dict[str, object] | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).set_enabled(connector_id, False),
    )


@router.delete("/{connector_id}")
async def delete_connector(
    request: Request, connector_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).delete(connector_id),
    )


@router.put("/{connector_id}/credential")
async def save_credential(
    request: Request,
    connector_id: str,
    payload: CredentialRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).save_credential(
            connector_id, payload.token
        ),
    )


@router.delete("/{connector_id}/credential")
async def revoke_credential(
    request: Request, connector_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).revoke_credential(connector_id),
    )


@router.post("/{connector_id}/test")
async def test_connector(
    request: Request,
    connector_id: str,
    _payload: dict[str, object] | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).test(connector_id),
    )
