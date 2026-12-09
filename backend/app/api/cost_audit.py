from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.response import ok, request_id_of
from app.cost_audit.service import CostAuditService

router = APIRouter()


class CreateModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cli_id: str
    model_id: str
    tier: Literal["economy", "standard", "high"] = "standard"
    supported_task_types: list[str] = Field(default_factory=list)
    supported_data_scopes: list[str] = Field(default_factory=list)
    supported_environments: list[str] = Field(default_factory=list)
    admin_order: int = 100
    enabled: bool = True
    supports_model_selection: bool = True


class UpdateModelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int
    enabled: bool | None = None
    tier: Literal["economy", "standard", "high"] | None = None
    supported_task_types: list[str] | None = None
    supported_data_scopes: list[str] | None = None
    supported_environments: list[str] | None = None
    admin_order: int | None = None
    supports_model_selection: bool | None = None


class CreatePriceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    currency: str
    input_price: str
    output_price: str
    cache_read_price: str | None = None
    cache_write_price: str | None = None
    unit_tokens: int = 1_000_000
    effective_at: str
    version: str
    source: str
    billing_semantics: dict[str, str | int | float | bool] = Field(
        default_factory=dict
    )


class UpdateSettingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timezone: str
    unlimited_monthly_tokens: bool
    monthly_token_limit: int | None = None
    reserve_tokens: dict[str, int]
    expected_version: int


class UpdateQuotaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unlimited: bool
    limit_tokens: int | None = None
    expected_version: int | None = None


class UpdateRuleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_tier: Literal["economy", "standard", "high"]
    allowed_tiers: list[Literal["economy", "standard", "high"]]
    default_chat_candidate_id: str | None = None
    allow_user_model_selection: bool = False
    expected_version: int


class ResolveReservationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["settle", "release"]
    final_tokens: int | None = None
    evidence: str
    idempotency_key: str
    expected_version: int


class UpdateSensitivePolicyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_version: str
    rules: dict[str, str]


def _service(request: Request) -> CostAuditService:
    return request.app.state.cost_audit_service


def _principal(request: Request):
    return request.state.principal


@router.get("/cost/quota")
async def current_quota(request: Request) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).current_quota, _principal(request)
    )
    return ok(request, data)


@router.get("/cost/usage")
async def usage_summary(
    request: Request,
    start: datetime | None = None,
    end: datetime | None = None,
    user_id: str | None = None,
    project_id: str | None = None,
    agent_id: str | None = None,
    model_id: str | None = None,
    run_kind: Literal[
        "chat", "task", "inbox_analysis", "inbox_advancement"
    ]
    | None = None,
    group_by: Literal[
        "run_kind", "user_id", "project_id", "agent_id", "selected_model", "day"
    ] = "run_kind",
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).usage_summary,
        _principal(request),
        start=start,
        end=end,
        user_id=user_id,
        project_id=project_id,
        agent_id=agent_id,
        model_id=model_id,
        run_kind=run_kind,
        group_by=group_by,
    )
    return ok(request, data)


@router.get("/admin/cost/settings")
async def get_cost_settings(request: Request) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).get_settings, _principal(request)
    )
    return ok(request, data)


@router.put("/admin/cost/settings")
async def update_cost_settings(
    request: Request, payload: UpdateSettingsRequest
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).update_settings,
        _principal(request),
        timezone=payload.timezone,
        unlimited_monthly_tokens=payload.unlimited_monthly_tokens,
        monthly_token_limit=payload.monthly_token_limit,
        reserve_tokens=payload.reserve_tokens,
        expected_version=payload.expected_version,
        request_id=request_id_of(request),
    )
    request.app.state.task_service.notify()
    request.app.state.inbox_service.clear_admission_block()
    return ok(request, data)


@router.get("/admin/cost/models")
async def list_models(request: Request) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).list_models, _principal(request)
    )
    return ok(request, data)


@router.post("/admin/cost/models")
async def create_model(
    request: Request, payload: CreateModelRequest
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).create_model,
        _principal(request),
        cli_id=payload.cli_id,
        model_id=payload.model_id,
        tier=payload.tier,
        supported_task_types=payload.supported_task_types,
        supported_data_scopes=payload.supported_data_scopes,
        supported_environments=payload.supported_environments,
        admin_order=payload.admin_order,
        enabled=payload.enabled,
        supports_model_selection=payload.supports_model_selection,
        request_id=request_id_of(request),
    )
    return ok(request, data)


