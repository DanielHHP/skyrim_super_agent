from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.response import ok
from app.automation.service import AutomationDraft, AutomationService

router = APIRouter()


class SaveAutomationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    goal: str
    acceptance_criteria: str | None = None
    input_template_id: str | None = None
    type: Literal["once", "recurring"]
    timezone: str
    run_at: str | None = None
    cron: str | None = None


class PreviewAutomationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["once", "recurring"]
    timezone: str
    run_at: str | None = None
    cron: str | None = None


class ResolveOverlapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirmed_stopped: bool
    resolution_note: str


def _service(request: Request) -> AutomationService:
    return request.app.state.automation_service


def _draft(payload: SaveAutomationRequest) -> AutomationDraft:
    return AutomationDraft(
        name=payload.name,
        goal=payload.goal,
        acceptance_criteria=payload.acceptance_criteria,
        input_template_id=payload.input_template_id,
        type=payload.type,
        timezone=payload.timezone,
        run_at=payload.run_at,
        cron=payload.cron,
    )


@router.post("/automations")
async def create_automation(
    request: Request, payload: SaveAutomationRequest
) -> JSONResponse:
    return ok(request, await _service(request).create(_draft(payload)))


@router.get("/automations")
async def list_automations(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list())


@router.post("/automations/preview")
async def preview_automation(
    request: Request, payload: PreviewAutomationRequest
) -> JSONResponse:
    return ok(
        request,
        await _service(request).preview(
            type=payload.type,
            timezone=payload.timezone,
            run_at=payload.run_at,
            cron=payload.cron,
        ),
    )


@router.get("/automations/{automation_id}")
async def automation_detail(
    request: Request, automation_id: str
) -> JSONResponse:
    return ok(
        request, await _service(request).detail(automation_id)
    )


@router.put("/automations/{automation_id}")
async def update_automation(
    request: Request,
    automation_id: str,
    payload: SaveAutomationRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).update(automation_id, _draft(payload)),
    )


@router.post("/automations/{automation_id}/enable")
async def enable_automation(
    request: Request, automation_id: str
) -> JSONResponse:
    return ok(request, await _service(request).enable(automation_id))


@router.post("/automations/{automation_id}/disable")
async def disable_automation(
    request: Request, automation_id: str
) -> JSONResponse:
    return ok(request, await _service(request).disable(automation_id))


@router.get("/automations/{automation_id}/runs")
async def automation_runs(
    request: Request,
    automation_id: str,
    cursor: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
) -> JSONResponse:
    return ok(
        request,
        await _service(request).runs(
            automation_id, cursor=cursor, limit=limit
        ),
    )


@router.post(
    "/automations/{automation_id}/runs/{run_id}/resolve-overlap"
)
async def resolve_overlap(
    request: Request,
    automation_id: str,
    run_id: str,
    payload: ResolveOverlapRequest,
) -> JSONResponse:
    return ok(
        request,
        await _service(request).resolve_overlap(
            automation_id,
            run_id,
            confirmed_stopped=payload.confirmed_stopped,
            resolution_note=payload.resolution_note,
        ),
    )
