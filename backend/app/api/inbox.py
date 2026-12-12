from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.response import ok
from app.inbox.service import InboxService

router = APIRouter(prefix="/inbox")


class MockEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fixture_id: str
    text: str | None = None
    external_event_id: str


class ResolveTodoRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["done", "dismissed"]
    expected_version: int
    request_id: str


def _service(request: Request) -> InboxService:
    return request.app.state.inbox_service


@router.get("/capabilities")
async def capabilities(request: Request) -> JSONResponse:
    return ok(request, _service(request).capabilities())


@router.post("/mock-events")
async def inject_mock_event(
    request: Request, payload: MockEventRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).ingest_mock_event(
            fixture_id=payload.fixture_id,
            text=payload.text,
            external_event_id=payload.external_event_id,
        ),
    )


@router.get("/events")
async def list_events(
    request: Request,
    cursor: str | None = None,
    limit: int = Query(default=30, ge=1, le=100),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).list_events(
            cursor=cursor, limit=limit
        ),
    )


@router.get("/batches/{batch_id}")
async def batch_detail(
    request: Request, batch_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).batch_detail(batch_id)
    )


@router.post("/batches/{batch_id}/retry")
async def retry_batch(
    request: Request, batch_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).retry_batch(batch_id)
    )


@router.get("/proposals")
async def list_proposals(
    request: Request,
    cursor: str | None = None,
    limit: int = Query(default=30, ge=1, le=100),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).list_proposals(
            cursor=cursor, limit=limit
        ),
    )


@router.get("/proposals/{proposal_id}")
async def proposal_detail(
    request: Request, proposal_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).proposal_detail(proposal_id),
    )


@router.post("/proposals/{proposal_id}/confirm")
async def confirm_proposal(
    request: Request, proposal_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).confirm_proposal(proposal_id),
    )


@router.post("/proposals/{proposal_id}/cancel")
async def cancel_proposal(
    request: Request, proposal_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).cancel_proposal(proposal_id),
    )


@router.get("/work-items")
async def list_work_items(
    request: Request,
    status: Literal["open", "done", "dismissed", "all"] = "open",
    cursor: str | None = None,
    limit: int = Query(default=30, ge=1, le=100),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).list_work_items(
            status=status, cursor=cursor, limit=limit
        ),
    )


@router.post("/todos/{todo_id}/resolve")
async def resolve_todo(
    request: Request,
    todo_id: str,
    payload: ResolveTodoRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).resolve_todo(
            todo_id,
            status=payload.status,
            expected_version=payload.expected_version,
            request_id=payload.request_id,
        ),
    )


@router.get("/tasks/{task_id}/advancements")
async def task_advancements(
    request: Request, task_id: str
) -> JSONResponse:
    return ok(
        request,
        await _service(request).task_advancements(task_id),
    )
