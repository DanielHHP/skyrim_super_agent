from __future__ import annotations

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.agents.service import AgentService
from app.api.response import ok

router = APIRouter(prefix="/agents")


class ConnectorBindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    connector_id: str
    allowed_tools: list[str] = Field(default_factory=list)


class CreateAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    role_description: str = ""
    personality: str = ""
    avatar: str | None = None
    model_mode: str = "default"
    execution_config_ref: str | None = None
    skill_ids: list[str] = Field(default_factory=list)
    connector_bindings: list[ConnectorBindingRequest] = Field(
        default_factory=list
    )


class UpdateAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    role_description: str | None = None
    personality: str | None = None
    avatar: str | None = None
    model_mode: str | None = None
    execution_config_ref: str | None = None
    skill_ids: list[str] | None = None
    connector_bindings: list[ConnectorBindingRequest] | None = None


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _service(request: Request) -> AgentService:
    return request.app.state.agent_service


@router.get("")
async def list_agents(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list())


@router.post("")
async def create_agent(
    request: Request, payload: CreateAgentRequest
) -> JSONResponse:
    data = await _service(request).create(
        name=payload.name,
        role_description=payload.role_description,
        personality=payload.personality,
        avatar=payload.avatar,
        model_mode=payload.model_mode,
        execution_config_ref=payload.execution_config_ref,
        skill_ids=payload.skill_ids,
        connector_bindings=[
            item.model_dump() for item in payload.connector_bindings
        ],
    )
    return ok(request, data)


@router.get("/{agent_id}")
async def get_agent(
    request: Request, agent_id: str
) -> JSONResponse:
    return ok(request, await _service(request).get(agent_id))


@router.put("/{agent_id}")
async def update_agent(
    request: Request,
    agent_id: str,
    payload: UpdateAgentRequest,
) -> JSONResponse:
    data = await _service(request).update(
        agent_id,
        name=payload.name,
        role_description=payload.role_description,
        personality=payload.personality,
        avatar=payload.avatar,
        model_mode=payload.model_mode,
        execution_config_ref=payload.execution_config_ref,
        skill_ids=payload.skill_ids,
        connector_bindings=(
            None
            if payload.connector_bindings is None
            else [item.model_dump() for item in payload.connector_bindings]
        ),
        fields_set=set(payload.model_fields_set),
    )
    return ok(request, data)


@router.delete("/{agent_id}")
async def delete_agent(
    request: Request, agent_id: str
) -> JSONResponse:
    return ok(request, await _service(request).delete(agent_id))


@router.get("/{agent_id}/sessions")
async def list_agent_sessions(
    request: Request, agent_id: str
) -> JSONResponse:
    return ok(request, await _service(request).sessions(agent_id))


@router.post("/{agent_id}/sessions")
async def create_agent_session(
    request: Request,
    agent_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(request, await _service(request).create_session(agent_id))


@router.post("/{agent_id}/sessions/{session_id}/select")
async def select_agent_session(
    request: Request,
    agent_id: str,
    session_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).select_session(agent_id, session_id),
    )
