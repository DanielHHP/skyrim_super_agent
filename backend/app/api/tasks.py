from __future__ import annotations

from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from app.api.response import ok
from app.tasks.errors import TaskExecutionError
from app.tasks.service import TaskService

router = APIRouter()


class CreateTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    goal: str
    acceptance_criteria: str | None = None
    source_session_id: str | None = None
    input_template_id: str | None = None
    parent_task_id: str | None = None
    assignee_agent_id: str | None = None


class ReviewTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["accepted", "changes_requested"]
    comment: str | None = None


class AnswerTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: str
    content: str
    expected_task_version: int


def _service(request: Request) -> TaskService:
    return request.app.state.task_service


@router.post("/tasks")
async def create_task(
    request: Request, payload: CreateTaskRequest
) -> JSONResponse:
    data = await _service(request).create_task(
        title=payload.title,
        goal=payload.goal,
        acceptance_criteria=payload.acceptance_criteria,
        source_session_id=payload.source_session_id,
        input_template_id=payload.input_template_id,
        parent_task_id=payload.parent_task_id,
        assignee_agent_id=payload.assignee_agent_id,
    )
    return ok(request, data)


@router.get("/tasks")
async def list_tasks(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list_tasks())


@router.get("/tasks/{task_id}")
async def task_detail(request: Request, task_id: str) -> JSONResponse:
    return ok(request, await _service(request).task_detail(task_id))


@router.get("/tasks/{task_id}/events")
async def task_events(
    request: Request,
    task_id: str,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).task_events(
            task_id, cursor=cursor, limit=limit
        ),
    )


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(request: Request, task_id: str) -> JSONResponse:
    return ok(request, await _service(request).cancel(task_id))


@router.post("/tasks/{task_id}/answer")
async def answer_task(
    request: Request, task_id: str, payload: AnswerTaskRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).answer_waiting(
            task_id,
            request_id=payload.request_id,
            answer=payload.content,
            expected_task_version=payload.expected_task_version,
        ),
    )


@router.get("/input-templates")
async def list_input_templates(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list_templates())


@router.get("/tasks/{task_id}/artifacts")
async def list_artifacts(request: Request, task_id: str) -> JSONResponse:
    return ok(request, await _service(request).list_artifacts(task_id))


@router.get("/tasks/{task_id}/artifacts/{artifact_id}/content")
async def artifact_content(
    request: Request, task_id: str, artifact_id: str
) -> Response:
    try:
        artifact = await _service(request).artifact_content(
            task_id, artifact_id
        )
    except TaskExecutionError as exc:
        from app.api.response import respond

        return respond(request, 404, exc.code, exc.message)
    disposition = "attachment" if artifact.attachment else "inline"
    encoded_name = quote(artifact.filename, safe="")
    return Response(
        content=artifact.content,
        media_type=artifact.media_type,
        headers={
            "Content-Disposition": (
                f"{disposition}; filename=\"artifact\"; "
                f"filename*=UTF-8''{encoded_name}"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/tasks/{task_id}/review")
async def review_task(
    request: Request, task_id: str, payload: ReviewTaskRequest
) -> JSONResponse:
    data = await _service(request).review(
        task_id,
        status=payload.status,
        comment=payload.comment,
    )
    return ok(request, data)
