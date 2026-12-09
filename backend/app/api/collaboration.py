from __future__ import annotations

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from app.api.response import ok
from app.collaboration.service import CollaborationService

router = APIRouter()


def _service(request: Request) -> CollaborationService:
    return request.app.state.collaboration_service


class AgentInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitee_id: str
    scope: dict[str, bool] = {}


class ProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    lead_agent_id: str


class UpdateProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int
    name: str | None = None
    description: str | None = None


class ProjectInviteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    invitee_id: str
    scope: dict[str, bool] = {}


class BriefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = ""
    background: str = ""
    conventions: str = ""
    terminology: str = ""
    expected_version: int | None = None


class MemoryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str
    source: str = "member"


class RepoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reference: str
    default_branch: str = "main"
    purpose: str = ""
    delivery_mode: str = ""


class ProjectFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    content: str
    media_type: str = "text/plain"


class ProjectTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    goal: str
    acceptance_criteria: str | None = None
    input_template_id: str | None = None
    assignee_agent_id: str | None = None


class ProjectSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


@router.post("/agents/{agent_id}/invites")
async def create_agent_invite(
    request: Request, agent_id: str, payload: AgentInviteRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).create_agent_invite(
            agent_id,
            invitee_id=payload.invitee_id,
            scope=payload.scope,
        ),
    )


@router.get("/agents/{agent_id}/invites")
async def list_agent_invites(
    request: Request, agent_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).list_agent_invites(agent_id),
    )


@router.get("/agent-invites/mine")
async def my_agent_invites(request: Request) -> JSONResponse:
    return ok(request, await _service(request).my_agent_invites())


@router.post("/agent-invites/{invite_id}/confirm")
async def confirm_agent_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).confirm_agent_invite(invite_id),
    )


@router.post("/agent-invites/{invite_id}/accept")
async def accept_agent_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).accept_agent_invite(invite_id),
    )


@router.post("/agent-invites/{invite_id}/decline")
async def decline_agent_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).decline_agent_invite(invite_id),
    )


@router.post("/agent-invites/{invite_id}/cancel")
async def cancel_agent_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).cancel_agent_invite(invite_id),
    )


@router.get("/agents/{agent_id}/members")
async def agent_members(
    request: Request, agent_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).agent_members(agent_id)
    )


@router.delete("/agents/{agent_id}/members/{user_id}")
async def remove_agent_member(
    request: Request, agent_id: str, user_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).remove_agent_member(agent_id, user_id),
    )


@router.get("/projects")
async def list_projects(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list_projects())


@router.post("/projects")
async def create_project(
    request: Request, payload: ProjectRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).create_project(
            name=payload.name,
            description=payload.description,
            lead_agent_id=payload.lead_agent_id,
        ),
    )


@router.get("/projects/{project_id}")
async def project_detail(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).project_detail(project_id)
    )


@router.patch("/projects/{project_id}")
async def update_project(
    request: Request,
    project_id: str,
    payload: UpdateProjectRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).update_project(
            project_id,
            expected_version=payload.expected_version,
            name=payload.name,
            description=payload.description,
        ),
    )


@router.post("/projects/{project_id}/invites")
async def invite_project_member(
    request: Request,
    project_id: str,
    payload: ProjectInviteRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).invite_project_member(
            project_id,
            invitee_id=payload.invitee_id,
            scope=payload.scope,
        ),
    )


@router.get("/project-invites/mine")
async def my_project_invites(request: Request) -> JSONResponse:
    return ok(request, await _service(request).my_project_invites())


@router.post("/project-invites/{invite_id}/accept")
async def accept_project_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).project_invite_action(
            invite_id, "accept"
        ),
    )


@router.post("/project-invites/{invite_id}/decline")
async def decline_project_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).project_invite_action(
            invite_id, "decline"
        ),
    )


@router.post("/project-invites/{invite_id}/cancel")
async def cancel_project_invite(
    request: Request,
    invite_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).project_invite_action(
            invite_id, "cancel"
        ),
    )


@router.get("/projects/{project_id}/members")
async def project_members(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).project_members(project_id)
    )


@router.delete("/projects/{project_id}/members/{user_id}")
async def remove_project_member(
    request: Request, project_id: str, user_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).remove_project_member(
            project_id, user_id
        ),
    )


@router.post("/projects/{project_id}/agents/{agent_id}")
async def add_project_agent(
    request: Request,
    project_id: str,
    agent_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).add_project_agent(
            project_id, agent_id
        ),
    )


@router.delete("/projects/{project_id}/agents/{agent_id}")
async def remove_project_agent(
    request: Request, project_id: str, agent_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).remove_project_agent(
            project_id, agent_id
        ),
    )


@router.get("/projects/{project_id}/brief")
async def project_brief(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(request, await _service(request).brief(project_id))


@router.patch("/projects/{project_id}/brief")
async def update_project_brief(
    request: Request, project_id: str, payload: BriefRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).update_brief(
            project_id,
            goal=payload.goal,
            background=payload.background,
            conventions=payload.conventions,
            terminology=payload.terminology,
            expected_version=payload.expected_version,
        ),
    )


@router.get("/projects/{project_id}/memory")
async def project_memories(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(request, await _service(request).memories(project_id))


@router.post("/projects/{project_id}/memory")
async def add_project_memory(
    request: Request, project_id: str, payload: MemoryRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).add_memory(
            project_id,
            content=payload.content,
            source=payload.source,
        ),
    )


@router.get("/projects/{project_id}/repos")
async def project_repos(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(request, await _service(request).repos(project_id))


@router.post("/projects/{project_id}/repos")
async def add_project_repo(
    request: Request, project_id: str, payload: RepoRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).add_repo(
            project_id,
            reference=payload.reference,
            default_branch=payload.default_branch,
            purpose=payload.purpose,
            delivery_mode=payload.delivery_mode,
        ),
    )


@router.get("/projects/{project_id}/files")
async def project_files(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(request, await _service(request).files(project_id))


@router.post("/projects/{project_id}/files")
async def add_project_file(
    request: Request,
    project_id: str,
    payload: ProjectFileRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).add_file(
            project_id,
            name=payload.name,
            content=payload.content,
            media_type=payload.media_type,
        ),
    )


@router.get("/projects/{project_id}/files/{file_id}/content")
async def project_file_content(
    request: Request, project_id: str, file_id: str
) -> Response:
    content, media_type, name = await _service(request).file_content(
        project_id, file_id
    )
    from urllib.parse import quote

    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                "attachment; filename=\"file\"; "
                f"filename*=UTF-8''{quote(name, safe='')}"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/projects/{project_id}/tasks")
async def project_tasks(
    request: Request, project_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).project_tasks(project_id)
    )


@router.post("/projects/{project_id}/tasks")
async def create_project_task(
    request: Request,
    project_id: str,
    payload: ProjectTaskRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).create_project_task(
            project_id,
            title=payload.title,
            goal=payload.goal,
            acceptance_criteria=payload.acceptance_criteria,
            input_template_id=payload.input_template_id,
            assignee_agent_id=payload.assignee_agent_id,
        ),
    )


@router.post("/projects/{project_id}/sessions")
async def create_project_session(
    request: Request,
    project_id: str,
    payload: ProjectSessionRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).create_project_session(
            project_id, agent_id=payload.agent_id
        ),
    )


@router.post("/projects/{project_id}/archive")
async def archive_project(
    request: Request,
    project_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request, await _service(request).archive_project(project_id)
    )


@router.post("/projects/{project_id}/reopen")
async def reopen_project(
    request: Request,
    project_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    return ok(
        request, await _service(request).reopen_project(project_id)
    )