@router.patch("/admin/cost/models/{candidate_id}")
async def update_model(
    request: Request,
    candidate_id: str,
    payload: UpdateModelRequest,
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).update_model,
        _principal(request),
        candidate_id,
        expected_revision=payload.expected_revision,
        enabled=payload.enabled,
        tier=payload.tier,
        supported_task_types=payload.supported_task_types,
        supported_data_scopes=payload.supported_data_scopes,
        supported_environments=payload.supported_environments,
        admin_order=payload.admin_order,
        supports_model_selection=payload.supports_model_selection,
        request_id=request_id_of(request),
    )
    return ok(request, data)


@router.post("/admin/cost/models/{candidate_id}/prices")
async def create_price(
    request: Request,
    candidate_id: str,
    payload: CreatePriceRequest,
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).add_price,
        _principal(request),
        candidate_id,
        currency=payload.currency,
        input_price=payload.input_price,
        output_price=payload.output_price,
        cache_read_price=payload.cache_read_price,
        cache_write_price=payload.cache_write_price,
        unit_tokens=payload.unit_tokens,
        effective_at=payload.effective_at,
        version=payload.version,
        source=payload.source,
        billing_semantics=payload.billing_semantics,
        request_id=request_id_of(request),
    )
    return ok(request, data)


@router.get("/admin/cost/rules")
async def list_rules(request: Request) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).list_rules, _principal(request)
    )
    return ok(request, data)


@router.put("/admin/cost/rules/{task_type}")
async def update_rule(
    request: Request,
    task_type: str,
    payload: UpdateRuleRequest,
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).update_rule,
        _principal(request),
        task_type,
        default_tier=payload.default_tier,
        allowed_tiers=payload.allowed_tiers,
        default_chat_candidate_id=payload.default_chat_candidate_id,
        allow_user_model_selection=(
            payload.allow_user_model_selection
        ),
        expected_version=payload.expected_version,
        request_id=request_id_of(request),
    )
    return ok(request, data)


@router.get("/admin/cost/sensitive-policy")
async def get_sensitive_policy(request: Request) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).get_sensitive_policy, _principal(request)
    )
    return ok(request, data)


@router.put("/admin/cost/sensitive-policy")
async def update_sensitive_policy(
    request: Request, payload: UpdateSensitivePolicyRequest
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).update_sensitive_policy,
        _principal(request),
        rule_version=payload.rule_version,
        rules=payload.rules,
        request_id=request_id_of(request),
    )
    return ok(request, data)


@router.get("/admin/cost/quotas")
async def list_user_quotas(request: Request) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).list_user_quotas, _principal(request)
    )
    return ok(request, data)


@router.put("/admin/cost/quotas/{user_id}")
async def update_user_quota(
    request: Request,
    user_id: str,
    payload: UpdateQuotaRequest,
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).set_user_quota,
        _principal(request),
        user_id,
        unlimited=payload.unlimited,
        limit_tokens=payload.limit_tokens,
        expected_version=payload.expected_version,
        request_id=request_id_of(request),
    )
    request.app.state.task_service.notify()
    request.app.state.inbox_service.clear_admission_block()
    return ok(request, data)


@router.get("/admin/cost/reservations")
async def list_reservations(
    request: Request,
    status: Literal["reserved", "settled", "unknown", "released"]
    | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).list_reservations,
        _principal(request),
        status=status,
        limit=limit,
        cursor=cursor,
    )
    return ok(request, data)


@router.post(
    "/admin/cost/reservations/{reservation_id}/resolve"
)
async def resolve_reservation(
    request: Request,
    reservation_id: str,
    payload: ResolveReservationRequest,
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).resolve_reservation,
        _principal(request),
        reservation_id,
        action=payload.action,
        final_tokens=payload.final_tokens,
        evidence=payload.evidence,
        idempotency_key=payload.idempotency_key,
        expected_version=payload.expected_version,
        request_id=request_id_of(request),
    )
    return ok(request, data)


@router.get("/admin/cost/audit")
async def list_audit_events(
    request: Request,
    action: str | None = None,
    actor_id: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    result: str | None = None,
    start: datetime | None = None,
    end: datetime | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> JSONResponse:
    data = await asyncio.to_thread(
        _service(request).list_audit_events,
        _principal(request),
        action=action,
        actor_id=actor_id,
        resource_type=resource_type,
        resource_id=resource_id,
        result=result,
        start=start,
        end=end,
        limit=limit,
        cursor=cursor,
    )
    return ok(request, data)
