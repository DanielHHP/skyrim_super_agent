from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Iterable
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.exc import IntegrityError

from app.cost_audit.errors import CostAuditError
from app.db.models import (
    CompanyCostSettingRecord,
    CostReconciliationRecord,
    ModelCandidateRecord,
    ModelPriceVersionRecord,
    ProjectMemberRecord,
    QuotaReservationRecord,
    RoutingDecisionRecord,
    RoutingRuleRecord,
    RunUsageRecord,
    SecurityAuditRecord,
    SensitiveInputPolicyRecord,
    TaskRecord,
    UsageBaselineRecord,
    UsageComponentRecord,
    UserQuotaPeriodRecord,
    UserRecord,
)
from app.runtime.manager import RuntimeManager
from app.security.context import (
    Principal,
    current_actor,
    current_company,
    current_request_id,
)
from app.security.sensitive import (
    DEFAULT_SENSITIVE_RULES,
    SENSITIVE_RULE_VERSION,
    redact_text,
    require_safe_text,
    safe_metadata,
    scan_sensitive,
)

UTC = timezone.utc
TIER_ORDER = {"economy": 0, "standard": 1, "high": 2}
TASK_TYPES = {
    "chat",
    "task_generic",
    "task_coding",
    "task_content",
    "inbox_analysis",
    "inbox_advancement",
}
RUN_KINDS = {
    "chat",
    "task",
    "inbox_analysis",
    "inbox_advancement",
}


def _utc_naive(value: datetime | None = None) -> datetime:
    current = value or datetime.now(UTC)
    if current.tzinfo is None:
        return current
    return current.astimezone(UTC).replace(tzinfo=None)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = (
        value.replace(tzinfo=UTC)
        if value.tzinfo is None
        else value.astimezone(UTC)
    )
    return normalized.isoformat().replace("+00:00", "Z")


def _decimal(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _decimal_str(value: Any) -> str | None:
    decimal = _decimal(value)
    return format(decimal, "f") if decimal is not None else None


def _int_or_none(value: Any) -> int | None:
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool)
        else int(value)
        if isinstance(value, float)
        and not isinstance(value, bool)
        and value.is_integer()
        else None
    )


@dataclass(frozen=True)
class Admission:
    company_id: str
    user_id: str
    run_kind: str
    platform_run_id: str
    candidate_id: str
    cli_id: str
    model_id: str
    tier: str
    selection_source: str
    rule_version: str | None
    reason_code: str
    reason_text: str
    price_snapshot: dict[str, Any] | None
    reserved_tokens: int

    def config(self) -> dict[str, Any]:
        return {
            "selected_candidate_id": self.candidate_id,
            "selected_cli": self.cli_id,
            "selected_model": self.model_id,
            "selected_tier": self.tier,
            "selection_source": self.selection_source,
            "rule_version": self.rule_version,
            "reason_code": self.reason_code,
            "reason_text": self.reason_text,
            "price_snapshot": self.price_snapshot,
            "reserved_tokens": self.reserved_tokens,
        }


class CostAuditService:
    def __init__(
        self,
        *,
        settings: Any,
        runtime: RuntimeManager,
        session_factory: Any,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.runtime = runtime
        self.session_factory = session_factory
        self.default_identity = settings.chat_identity.strip()
        self.clock = clock or (lambda: datetime.now(UTC))

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    # --- policy and audit -------------------------------------------------

    def policy_for_company(
        self, company_id: str
    ) -> tuple[dict[str, str], str]:
        with self.session_factory.begin() as database:
            policy = self._ensure_policy_sync(database, company_id)
            return dict(policy.rules or {}), policy.rule_version

    def validate_input(
        self,
        text: str,
        *,
        company_id: str | None,
        actor_id: str | None,
        code: str,
        request_id: str | None = None,
        resource_type: str = "input",
        resource_id: str | None = None,
        affected_length: int | None = None,
    ) -> None:
        company = company_id or self.company_id
        if not company:
            raise CostAuditError(
                503, "COMPANY_CONTEXT_REQUIRED", "company context is required"
            )
        with self.session_factory.begin() as database:
            policy = self._ensure_policy_sync(database, company)
            detection = scan_sensitive(
                text,
                rules=dict(policy.rules or {}),
                rule_version=policy.rule_version,
            )
            if not detection.blocked:
                return
            self.append_audit_sync(
                database,
                company_id=company,
                actor_id=actor_id,
                action="security.sensitive_input.blocked",
                resource_type=resource_type,
                resource_id=resource_id,
                result_category="blocked",
                request_id=request_id,
                metadata={
                    "code": code,
                    "rules": ",".join(detection.rule_names),
                    "rule_version": detection.rule_version,
                    "length": affected_length if affected_length is not None else len(text),
                },
            )
        raise CostAuditError(
            422,
            code,
            "input contains a credential-like secret and was blocked",
        )

    def validate_runtime_inputs(
        self,
        values: Iterable[str],
        *,
        company_id: str | None,
        actor_id: str | None,
        request_id: str | None = None,
        resource_type: str = "runtime_input",
        resource_id: str | None = None,
    ) -> None:
        joined = "\n".join(value for value in values if value)
        self.validate_input(
            joined,
            company_id=company_id,
            actor_id=actor_id,
            code="SENSITIVE_RUNTIME_INPUT",
            request_id=request_id,
            resource_type=resource_type,
            resource_id=resource_id,
            affected_length=len(joined),
        )

    def append_audit_sync(
        self,
        database: Any,
        *,
        company_id: str,
        actor_id: str | None,
        action: str,
        resource_type: str,
        resource_id: str | None,
        result_category: str,
        request_id: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        database.add(
            SecurityAuditRecord(
                id=str(uuid.uuid4()),
                company_id=company_id,
                actor_id=actor_id,
                action=action[:128],
                resource_type=resource_type[:64],
                resource_id=(
                    resource_id[:128]
                    if resource_id is not None
                    else None
                ),
                result_category=result_category[:32],
                metadata_json=safe_metadata(metadata),
                request_id=(
                    request_id[:64]
                    if request_id
                    else current_request_id()
                ),
                created_at=_utc_naive(self.clock()),
            )
        )

    # --- default company configuration -----------------------------------

    def _ensure_settings_sync(
        self, database: Any, company_id: str
    ) -> CompanyCostSettingRecord:
        record = database.get(CompanyCostSettingRecord, company_id)
        if record is not None:
            return record
        now = _utc_naive(self.clock())
        record = CompanyCostSettingRecord(
            company_id=company_id,
            timezone="Asia/Shanghai",
            unlimited_monthly_tokens=True,
            monthly_token_limit=None,
            reserve_chat_tokens=4_000,
            reserve_task_tokens=20_000,
            reserve_inbox_analysis_tokens=4_000,
            reserve_inbox_advancement_tokens=4_000,
            version=1,
            updated_by=None,
            created_at=now,
            updated_at=now,
        )
        database.add(record)
        database.flush()
        return record

    def _ensure_policy_sync(
        self, database: Any, company_id: str
    ) -> SensitiveInputPolicyRecord:
        policy = database.get(SensitiveInputPolicyRecord, company_id)
        if policy is not None:
            return policy
        now = _utc_naive(self.clock())
        policy = SensitiveInputPolicyRecord(
            company_id=company_id,
            rule_version=SENSITIVE_RULE_VERSION,
            rules=dict(DEFAULT_SENSITIVE_RULES),
            updated_by=None,
            created_at=now,
            updated_at=now,
        )
        database.add(policy)
        database.flush()
        return policy

    def ensure_defaults_sync(
        self, database: Any, company_id: str
    ) -> tuple[
        CompanyCostSettingRecord,
        SensitiveInputPolicyRecord,
    ]:
        settings = self._ensure_settings_sync(database, company_id)
        policy = self._ensure_policy_sync(database, company_id)
        mock = database.scalar(
            select(ModelCandidateRecord).where(
                ModelCandidateRecord.company_id == company_id,
                ModelCandidateRecord.cli_id == "mock",
                ModelCandidateRecord.model_id == "mock-standard",
            )
        )
        now = _utc_naive(self.clock())
        if mock is None:
            mock = ModelCandidateRecord(
                id=str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        f"cost:{company_id}:mock:mock-standard",
                    )
                ),
                company_id=company_id,
                cli_id="mock",
                model_id="mock-standard",
                enabled=True,
                tier="standard",
                supported_task_types=sorted(TASK_TYPES),
                supported_data_scopes=[],
                supported_environments=[],
                admin_order=100,
                supports_model_selection=True,
                revision=1,
                created_by="system:cost",
                updated_by="system:cost",
                created_at=now,
                updated_at=now,
            )
            database.add(mock)
            database.flush()
        for task_type in TASK_TYPES:
            rule = database.scalar(
                select(RoutingRuleRecord).where(
                    RoutingRuleRecord.company_id == company_id,
                    RoutingRuleRecord.task_type == task_type,
                )
            )
            if rule is None:
                database.add(
                    RoutingRuleRecord(
                        id=str(
                            uuid.uuid5(
                                uuid.NAMESPACE_URL,
                                f"cost:{company_id}:rule:{task_type}",
                            )
                        ),
                        company_id=company_id,
                        task_type=task_type,
                        default_tier="standard",
                        allowed_tiers=["standard", "high"],
                        default_chat_candidate_id=(
                            mock.id if task_type == "chat" else None
                        ),
                        allow_user_model_selection=False,
                        rule_version=1,
                        updated_by="system:cost",
                        created_at=now,
                        updated_at=now,
                    )
                )
        database.flush()
        return settings, policy

    def _period_bounds(
        self, timezone_name: str, now: datetime
    ) -> tuple[datetime, datetime]:
        try:
            zone = ZoneInfo(timezone_name)
        except ZoneInfoNotFoundError:
            zone = UTC
        aware = (
            now.replace(tzinfo=UTC)
            if now.tzinfo is None
            else now.astimezone(UTC)
        ).astimezone(zone)
        start_local = aware.replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        if start_local.month == 12:
            next_local = start_local.replace(
                year=start_local.year + 1, month=1
            )
        else:
            next_local = start_local.replace(month=start_local.month + 1)
        return (
            start_local.astimezone(UTC).replace(tzinfo=None),
            next_local.astimezone(UTC).replace(tzinfo=None),
        )

    def _ensure_period_sync(
        self,
        database: Any,
        company_id: str,
        user_id: str,
        *,
        now: datetime | None = None,
        for_update: bool = False,
        updated_by: str | None = None,
    ) -> UserQuotaPeriodRecord:
        settings, _policy = self.ensure_defaults_sync(
            database, company_id
        )
        current = now or self.clock()
        period_start, period_end = self._period_bounds(
            settings.timezone, current
        )
        timestamp = _utc_naive(current)
        period_id = str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"quota:{company_id}:{user_id}:"
                f"{period_start.isoformat()}:{period_end.isoformat()}",
            )
        )
        database.execute(
            mysql_insert(UserQuotaPeriodRecord)
            .values(
                id=period_id,
                company_id=company_id,
                user_id=user_id,
                period_start=period_start,
                period_end=period_end,
                timezone=settings.timezone,
                unlimited=settings.unlimited_monthly_tokens,
                limit_tokens=(
                    None
                    if settings.unlimited_monthly_tokens
                    else settings.monthly_token_limit
                ),
                settled_tokens=0,
                reserved_tokens=0,
                unknown_tokens=0,
                reservation_count=0,
                unsettled_count=0,
                unknown_count=0,
                version=1,
                updated_by=updated_by,
                created_at=timestamp,
                updated_at=timestamp,
            )
            .prefix_with("IGNORE")
        )
        query = select(UserQuotaPeriodRecord).where(
            UserQuotaPeriodRecord.company_id == company_id,
            UserQuotaPeriodRecord.user_id == user_id,
            UserQuotaPeriodRecord.period_start == period_start,
            UserQuotaPeriodRecord.period_end == period_end,
        )
        if for_update:
            query = query.with_for_update()
        period = database.scalar(query)
        if period is None:
            raise RuntimeError("quota period could not be created")
        return period

    # --- routing ----------------------------------------------------------

    def _candidate_payload(
        self, candidate: ModelCandidateRecord
    ) -> dict[str, Any]:
        return {
            "candidate_id": candidate.id,
            "cli_id": candidate.cli_id,
            "model_id": candidate.model_id,
            "tier": candidate.tier,
            "admin_order": candidate.admin_order,
            "supported_task_types": list(
                candidate.supported_task_types or []
            ),
            "supported_data_scopes": list(
                candidate.supported_data_scopes or []
            ),
            "supported_environments": list(
                candidate.supported_environments or []
            ),
            "supports_model_selection": (
                candidate.supports_model_selection
            ),
            "revision": candidate.revision,
        }

    def _rule_payload(
        self, rule: RoutingRuleRecord | None
    ) -> dict[str, Any]:
        if rule is None:
            return {
                "task_type": "fallback",
                "default_tier": "standard",
                "allowed_tiers": ["standard", "high"],
                "default_chat_candidate_id": None,
                "allow_user_model_selection": False,
                "rule_version": "fallback-v1",
            }
        return {
            "task_type": rule.task_type,
            "default_tier": rule.default_tier,
            "allowed_tiers": list(rule.allowed_tiers or []),
            "default_chat_candidate_id": rule.default_chat_candidate_id,
            "allow_user_model_selection": (
                rule.allow_user_model_selection
            ),
            "rule_version": f"{rule.task_type}-v{rule.rule_version}",
        }

    def _select_candidate_sync(
        self,
        database: Any,
        *,
        company_id: str,
        task_type: str,
        adapter: str,
        environment: str,
        requested_model: str | None,
        data_scope: str,
        previous_cli: str | None,
        previous_model: str | None,
        now: datetime,
    ) -> tuple[
        ModelCandidateRecord,
        str,
        dict[str, Any],
        list[dict[str, Any]],
        list[dict[str, Any]],
        dict[str, Any] | None,
    ]:
        _settings, _policy = self.ensure_defaults_sync(
            database, company_id
        )
        rule = database.scalar(
            select(RoutingRuleRecord).where(
                RoutingRuleRecord.company_id == company_id,
                RoutingRuleRecord.task_type == task_type,
            )
        )
        rule_payload = self._rule_payload(rule)
        candidates = list(
            database.scalars(
                select(ModelCandidateRecord)
                .where(ModelCandidateRecord.company_id == company_id)
                .order_by(
                    ModelCandidateRecord.admin_order.asc(),
                    ModelCandidateRecord.id.asc(),
                )
            )
        )
        usable: list[ModelCandidateRecord] = []
        excluded: list[dict[str, Any]] = []
        for candidate in candidates:
            reasons: list[str] = []
            if not candidate.enabled:
                reasons.append("candidate_disabled")
            if candidate.cli_id not in self.runtime.adapters:
                reasons.append("cli_not_registered")
            elif (
                requested_model is not None
                and not candidate.supports_model_selection
            ):
                reasons.append("model_selection_not_supported")
            if (
                candidate.supported_environments
                and environment not in candidate.supported_environments
            ):
                reasons.append("environment_incompatible")
            if (
                candidate.supported_task_types
                and task_type not in candidate.supported_task_types
            ):
                reasons.append("task_type_incompatible")
            if (
                candidate.supported_data_scopes
                and data_scope not in candidate.supported_data_scopes
            ):
                reasons.append("data_scope_incompatible")
            if reasons:
                excluded.append(
                    {
                        **self._candidate_payload(candidate),
                        "reasons": reasons,
                    }
                )
            else:
                usable.append(candidate)
        if not usable:
            raise CostAuditError(
                409,
                "NO_COMPATIBLE_MODEL",
                "no enabled model candidate is compatible with this run",
            )

        if requested_model is not None:
            requested_cli = adapter or ""
            matches = [
                item
                for item in usable
                if item.model_id == requested_model
                and item.cli_id == requested_cli
            ]
            if not matches:
                raise CostAuditError(
                    409,
                    "REQUESTED_MODEL_UNAVAILABLE",
                    "the requested pinned model is not available",
                )
            selected = matches[0]
            source = "pinned"
            reason_code = "pinned_model"
            reason_text = "Agent pinned configuration selected an available model."
        else:
            selected = None
            source = ""
            reason_code = ""
            reason_text = ""
            if previous_cli and previous_model:
                previous = [
                    item
                    for item in usable
                    if item.cli_id == previous_cli
                    and item.model_id == previous_model
                ]
                if previous:
                    selected = previous[0]
                    source = "session_compatible"
                    reason_code = "current_session_compatible"
                    reason_text = (
                        "The current chat session's compatible model was reused."
                    )
            default_id = rule_payload.get(
                "default_chat_candidate_id"
            )
            if selected is None and task_type == "chat" and default_id:
                selected = next(
                    (item for item in usable if item.id == default_id),
                    None,
                )
                if selected is not None:
                    source = "default_chat_candidate"
                    reason_code = "chat_default_candidate"
                    reason_text = (
                        "The administrator's default chat candidate was used."
                    )
            if selected is None:
                allowed = [
                    tier
                    for tier in rule_payload["allowed_tiers"]
                    if tier in TIER_ORDER
                ]
                if not allowed:
                    allowed = ["standard", "high"]
                desired = str(rule_payload["default_tier"])
                desired_rank = TIER_ORDER.get(desired, 1)
                eligible_tiers = [
                    tier
                    for tier in allowed
                    if TIER_ORDER[tier] >= desired_rank
                ]
                if not eligible_tiers:
                    eligible_tiers = [
                        tier
                        for tier in TIER_ORDER
                        if tier in allowed
                        and TIER_ORDER[tier] >= desired_rank
                    ]
                for tier in sorted(
                    eligible_tiers, key=lambda item: TIER_ORDER[item]
                ):
                    pool = [
                        item for item in usable if item.tier == tier
                    ]
                    if pool:
                        selected = pool[0]
                        break
                if selected is None:
                    raise CostAuditError(
                        409,
                        "NO_COMPATIBLE_MODEL",
                        "no compatible model satisfies the configured tier",
                    )
                source = "rule"
                reason_code = "tier_rule"
                reason_text = (
                    f"Rule selected the first ordered {selected.tier} model."
                )

        price = database.scalar(
            select(ModelPriceVersionRecord)
            .where(
                ModelPriceVersionRecord.company_id == company_id,
                ModelPriceVersionRecord.candidate_id == selected.id,
                ModelPriceVersionRecord.effective_at <= now,
            )
            .order_by(
                ModelPriceVersionRecord.effective_at.desc(),
                ModelPriceVersionRecord.created_at.desc(),
            )
            .limit(1)
        )
        price_snapshot = None
        if price is not None:
            price_snapshot = {
                "price_version_id": price.id,
                "candidate_id": price.candidate_id,
                "version": price.version,
                "currency": price.currency,
                "input_price": _decimal_str(price.input_price),
                "output_price": _decimal_str(price.output_price),
                "cache_read_price": _decimal_str(
                    price.cache_read_price
                ),
                "cache_write_price": _decimal_str(
                    price.cache_write_price
                ),
                "unit_tokens": price.unit_tokens,
                "effective_at": _iso(price.effective_at),
                "source": price.source,
                "billing_semantics": dict(
                    price.billing_semantics or {}
                ),
            }
        return (
            selected,
            source,
            rule_payload,
            [
                self._candidate_payload(item)
                for item in usable
            ],
            excluded,
            price_snapshot,
        )

    def _admission_from_row(
        self,
        decision: RoutingDecisionRecord,
        reservation: QuotaReservationRecord,
    ) -> Admission:
        return Admission(
            company_id=decision.company_id,
            user_id=decision.user_id,
            run_kind=decision.run_kind,
            platform_run_id=decision.platform_run_id,
            candidate_id=decision.selected_candidate_id,
            cli_id=decision.selected_cli,
            model_id=decision.selected_model,
            tier=decision.selected_tier,
            selection_source=decision.selection_source,
            rule_version=decision.rule_version,
            reason_code=decision.reason_code,
            reason_text=decision.reason_text,
            price_snapshot=(
                dict(decision.price_snapshot)
                if decision.price_snapshot
                else None
            ),
            reserved_tokens=reservation.reserved_tokens,
        )

    def admit_run_sync(
        self,
        database: Any,
        *,
        company_id: str,
        user_id: str,
        run_kind: str,
        platform_run_id: str,
        task_type: str,
        adapter: str,
        environment: str,
        requested_model: str | None = None,
        data_scope: str = "internal",
        previous_cli: str | None = None,
        previous_model: str | None = None,
        request_id: str | None = None,
        agent_id: str | None = None,
        project_id: str | None = None,
        related_task_id: str | None = None,
    ) -> Admission:
        if run_kind not in RUN_KINDS:
            raise CostAuditError(
                422, "INVALID_RUN_KIND", "run kind is invalid"
            )
        if task_type not in TASK_TYPES:
            task_type = "task_generic"
        existing_decision = database.scalar(
            select(RoutingDecisionRecord).where(
                RoutingDecisionRecord.company_id == company_id,
                RoutingDecisionRecord.run_kind == run_kind,
                RoutingDecisionRecord.platform_run_id == platform_run_id,
            )
        )
        existing_reservation = database.scalar(
            select(QuotaReservationRecord).where(
                QuotaReservationRecord.company_id == company_id,
                QuotaReservationRecord.run_kind == run_kind,
                QuotaReservationRecord.platform_run_id == platform_run_id,
            )
        )
        if existing_decision is not None and existing_reservation is not None:
            self._validate_existing_candidate_sync(
                database,
                existing_decision,
                task_type=task_type,
                environment=environment,
                data_scope=data_scope,
            )
            if existing_reservation.status != "reserved":
                raise CostAuditError(
                    409,
                    "QUOTA_RESERVATION_NOT_ACTIVE",
                    "this run's quota reservation is already resolved",
                )
            return self._admission_from_row(
                existing_decision, existing_reservation
            )

        settings, _policy = self.ensure_defaults_sync(
            database, company_id
        )
        now = _utc_naive(self.clock())
        (
            selected,
            source,
            rule,
            candidate_snapshot,
            excluded,
            price_snapshot,
        ) = self._select_candidate_sync(
            database,
            company_id=company_id,
            task_type=task_type,
            adapter=adapter,
            environment=environment,
            requested_model=requested_model,
            data_scope=data_scope,
            previous_cli=previous_cli,
            previous_model=previous_model,
            now=now,
        )
        period = self._ensure_period_sync(
            database,
            company_id,
            user_id,
            now=now,
            for_update=True,
        )
        reserve_tokens = {
            "chat": settings.reserve_chat_tokens,
            "task": settings.reserve_task_tokens,
            "inbox_analysis": settings.reserve_inbox_analysis_tokens,
            "inbox_advancement": (
                settings.reserve_inbox_advancement_tokens
            ),
        }[run_kind]
        if (
            not period.unlimited
            and period.limit_tokens is not None
            and (
                period.settled_tokens
                + period.reserved_tokens
                + reserve_tokens
                > period.limit_tokens
            )
        ):
            raise CostAuditError(
                429,
                "TOKEN_QUOTA_EXCEEDED",
                "this month's token quota cannot admit another run",
            )
        reason_code = (
            "pinned_model"
            if requested_model is not None
            else "session_rule"
            if source == "session_compatible"
            else "rule_route"
        )
        reason_text = (
            f"Selected {selected.cli_id}/{selected.model_id} through "
            f"{source}; exclusions and ordering were recorded."
        )
        decision = RoutingDecisionRecord(
            id=str(uuid.uuid4()),
            company_id=company_id,
            user_id=user_id,
            run_kind=run_kind,
            platform_run_id=platform_run_id,
            task_type=task_type,
            candidate_snapshot=candidate_snapshot,
            excluded_candidates=excluded,
            selected_candidate_id=selected.id,
            selected_cli=selected.cli_id,
            selected_model=selected.model_id,
            requested_model=requested_model,
            selected_tier=selected.tier,
            selection_source=source,
            rule_version=str(rule.get("rule_version")),
            reason_code=reason_code,
            reason_text=reason_text[:500],
            price_snapshot=price_snapshot,
            decided_at=now,
        )
        reservation = QuotaReservationRecord(
            id=str(uuid.uuid4()),
            company_id=company_id,
            user_id=user_id,
            quota_period_id=period.id,
            run_kind=run_kind,
            platform_run_id=platform_run_id,
            runtime_run_id=None,
            reserved_tokens=reserve_tokens,
            final_tokens=None,
            status="reserved",
            overage=False,
            reservation_version=1,
            settlement_source=None,
            resolution_key=None,
            evidence_summary=None,
            unknown_reason=None,
            request_id=request_id[:64] if request_id else None,
            settled_at=None,
            created_at=now,
            updated_at=now,
        )
        database.add_all([decision, reservation])
        period.reserved_tokens += reserve_tokens
        period.reservation_count += 1
        period.unsettled_count += 1
        period.version += 1
        period.updated_at = now
        return Admission(
            company_id=company_id,
            user_id=user_id,
            run_kind=run_kind,
            platform_run_id=platform_run_id,
            candidate_id=selected.id,
            cli_id=selected.cli_id,
            model_id=selected.model_id,
            tier=selected.tier,
            selection_source=source,
            rule_version=str(rule.get("rule_version")),
            reason_code=reason_code,
            reason_text=reason_text,
            price_snapshot=price_snapshot,
            reserved_tokens=reserve_tokens,
        )

    def _validate_existing_candidate_sync(
        self,
        database: Any,
        decision: RoutingDecisionRecord,
        *,
        task_type: str,
        environment: str,
        data_scope: str,
    ) -> None:
        candidate = database.get(
            ModelCandidateRecord, decision.selected_candidate_id
        )
        if (
            candidate is None
            or candidate.company_id != decision.company_id
            or not candidate.enabled
            or candidate.cli_id not in self.runtime.adapters
            or (
                candidate.supported_environments
                and environment not in candidate.supported_environments
            )
            or (
                candidate.supported_task_types
                and task_type not in candidate.supported_task_types
            )
            or (
                candidate.supported_data_scopes
                and data_scope not in candidate.supported_data_scopes
            )
        ):
            raise CostAuditError(
                409,
                "ROUTED_MODEL_UNAVAILABLE",
                "the previously selected model is no longer available",
            )

    # --- quota views and administration ----------------------------------

    def _quota_payload(
        self, period: UserQuotaPeriodRecord
    ) -> dict[str, Any]:
        finite_limit = (
            period.limit_tokens if not period.unlimited else None
        )
        remaining = (
            None
            if finite_limit is None
            else finite_limit - period.settled_tokens - period.reserved_tokens
        )
        return {
            "period_id": period.id,
            "company_id": period.company_id,
            "user_id": period.user_id,
            "period_start": _iso(period.period_start),
            "period_end": _iso(period.period_end),
            "timezone": period.timezone,
            "unlimited": bool(period.unlimited),
            "limit_tokens": finite_limit,
            "settled_tokens": period.settled_tokens,
            "reserved_tokens": period.reserved_tokens,
            "unknown_tokens": period.unknown_tokens,
            "remaining_tokens": remaining,
            "reservation_count": period.reservation_count,
            "unsettled_count": period.unsettled_count,
            "unknown_count": period.unknown_count,
            "over_limit": bool(
                finite_limit is not None
                and period.settled_tokens
                + period.reserved_tokens
                > finite_limit
            ),
            "version": period.version,
        }

    def current_quota(self, principal: Principal) -> dict[str, Any]:
        with self.session_factory.begin() as database:
            period = self._ensure_period_sync(
                database, principal.company_id, principal.user_id
            )
            return self._quota_payload(period)

    def list_user_quotas(
        self, principal: Principal
    ) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory.begin() as database:
            users = list(
                database.scalars(
                    select(UserRecord)
                    .where(UserRecord.company_id == principal.company_id)
                    .order_by(UserRecord.display_name, UserRecord.id)
                )
            )
            quotas = [
                self._quota_payload(
                    self._ensure_period_sync(
                        database,
                        principal.company_id,
                        user.id,
                    )
                )
                for user in users
            ]
        return {"quotas": quotas}

    def set_user_quota(
        self,
        principal: Principal,
        user_id: str,
        *,
        unlimited: bool,
        limit_tokens: int | None,
        expected_version: int | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        if not unlimited and (
            limit_tokens is None or limit_tokens < 0
        ):
            raise CostAuditError(
                422,
                "INVALID_TOKEN_LIMIT",
                "a finite quota requires a non-negative token limit",
            )
        with self.session_factory.begin() as database:
            user = database.scalar(
                select(UserRecord).where(
                    UserRecord.id == user_id,
                    UserRecord.company_id == principal.company_id,
                )
            )
            if user is None:
                raise CostAuditError(
                    404, "USER_NOT_FOUND", "user not found"
                )
            period = self._ensure_period_sync(
                database,
                principal.company_id,
                user_id,
                for_update=True,
                updated_by=principal.user_id,
            )
            if (
                expected_version is not None
                and expected_version != period.version
            ):
                raise CostAuditError(
                    409,
                    "VERSION_CONFLICT",
                    "quota was changed by another request",
                )
            period.unlimited = unlimited
            period.limit_tokens = None if unlimited else limit_tokens
            period.version += 1
            period.updated_by = principal.user_id
            period.updated_at = _utc_naive(self.clock())
            self.append_audit_sync(
                database,
                company_id=principal.company_id,
                actor_id=principal.user_id,
                action="cost.quota.update",
                resource_type="user_quota",
                resource_id=period.id,
                result_category="success",
                request_id=request_id,
                metadata={
                    "user_id": user_id,
                    "unlimited": unlimited,
                    "limit_tokens": limit_tokens,
                    "version": period.version,
                },
            )
            return self._quota_payload(period)

    def get_settings(self, principal: Principal) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory.begin() as database:
            settings, policy = self.ensure_defaults_sync(
                database, principal.company_id
            )
            return {
                "timezone": settings.timezone,
                "unlimited_monthly_tokens": (
                    settings.unlimited_monthly_tokens
                ),
                "monthly_token_limit": settings.monthly_token_limit,
                "reserve_tokens": {
                    "chat": settings.reserve_chat_tokens,
                    "task": settings.reserve_task_tokens,
                    "inbox_analysis": (
                        settings.reserve_inbox_analysis_tokens
                    ),
                    "inbox_advancement": (
                        settings.reserve_inbox_advancement_tokens
                    ),
                },
                "version": settings.version,
                "sensitive_rule_version": policy.rule_version,
            }

    def update_settings(
        self,
        principal: Principal,
        *,
        timezone: str,
        unlimited_monthly_tokens: bool,
        monthly_token_limit: int | None,
        reserve_tokens: dict[str, int],
        expected_version: int,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        try:
            ZoneInfo(timezone)
        except ZoneInfoNotFoundError as exc:
            raise CostAuditError(
                422, "INVALID_TIMEZONE", "timezone is not an IANA name"
            ) from exc
        if not unlimited_monthly_tokens and (
            monthly_token_limit is None or monthly_token_limit < 0
        ):
            raise CostAuditError(
                422,
                "INVALID_TOKEN_LIMIT",
                "a finite quota requires a non-negative token limit",
            )
        required = {
            "chat",
            "task",
            "inbox_analysis",
            "inbox_advancement",
        }
        if set(reserve_tokens) != required or any(
            not isinstance(value, int) or value <= 0
            for value in reserve_tokens.values()
        ):
            raise CostAuditError(
                422,
                "INVALID_RESERVE_VALUES",
                "all reserve values must be positive integers",
            )
        with self.session_factory.begin() as database:
            settings, _policy = self.ensure_defaults_sync(
                database, principal.company_id
            )
            settings = database.scalar(
                select(CompanyCostSettingRecord)
                .where(
                    CompanyCostSettingRecord.company_id
                    == principal.company_id
                )
                .with_for_update()
            )
            if settings is None:
                raise RuntimeError("cost settings disappeared")
            if settings.version != expected_version:
                raise CostAuditError(
                    409,
                    "VERSION_CONFLICT",
                    "cost settings were changed by another request",
                )
            previous_timezone = settings.timezone
            settings.timezone = timezone
            settings.unlimited_monthly_tokens = unlimited_monthly_tokens
            settings.monthly_token_limit = (
                None if unlimited_monthly_tokens else monthly_token_limit
            )
            settings.reserve_chat_tokens = reserve_tokens["chat"]
            settings.reserve_task_tokens = reserve_tokens["task"]
            settings.reserve_inbox_analysis_tokens = reserve_tokens[
                "inbox_analysis"
            ]
            settings.reserve_inbox_advancement_tokens = reserve_tokens[
                "inbox_advancement"
            ]
            settings.version += 1
            settings.updated_by = principal.user_id
            settings.updated_at = _utc_naive(self.clock())
            self.append_audit_sync(
                database,
                company_id=principal.company_id,
                actor_id=principal.user_id,
                action="cost.settings.update",
                resource_type="company_cost_settings",
                resource_id=principal.company_id,
                result_category="success",
                request_id=request_id,
                metadata={
                    "old_timezone": previous_timezone,
                    "new_timezone": timezone,
                    "unlimited": unlimited_monthly_tokens,
                    "limit_tokens": monthly_token_limit,
                    "version": settings.version,
                },
            )
            return {
                "timezone": settings.timezone,
                "unlimited_monthly_tokens": (
                    settings.unlimited_monthly_tokens
                ),
                "monthly_token_limit": settings.monthly_token_limit,
                "reserve_tokens": reserve_tokens,
                "version": settings.version,
            }

    def list_models(self, principal: Principal) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory.begin() as database:
            self.ensure_defaults_sync(database, principal.company_id)
            rows = list(
                database.scalars(
                    select(ModelCandidateRecord)
                    .where(
                        ModelCandidateRecord.company_id
                        == principal.company_id
                    )
                    .order_by(
                        ModelCandidateRecord.admin_order,
                        ModelCandidateRecord.id,
                    )
                )
            )
            prices = list(
                database.scalars(
                    select(ModelPriceVersionRecord)
                    .where(
                        ModelPriceVersionRecord.company_id
                        == principal.company_id
                    )
                    .order_by(
                        ModelPriceVersionRecord.candidate_id,
                        ModelPriceVersionRecord.effective_at.desc(),
                    )
                )
            )
        return {
            "models": [
                {
                    **self._candidate_payload(row),
                    "enabled": row.enabled,
                    "adapter_registered": (
                        row.cli_id in self.runtime.adapters
                    ),
                    "adapter_supports_model": (
                        self.runtime.adapters[row.cli_id]
                        .capabilities.supports_model_id
                        if row.cli_id in self.runtime.adapters
                        else False
                    ),
                    "prices": [
                        self._price_payload(price)
                        for price in prices
                        if price.candidate_id == row.id
                    ],
                }
                for row in rows
            ]
        }

    @staticmethod
    def _price_payload(
        price: ModelPriceVersionRecord
    ) -> dict[str, Any]:
        return {
            "price_version_id": price.id,
            "currency": price.currency,
            "input_price": _decimal_str(price.input_price),
            "output_price": _decimal_str(price.output_price),
            "cache_read_price": _decimal_str(price.cache_read_price),
            "cache_write_price": _decimal_str(price.cache_write_price),
            "unit_tokens": price.unit_tokens,
            "effective_at": _iso(price.effective_at),
            "version": price.version,
            "source": price.source,
            "billing_semantics": dict(price.billing_semantics or {}),
            "created_at": _iso(price.created_at),
        }

    def create_model(
        self,
        principal: Principal,
        *,
        cli_id: str,
        model_id: str,
        tier: str,
        supported_task_types: list[str],
        supported_data_scopes: list[str],
        supported_environments: list[str],
        admin_order: int,
        enabled: bool,
        supports_model_selection: bool,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        self._validate_candidate_fields(
            cli_id=cli_id,
            model_id=model_id,
            tier=tier,
            supported_task_types=supported_task_types,
            supported_environments=supported_environments,
            admin_order=admin_order,
        )
        now = _utc_naive(self.clock())
        record = ModelCandidateRecord(
            id=str(uuid.uuid4()),
            company_id=principal.company_id,
            cli_id=cli_id,
            model_id=model_id,
            enabled=enabled,
            tier=tier,
            supported_task_types=sorted(set(supported_task_types)),
            supported_data_scopes=sorted(
                set(supported_data_scopes)
            ),
            supported_environments=sorted(
                set(supported_environments)
            ),
            admin_order=admin_order,
            supports_model_selection=supports_model_selection,
            revision=1,
            created_by=principal.user_id,
            updated_by=principal.user_id,
            created_at=now,
            updated_at=now,
        )
        try:
            with self.session_factory.begin() as database:
                database.add(record)
                self.append_audit_sync(
                    database,
                    company_id=principal.company_id,
                    actor_id=principal.user_id,
                    action="cost.model.create",
                    resource_type="model_candidate",
                    resource_id=record.id,
                    result_category="success",
                    request_id=request_id,
                    metadata={
                        "cli_id": cli_id,
                        "model_id": model_id,
                        "tier": tier,
                        "enabled": enabled,
                    },
                )
        except IntegrityError as exc:
            raise CostAuditError(
                409,
                "MODEL_CANDIDATE_EXISTS",
                "this CLI and model are already configured",
            ) from exc
        return self._candidate_payload(record) | {
            "enabled": record.enabled
        }

    def update_model(
        self,
        principal: Principal,
        candidate_id: str,
        *,
        expected_revision: int,
        enabled: bool | None = None,
        tier: str | None = None,
        supported_task_types: list[str] | None = None,
        supported_data_scopes: list[str] | None = None,
        supported_environments: list[str] | None = None,
        admin_order: int | None = None,
        supports_model_selection: bool | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory.begin() as database:
            record = database.scalar(
                select(ModelCandidateRecord)
                .where(
                    ModelCandidateRecord.id == candidate_id,
                    ModelCandidateRecord.company_id
                    == principal.company_id,
                )
                .with_for_update()
            )
            if record is None:
                raise CostAuditError(
                    404, "MODEL_NOT_FOUND", "model candidate not found"
                )
            if record.revision != expected_revision:
                raise CostAuditError(
                    409,
                    "VERSION_CONFLICT",
                    "model candidate was changed by another request",
                )
            next_tier = tier or record.tier
            next_types = (
                supported_task_types
                if supported_task_types is not None
                else list(record.supported_task_types or [])
            )
            next_envs = (
                supported_environments
                if supported_environments is not None
                else list(record.supported_environments or [])
            )
            next_order = (
                admin_order
                if admin_order is not None
                else record.admin_order
            )
            self._validate_candidate_fields(
                cli_id=record.cli_id,
                model_id=record.model_id,
                tier=next_tier,
                supported_task_types=next_types,
                supported_environments=next_envs,
                admin_order=next_order,
            )
            if enabled is not None:
                record.enabled = enabled
            record.tier = next_tier
            if supported_task_types is not None:
                record.supported_task_types = sorted(
                    set(supported_task_types)
                )
            if supported_data_scopes is not None:
                record.supported_data_scopes = sorted(
                    set(supported_data_scopes)
                )
            if supported_environments is not None:
                record.supported_environments = sorted(
                    set(supported_environments)
                )
            if admin_order is not None:
                record.admin_order = admin_order
            if supports_model_selection is not None:
                record.supports_model_selection = (
                    supports_model_selection
                )
            record.revision += 1
            record.updated_by = principal.user_id
            record.updated_at = _utc_naive(self.clock())
            self.append_audit_sync(
                database,
                company_id=principal.company_id,
                actor_id=principal.user_id,
                action="cost.model.update",
                resource_type="model_candidate",
                resource_id=record.id,
                result_category="success",
                request_id=request_id,
                metadata={
                    "enabled": record.enabled,
                    "tier": record.tier,
                    "admin_order": record.admin_order,
                    "revision": record.revision,
                },
            )
            return self._candidate_payload(record) | {
                "enabled": record.enabled
            }

    def _validate_candidate_fields(
        self,
        *,
        cli_id: str,
        model_id: str,
        tier: str,
        supported_task_types: list[str],
        supported_environments: list[str],
        admin_order: int,
    ) -> None:
        if not re.fullmatch(r"[a-z0-9_.-]{1,64}", cli_id):
            raise CostAuditError(
                422, "INVALID_CLI_ID", "CLI identifier is invalid"
            )
        if cli_id not in self.runtime.adapters:
            raise CostAuditError(
                422, "CLI_NOT_REGISTERED", "CLI adapter is not registered"
            )
        if (
            not model_id.strip()
            or len(model_id) > 128
            or model_id.startswith("-")
        ):
            raise CostAuditError(
                422, "INVALID_MODEL_ID", "model identifier is invalid"
            )
        if tier not in TIER_ORDER:
            raise CostAuditError(
                422, "INVALID_TIER", "tier must be economy, standard or high"
            )
        if not supported_task_types or any(
            item not in TASK_TYPES for item in supported_task_types
        ):
            raise CostAuditError(
                422,
                "INVALID_TASK_TYPES",
                "supported task types contain an unknown value",
            )
        if any(
            environment not in self.runtime.environments
            for environment in supported_environments
        ):
            raise CostAuditError(
                422,
                "INVALID_ENVIRONMENTS",
                "supported environments must be registered",
            )
        adapter = self.runtime.adapters[cli_id]
        if not adapter.capabilities.supports_model_id:
            raise CostAuditError(
                422,
                "MODEL_SELECTION_UNSUPPORTED",
                "the selected adapter cannot accept a model identifier",
            )
        if not isinstance(admin_order, int) or admin_order < 0:
            raise CostAuditError(
                422,
                "INVALID_MODEL_ORDER",
                "admin order must be a non-negative integer",
            )

    def add_price(
        self,
        principal: Principal,
        candidate_id: str,
        *,
        currency: str,
        input_price: str,
        output_price: str,
        cache_read_price: str | None,
        cache_write_price: str | None,
        unit_tokens: int,
        effective_at: str,
        version: str,
        source: str,
        billing_semantics: dict[str, Any],
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        normalized_currency = currency.strip().upper()
        if not re.fullmatch(r"[A-Z]{3,8}", normalized_currency):
            raise CostAuditError(
                422, "INVALID_CURRENCY", "currency code is invalid"
            )
        if unit_tokens <= 0:
            raise CostAuditError(
                422, "INVALID_PRICE_UNIT", "price unit must be positive"
            )
        prices: dict[str, Decimal | None] = {}
        for field, raw in {
            "input_price": input_price,
            "output_price": output_price,
            "cache_read_price": cache_read_price,
            "cache_write_price": cache_write_price,
        }.items():
            if raw is None:
                prices[field] = None
                continue
            value = _decimal(raw)
            if value is None or value < 0:
                raise CostAuditError(
                    422, "INVALID_PRICE", f"{field} is invalid"
                )
            prices[field] = value
        try:
            effective = datetime.fromisoformat(
                effective_at.replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise CostAuditError(
                422,
                "INVALID_EFFECTIVE_TIME",
                "effective_at must be ISO-8601",
            ) from exc
        record = ModelPriceVersionRecord(
            id=str(uuid.uuid4()),
            company_id=principal.company_id,
            candidate_id=candidate_id,
            currency=normalized_currency,
            input_price=prices["input_price"],
            output_price=prices["output_price"],
            cache_read_price=prices["cache_read_price"],
            cache_write_price=prices["cache_write_price"],
            unit_tokens=unit_tokens,
            effective_at=_utc_naive(effective),
            version=version.strip()[:128],
            source=source.strip()[:255],
            billing_semantics=safe_metadata(billing_semantics),
            created_by=principal.user_id,
            created_at=_utc_naive(self.clock()),
        )
        try:
            with self.session_factory.begin() as database:
                candidate = database.scalar(
                    select(ModelCandidateRecord).where(
                        ModelCandidateRecord.id == candidate_id,
                        ModelCandidateRecord.company_id
                        == principal.company_id,
                    )
                )
                if candidate is None:
                    raise CostAuditError(
                        404,
                        "MODEL_NOT_FOUND",
                        "model candidate not found",
                    )
                database.add(record)
                self.append_audit_sync(
                    database,
                    company_id=principal.company_id,
                    actor_id=principal.user_id,
                    action="cost.price.create",
                    resource_type="model_price_version",
                    resource_id=record.id,
                    result_category="success",
                    request_id=request_id,
                    metadata={
                        "candidate_id": candidate_id,
                        "currency": normalized_currency,
                        "version": record.version,
                    },
                )
        except IntegrityError as exc:
            raise CostAuditError(
                409,
                "PRICE_VERSION_EXISTS",
                "this model already has the requested price version",
            ) from exc
        return self._price_payload(record)

    def list_rules(self, principal: Principal) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory.begin() as database:
            self.ensure_defaults_sync(database, principal.company_id)
            rows = list(
                database.scalars(
                    select(RoutingRuleRecord)
                    .where(
                        RoutingRuleRecord.company_id
                        == principal.company_id
                    )
                    .order_by(RoutingRuleRecord.task_type)
                )
            )
        return {
            "rules": [
                self._rule_payload(row) | {"rule_id": row.id}
                for row in rows
            ]
        }

    def update_rule(
        self,
        principal: Principal,
        task_type: str,
        *,
        default_tier: str,
        allowed_tiers: list[str],
        default_chat_candidate_id: str | None,
        allow_user_model_selection: bool,
        expected_version: int,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        if task_type not in TASK_TYPES:
            raise CostAuditError(
                422, "INVALID_TASK_TYPE", "task type is invalid"
            )
        if default_tier not in TIER_ORDER or any(
            item not in TIER_ORDER for item in allowed_tiers
        ):
            raise CostAuditError(
                422, "INVALID_TIERS", "routing tiers are invalid"
            )
        with self.session_factory.begin() as database:
            self.ensure_defaults_sync(database, principal.company_id)
            rule = database.scalar(
                select(RoutingRuleRecord)
                .where(
                    RoutingRuleRecord.company_id
                    == principal.company_id,
                    RoutingRuleRecord.task_type == task_type,
                )
                .with_for_update()
            )
            if rule is None:
                raise CostAuditError(
                    404, "RULE_NOT_FOUND", "routing rule not found"
                )
            if rule.rule_version != expected_version:
                raise CostAuditError(
                    409,
                    "VERSION_CONFLICT",
                    "routing rule was changed by another request",
                )
            if default_chat_candidate_id:
                candidate = database.scalar(
                    select(ModelCandidateRecord.id).where(
                        ModelCandidateRecord.id
                        == default_chat_candidate_id,
                        ModelCandidateRecord.company_id
                        == principal.company_id,
                    )
                )
                if candidate is None:
                    raise CostAuditError(
                        404,
                        "MODEL_NOT_FOUND",
                        "default chat candidate not found",
                    )
            rule.default_tier = default_tier
            rule.allowed_tiers = sorted(
                set(allowed_tiers), key=lambda item: TIER_ORDER[item]
            )
            rule.default_chat_candidate_id = (
                default_chat_candidate_id
                if task_type == "chat"
                else None
            )
            rule.allow_user_model_selection = (
                allow_user_model_selection
            )
            rule.rule_version += 1
            rule.updated_by = principal.user_id
            rule.updated_at = _utc_naive(self.clock())
            self.append_audit_sync(
                database,
                company_id=principal.company_id,
                actor_id=principal.user_id,
                action="cost.routing_rule.update",
                resource_type="routing_rule",
                resource_id=rule.id,
                result_category="success",
                request_id=request_id,
                metadata={
                    "task_type": task_type,
                    "default_tier": default_tier,
                    "allowed_tiers": ",".join(allowed_tiers),
                    "rule_version": rule.rule_version,
                },
            )
            return self._rule_payload(rule) | {"rule_id": rule.id}

    def get_sensitive_policy(
        self, principal: Principal
    ) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory.begin() as database:
            policy = self._ensure_policy_sync(
                database, principal.company_id
            )
            return {
                "rule_version": policy.rule_version,
                "rules": dict(policy.rules or {}),
            }

    def update_sensitive_policy(
        self,
        principal: Principal,
        *,
        rule_version: str,
        rules: dict[str, str],
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,32}", rule_version):
            raise CostAuditError(
                422,
                "INVALID_RULE_VERSION",
                "sensitive rule version is invalid",
            )
        if not rules or len(rules) > 50:
            raise CostAuditError(
                422,
                "INVALID_SENSITIVE_RULES",
                "sensitive policy must contain 1 to 50 rules",
            )
        normalized: dict[str, str] = {}
        for name, pattern in rules.items():
            if (
                not re.fullmatch(r"[a-z0-9_.-]{1,64}", name)
                or not isinstance(pattern, str)
                or not pattern
                or len(pattern) > 2000
            ):
                raise CostAuditError(
                    422,
                    "INVALID_SENSITIVE_RULES",
                    "a sensitive rule is invalid",
                )
            try:
                re.compile(pattern)
            except re.error as exc:
                raise CostAuditError(
                    422,
                    "INVALID_SENSITIVE_RULES",
                    "a sensitive rule pattern is invalid",
                ) from exc
            normalized[name] = pattern
        with self.session_factory.begin() as database:
            policy = self._ensure_policy_sync(
                database, principal.company_id
            )
            policy = database.get(
                SensitiveInputPolicyRecord,
                principal.company_id,
                with_for_update=True,
            )
            if policy is None:
                raise RuntimeError("sensitive policy disappeared")
            policy.rule_version = rule_version
            policy.rules = normalized
            policy.updated_by = principal.user_id
            policy.updated_at = _utc_naive(self.clock())
            self.append_audit_sync(
                database,
                company_id=principal.company_id,
                actor_id=principal.user_id,
                action="security.sensitive_policy.update",
                resource_type="sensitive_input_policy",
                resource_id=principal.company_id,
                result_category="success",
                request_id=request_id,
                metadata={
                    "rule_version": rule_version,
                    "rule_count": len(normalized),
                    "rule_names": ",".join(normalized),
                },
            )
            return {
                "rule_version": rule_version,
                "rules": normalized,
            }

    # --- usage settlement -------------------------------------------------

    def _price_estimate(
        self,
        *,
        price: dict[str, Any] | None,
        input_tokens: int | None,
        output_tokens: int | None,
        cache_read: int | None,
        cache_write: int | None,
    ) -> tuple[Decimal | None, str | None, str | None]:
        if not price:
            return None, None, "price_snapshot_missing"
        currency = price.get("currency")
        unit = _int_or_none(price.get("unit_tokens"))
        prices = {
            "input": _decimal(price.get("input_price")),
            "output": _decimal(price.get("output_price")),
            "cache_read": _decimal(price.get("cache_read_price")),
            "cache_write": _decimal(price.get("cache_write_price")),
        }
        if (
            not currency
            or not unit
            or prices["input"] is None
            or prices["output"] is None
            or input_tokens is None
            or output_tokens is None
        ):
            return None, currency, "required_price_or_tokens_unknown"
        total = (
            Decimal(input_tokens) * prices["input"]
            + Decimal(output_tokens) * prices["output"]
        )
        if cache_read is not None and prices["cache_read"] is not None:
            total += Decimal(cache_read) * prices["cache_read"]
        if cache_write is not None and prices["cache_write"] is not None:
            total += Decimal(cache_write) * prices["cache_write"]
        return total / Decimal(unit), str(currency), None

    def _normalize_usage_sync(
        self,
        database: Any,
        *,
        company_id: str,
        user_id: str,
        run_kind: str,
        platform_run_id: str,
        reservation: QuotaReservationRecord,
        decision: RoutingDecisionRecord,
        usage: dict[str, Any] | None,
        cli_id: str,
        selected_model: str,
        runtime_run_id: str | None,
        session_ref: str | None,
        started: bool,
        agent_id: str | None,
        project_id: str | None,
        related_task_id: str | None,
    ) -> dict[str, Any]:
        raw = dict(usage or {})
        input_tokens = _int_or_none(raw.get("input_tokens"))
        output_tokens = _int_or_none(raw.get("output_tokens"))
        cache_read = _int_or_none(raw.get("cache_read_tokens"))
        cache_write = _int_or_none(raw.get("cache_write_tokens"))
        reasoning = _int_or_none(raw.get("reasoning_tokens"))
        cumulative = raw.get("is_cumulative") is True
        usage_scope = (
            "cli_session"
            if cumulative and session_ref
            else str(raw.get("usage_scope") or "run")
        )
        usage_mode = (
            "cumulative"
            if cumulative
            else str(raw.get("usage_mode") or "delta")
        )
        unknown_reason: str | None = None
        if usage_scope == "cli_session" and cumulative:
            baseline = database.scalar(
                select(UsageBaselineRecord).where(
                    UsageBaselineRecord.company_id == company_id,
                    UsageBaselineRecord.actor_id == user_id,
                    UsageBaselineRecord.cli_id == cli_id,
                    UsageBaselineRecord.session_ref == session_ref,
                    UsageBaselineRecord.metric_version == "v1",
                )
            )
            if baseline is None:
                unknown_reason = "cli_session_baseline_missing"
            else:
                values = {
                    "input": (
                        input_tokens,
                        baseline.input_tokens,
                    ),
                    "output": (
                        output_tokens,
                        baseline.output_tokens,
                    ),
                    "cache_read": (
                        cache_read,
                        baseline.cache_read_tokens,
                    ),
                    "cache_write": (
                        cache_write,
                        baseline.cache_write_tokens,
                    ),
                }
                deltas: dict[str, int | None] = {}
                for key, (current, previous) in values.items():
                    if current is None or previous is None:
                        deltas[key] = None
                    elif current < previous:
                        unknown_reason = "cli_session_counter_reset"
                        deltas[key] = None
                    else:
                        deltas[key] = current - previous
                input_tokens = deltas["input"]
                output_tokens = deltas["output"]
                cache_read = deltas["cache_read"]
                cache_write = deltas["cache_write"]
        complete = input_tokens is not None and output_tokens is not None
        total = (
            input_tokens + output_tokens
            if complete
            else None
        )
        if not complete and unknown_reason is None:
            unknown_reason = (
                "usage_not_reported"
                if all(
                    value is None
                    for value in (
                        input_tokens,
                        output_tokens,
                        cache_read,
                        cache_write,
                    )
                )
                else "usage_partial"
            )
        estimate, currency, price_unknown = self._price_estimate(
            price=(
                dict(decision.price_snapshot)
                if decision.price_snapshot
                else None
            ),
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read=cache_read,
            cache_write=cache_write,
        )
        cost_status = (
            "estimated"
            if estimate is not None
            else "partial"
            if not complete
            and any(
                value is not None
                for value in (input_tokens, output_tokens)
            )
            else "unknown"
        )
        cli_cost = _decimal(
            raw.get("cost_usd")
            if raw.get("cost_usd") is not None
            else raw.get("cost")
        )
        cli_currency = raw.get("currency")
        if cli_cost is not None and not cli_currency and raw.get(
            "cost_usd"
        ) is not None:
            cli_currency = "USD"
        source = (
            str(raw.get("source")) if raw.get("source") is not None else None
        )
        return {
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read_tokens": cache_read,
            "cache_write_tokens": cache_write,
            "reasoning_tokens": reasoning,
            "total_tokens": total,
            "complete": complete,
            "unknown_reason": unknown_reason,
            "usage_scope": usage_scope,
            "usage_mode": usage_mode,
            "raw": raw,
            "source": source,
            "is_mock": (
                cli_id == "mock"
                or (source is not None and "mock" in source.lower())
            ),
            "cli_cost": cli_cost,
            "cli_currency": (
                str(cli_currency)[:8].upper()
                if cli_currency
                else None
            ),
            "estimate": estimate,
            "currency": currency,
            "cost_unknown_reason": price_unknown,
            "cost_status": cost_status,
            "runtime_run_id": runtime_run_id,
            "agent_id": agent_id,
            "project_id": project_id,
            "related_task_id": related_task_id,
            "started": started,
            "session_ref": session_ref,
        }

    def _update_quota_on_resolution(
        self,
        period: UserQuotaPeriodRecord,
        reservation: QuotaReservationRecord,
        *,
        final_tokens: int | None,
        status: str,
        now: datetime,
        unknown_reason: str | None = None,
    ) -> None:
        if reservation.status == "reserved":
            period.reserved_tokens = max(
                0, period.reserved_tokens - reservation.reserved_tokens
            )
            period.unsettled_count = max(
                0, period.unsettled_count - 1
            )
        if status == "settled":
            period.settled_tokens += final_tokens or 0
        elif status == "unknown" and reservation.status != "unknown":
            period.unknown_count += 1
        elif (
            reservation.status == "unknown"
            and status == "settled"
        ):
            period.unknown_count = max(0, period.unknown_count - 1)
            period.settled_tokens += final_tokens or 0
        reservation.status = status
        reservation.final_tokens = final_tokens
        reservation.overage = bool(
            final_tokens is not None
            and final_tokens > reservation.reserved_tokens
        )
        reservation.unknown_reason = unknown_reason
        reservation.reservation_version += 1
        reservation.settled_at = now
        reservation.updated_at = now
        period.version += 1
        period.updated_at = now

    def settle_run_sync(
        self,
        database: Any,
        *,
        company_id: str,
        run_kind: str,
        platform_run_id: str,
        usage: dict[str, Any] | None,
        cli_id: str,
        selected_model: str,
        runtime_run_id: str | None,
        session_ref: str | None,
        started: bool,
        cleanup_confirmed: bool,
        agent_id: str | None = None,
        project_id: str | None = None,
        related_task_id: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, Any] | None:
        reservation = database.scalar(
            select(QuotaReservationRecord)
            .where(
                QuotaReservationRecord.company_id == company_id,
                QuotaReservationRecord.run_kind == run_kind,
                QuotaReservationRecord.platform_run_id == platform_run_id,
            )
            .with_for_update()
        )
        if reservation is None:
            return None
        decision = database.scalar(
            select(RoutingDecisionRecord).where(
                RoutingDecisionRecord.company_id == company_id,
                RoutingDecisionRecord.run_kind == run_kind,
                RoutingDecisionRecord.platform_run_id == platform_run_id,
            )
        )
        if decision is None:
            return None
        existing_usage = database.scalar(
            select(RunUsageRecord).where(
                RunUsageRecord.company_id == company_id,
                RunUsageRecord.run_kind == run_kind,
                RunUsageRecord.platform_run_id == platform_run_id,
            )
        )
        if reservation.status in {"settled", "unknown", "released"}:
            if existing_usage is not None:
                return self._usage_payload(existing_usage)
            return None
        normalized = self._normalize_usage_sync(
            database,
            company_id=company_id,
            user_id=reservation.user_id,
            run_kind=run_kind,
            platform_run_id=platform_run_id,
            reservation=reservation,
            decision=decision,
            usage=usage,
            cli_id=cli_id,
            selected_model=selected_model,
            runtime_run_id=runtime_run_id,
            session_ref=session_ref,
            started=started,
            agent_id=agent_id,
            project_id=project_id,
            related_task_id=related_task_id,
        )
        now = _utc_naive(self.clock())
        period = database.scalar(
            select(UserQuotaPeriodRecord)
            .where(
                UserQuotaPeriodRecord.id == reservation.quota_period_id
            )
            .with_for_update()
        )
        if period is None:
            raise RuntimeError("quota period disappeared")
        no_usage = all(
            normalized[key] is None
            for key in (
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
            )
        )
        if no_usage and not started and cleanup_confirmed:
            self._update_quota_on_resolution(
                period,
                reservation,
                final_tokens=None,
                status="released",
                now=now,
            )
            reservation.settlement_source = "runtime_not_started"
            self.append_audit_sync(
                database,
                company_id=company_id,
                actor_id=reservation.user_id,
                action="cost.quota.release",
                resource_type="quota_reservation",
                resource_id=reservation.id,
                result_category="released",
                request_id=request_id,
                metadata={
                    "run_kind": run_kind,
                    "platform_run_id": platform_run_id,
                },
            )
            return None
        status = "settled" if normalized["complete"] else "unknown"
        if status == "unknown" and not no_usage:
            record = self._create_usage_record(
                database,
                reservation=reservation,
                decision=decision,
                normalized=normalized,
                cli_id=cli_id,
                selected_model=selected_model,
                now=now,
            )
        else:
            record = self._create_usage_record(
                database,
                reservation=reservation,
                decision=decision,
                normalized=normalized,
                cli_id=cli_id,
                selected_model=selected_model,
                now=now,
            )
        self._update_quota_on_resolution(
            period,
            reservation,
            final_tokens=normalized["total_tokens"],
            status=status,
            now=now,
            unknown_reason=normalized["unknown_reason"],
        )
        reservation.settlement_source = "runtime_final"
        reservation.runtime_run_id = runtime_run_id
        if session_ref and normalized["runtime_run_id"]:
            self._update_baseline_sync(
                database,
                company_id=company_id,
                actor_id=reservation.user_id,
                cli_id=cli_id,
                session_ref=session_ref,
                run_kind=run_kind,
                platform_run_id=platform_run_id,
                raw=normalized["raw"],
                now=now,
            )
        self.append_audit_sync(
            database,
            company_id=company_id,
            actor_id=reservation.user_id,
            action="run.cost.settle",
            resource_type="quota_reservation",
            resource_id=reservation.id,
            result_category=status,
            request_id=request_id,
            metadata={
                "run_kind": run_kind,
                "platform_run_id": platform_run_id,
                "tokens": normalized["total_tokens"],
                "unknown_reason": normalized["unknown_reason"],
            },
        )
        return self._usage_payload(record)

    def _create_usage_record(
        self,
        database: Any,
        *,
        reservation: QuotaReservationRecord,
        decision: RoutingDecisionRecord,
        normalized: dict[str, Any],
        cli_id: str,
        selected_model: str,
        now: datetime,
    ) -> RunUsageRecord:
        existing = database.scalar(
            select(RunUsageRecord).where(
                RunUsageRecord.company_id == reservation.company_id,
                RunUsageRecord.run_kind == reservation.run_kind,
                RunUsageRecord.platform_run_id
                == reservation.platform_run_id,
            )
        )
        if existing is not None:
            return existing
        record = RunUsageRecord(
            id=str(uuid.uuid4()),
            company_id=reservation.company_id,
            user_id=reservation.user_id,
            run_kind=reservation.run_kind,
            platform_run_id=reservation.platform_run_id,
            runtime_run_id=normalized["runtime_run_id"],
            agent_id=normalized["agent_id"],
            project_id=normalized["project_id"],
            related_task_id=normalized["related_task_id"],
            cli_id=cli_id,
            requested_model=decision.requested_model,
            selected_model=selected_model,
            reported_model=None,
            usage_model=None,
            model_match_status="requested_only",
            usage_scope=normalized["usage_scope"],
            usage_mode=normalized["usage_mode"],
            usage_coverage="complete"
            if normalized["complete"]
            else "incomplete",
            metric_version="v1",
            raw_usage=normalized["raw"],
            normalized_input_tokens=normalized["input_tokens"],
            normalized_output_tokens=normalized["output_tokens"],
            cache_read_tokens=normalized["cache_read_tokens"],
            cache_write_tokens=normalized["cache_write_tokens"],
            reasoning_tokens=normalized["reasoning_tokens"],
            total_tokens=normalized["total_tokens"],
            usage_complete=normalized["complete"],
            source=normalized["source"],
            is_mock=normalized["is_mock"],
            cli_reported_cost=normalized["cli_cost"],
            cli_reported_currency=normalized["cli_currency"],
            estimated_cost=normalized["estimate"],
            estimated_currency=normalized["currency"],
            price_version=(
                str(
                    (decision.price_snapshot or {}).get("version")
                )
                if decision.price_snapshot
                else None
            ),
            price_source=(
                str(
                    (decision.price_snapshot or {}).get("source")
                )
                if decision.price_snapshot
                else None
            ),
            cost_status=normalized["cost_status"],
            cost_unknown_reason=normalized[
                "cost_unknown_reason"
            ],
            created_at=now,
        )
        database.add(record)
        database.flush()
        database.add(
            UsageComponentRecord(
                run_usage_id=record.id,
                component_index=0,
                model=selected_model,
                component="primary",
                raw_usage=normalized["raw"],
                normalized_input_tokens=normalized["input_tokens"],
                normalized_output_tokens=normalized["output_tokens"],
                cache_read_tokens=normalized["cache_read_tokens"],
                cache_write_tokens=normalized["cache_write_tokens"],
                total_tokens=normalized["total_tokens"],
                est_cost=normalized["estimate"],
                currency=normalized["currency"],
                price_version=(
                    str(
                        (decision.price_snapshot or {}).get("version")
                    )
                    if decision.price_snapshot
                    else None
                ),
                price_source=(
                    str(
                        (decision.price_snapshot or {}).get("source")
                    )
                    if decision.price_snapshot
                    else None
                ),
            )
        )
        return record

    def _update_baseline_sync(
        self,
        database: Any,
        *,
        company_id: str,
        actor_id: str,
        cli_id: str,
        session_ref: str,
        run_kind: str,
        platform_run_id: str,
        raw: dict[str, Any],
        now: datetime,
    ) -> None:
        baseline = database.scalar(
            select(UsageBaselineRecord)
            .where(
                UsageBaselineRecord.company_id == company_id,
                UsageBaselineRecord.actor_id == actor_id,
                UsageBaselineRecord.cli_id == cli_id,
                UsageBaselineRecord.session_ref == session_ref,
                UsageBaselineRecord.metric_version == "v1",
            )
            .with_for_update()
        )
        if baseline is None:
            baseline = UsageBaselineRecord(
                id=str(uuid.uuid4()),
                company_id=company_id,
                actor_id=actor_id,
                cli_id=cli_id,
                session_ref=session_ref,
                metric_version="v1",
                input_tokens=None,
                output_tokens=None,
                cache_read_tokens=None,
                cache_write_tokens=None,
                last_run_kind=run_kind,
                last_platform_run_id=platform_run_id,
                status="valid",
                updated_at=now,
            )
            database.add(baseline)
        baseline.input_tokens = _int_or_none(raw.get("input_tokens"))
        baseline.output_tokens = _int_or_none(raw.get("output_tokens"))
        baseline.cache_read_tokens = _int_or_none(
            raw.get("cache_read_tokens")
        )
        baseline.cache_write_tokens = _int_or_none(
            raw.get("cache_write_tokens")
        )
        baseline.last_run_kind = run_kind
        baseline.last_platform_run_id = platform_run_id
        baseline.updated_at = now

    def mark_unknown_sync(
        self,
        database: Any,
        *,
        company_id: str,
        run_kind: str,
        platform_run_id: str,
        reason: str,
    ) -> None:
        reservation = database.scalar(
            select(QuotaReservationRecord)
            .where(
                QuotaReservationRecord.company_id == company_id,
                QuotaReservationRecord.run_kind == run_kind,
                QuotaReservationRecord.platform_run_id == platform_run_id,
            )
            .with_for_update()
        )
        if reservation is None or reservation.status != "reserved":
            return
        period = database.scalar(
            select(UserQuotaPeriodRecord)
            .where(
                UserQuotaPeriodRecord.id == reservation.quota_period_id
            )
            .with_for_update()
        )
        if period is None:
            return
        now = _utc_naive(self.clock())
        self._update_quota_on_resolution(
            period,
            reservation,
            final_tokens=None,
            status="unknown",
            now=now,
            unknown_reason=reason[:255],
        )
        reservation.settlement_source = "service_recovery"

    def recovery_mark_unfinished_unknown(self) -> None:
        with self.session_factory.begin() as database:
            reservations = list(
                database.scalars(
                    select(QuotaReservationRecord)
                    .where(QuotaReservationRecord.status == "reserved")
                    .with_for_update()
                )
            )
            for reservation in reservations:
                self.mark_unknown_sync(
                    database,
                    company_id=reservation.company_id,
                    run_kind=reservation.run_kind,
                    platform_run_id=reservation.platform_run_id,
                    reason="unfinished_after_service_startup",
                )

    def resolve_reservation(
        self,
        principal: Principal,
        reservation_id: str,
        *,
        action: str,
        final_tokens: int | None,
        evidence: str,
        idempotency_key: str,
        expected_version: int,
        request_id: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        if action not in {"settle", "release"}:
            raise CostAuditError(
                422,
                "INVALID_RECONCILIATION_ACTION",
                "action must be settle or release",
            )
        if action == "settle" and (
            final_tokens is None or final_tokens < 0
        ):
            raise CostAuditError(
                422,
                "FINAL_TOKENS_REQUIRED",
                "settle requires non-negative final token count",
            )
        note = redact_text(evidence.strip(), limit=500)
        if not note:
            raise CostAuditError(
                422,
                "EVIDENCE_REQUIRED",
                "reconciliation evidence is required",
            )
        with self.session_factory.begin() as database:
            existing = database.scalar(
                select(CostReconciliationRecord).where(
                    CostReconciliationRecord.company_id
                    == principal.company_id,
                    CostReconciliationRecord.idempotency_key
                    == idempotency_key,
                )
            )
            if existing is not None:
                reservation = database.get(
                    QuotaReservationRecord, existing.reservation_id
                )
                return self._reservation_payload(reservation)
            reservation = database.scalar(
                select(QuotaReservationRecord)
                .where(
                    QuotaReservationRecord.id == reservation_id,
                    QuotaReservationRecord.company_id
                    == principal.company_id,
                )
                .with_for_update()
            )
            if reservation is None:
                raise CostAuditError(
                    404,
                    "RESERVATION_NOT_FOUND",
                    "quota reservation not found",
                )
            if reservation.reservation_version != expected_version:
                raise CostAuditError(
                    409,
                    "VERSION_CONFLICT",
                    "reservation was changed by another request",
                )
            if reservation.status not in {"reserved", "unknown"}:
                raise CostAuditError(
                    409,
                    "RESERVATION_ALREADY_RESOLVED",
                    "reservation is already resolved",
                )
            period = database.scalar(
                select(UserQuotaPeriodRecord)
                .where(
                    UserQuotaPeriodRecord.id
                    == reservation.quota_period_id
                )
                .with_for_update()
            )
            if period is None:
                raise RuntimeError("quota period disappeared")
            now = _utc_naive(self.clock())
            self._update_quota_on_resolution(
                period,
                reservation,
                final_tokens=final_tokens
                if action == "settle"
                else None,
                status="settled" if action == "settle" else "released",
                now=now,
            )
            reservation.settlement_source = "manual_reconciled"
            reservation.resolution_key = idempotency_key
            reservation.evidence_summary = note
            if action == "settle":
                decision = database.scalar(
                    select(RoutingDecisionRecord).where(
                        RoutingDecisionRecord.company_id
                        == principal.company_id,
                        RoutingDecisionRecord.run_kind
                        == reservation.run_kind,
                        RoutingDecisionRecord.platform_run_id
                        == reservation.platform_run_id,
                    )
                )
                usage = database.scalar(
                    select(RunUsageRecord).where(
                        RunUsageRecord.company_id
                        == principal.company_id,
                        RunUsageRecord.run_kind
                        == reservation.run_kind,
                        RunUsageRecord.platform_run_id
                        == reservation.platform_run_id,
                    )
                )
                if usage is None:
                    usage = RunUsageRecord(
                        id=str(uuid.uuid4()),
                        company_id=principal.company_id,
                        user_id=reservation.user_id,
                        run_kind=reservation.run_kind,
                        platform_run_id=reservation.platform_run_id,
                        runtime_run_id=reservation.runtime_run_id,
                        agent_id=None,
                        project_id=None,
                        related_task_id=None,
                        cli_id=(
                            decision.selected_cli
                            if decision is not None
                            else "unknown"
                        ),
                        requested_model=(
                            decision.requested_model
                            if decision is not None
                            else None
                        ),
                        selected_model=(
                            decision.selected_model
                            if decision is not None
                            else "unknown"
                        ),
                        reported_model=None,
                        usage_model=None,
                        model_match_status="requested_only",
                        usage_scope="run",
                        usage_mode="final",
                        usage_coverage="total_only",
                        metric_version="v1",
                        raw_usage={},
                        normalized_input_tokens=None,
                        normalized_output_tokens=None,
                        cache_read_tokens=None,
                        cache_write_tokens=None,
                        reasoning_tokens=None,
                        total_tokens=final_tokens,
                        usage_complete=True,
                        source="manual_reconciled",
                        is_mock=False,
                        cli_reported_cost=None,
                        cli_reported_currency=None,
                        estimated_cost=None,
                        estimated_currency=None,
                        price_version=None,
                        price_source=None,
                        cost_status="unknown",
                        cost_unknown_reason=(
                            "manual_total_has_no_price_breakdown"
                        ),
                        created_at=now,
                    )
                    database.add(usage)
                    database.flush()
                    database.add(
                        UsageComponentRecord(
                            run_usage_id=usage.id,
                            component_index=0,
                            model=usage.selected_model,
                            component="manual_total",
                            raw_usage={},
                            normalized_input_tokens=None,
                            normalized_output_tokens=None,
                            cache_read_tokens=None,
                            cache_write_tokens=None,
                            total_tokens=final_tokens,
                            est_cost=None,
                            currency=None,
                            price_version=None,
                            price_source=None,
                        )
                    )
                else:
                    usage.total_tokens = final_tokens
                    usage.usage_complete = True
                    usage.usage_coverage = "total_only"
                    usage.source = "manual_reconciled"
                    usage.cost_status = "unknown"
                    usage.cost_unknown_reason = (
                        "manual_total_has_no_price_breakdown"
                    )
            reconciliation = CostReconciliationRecord(
                id=str(uuid.uuid4()),
                company_id=principal.company_id,
                reservation_id=reservation.id,
                action=action,
                tokens=final_tokens if action == "settle" else None,
                evidence_summary=note,
                idempotency_key=idempotency_key,
                actor_id=principal.user_id,
                request_id=request_id,
                created_at=now,
            )
            database.add(reconciliation)
            self.append_audit_sync(
                database,
                company_id=principal.company_id,
                actor_id=principal.user_id,
                action="cost.reservation.reconcile",
                resource_type="quota_reservation",
                resource_id=reservation.id,
                result_category=action,
                request_id=request_id,
                metadata={
                    "tokens": final_tokens,
                    "idempotency_key": idempotency_key,
                    "evidence": note,
                },
            )
            return self._reservation_payload(reservation)

    def list_reservations(
        self,
        principal: Principal,
        *,
        status: str | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        limit = max(1, min(limit, 100))
        with self.session_factory() as database:
            query = select(QuotaReservationRecord).where(
                QuotaReservationRecord.company_id
                == principal.company_id
            )
            if status:
                query = query.where(
                    QuotaReservationRecord.status == status
                )
            if cursor:
                cursor_at = datetime.fromisoformat(cursor)
                query = query.where(
                    QuotaReservationRecord.created_at < cursor_at
                )
            rows = list(
                database.scalars(
                    query.order_by(
                        QuotaReservationRecord.created_at.desc(),
                        QuotaReservationRecord.id.desc(),
                    ).limit(limit + 1)
                )
            )
        has_more = len(rows) > limit
        rows = rows[:limit]
        return {
            "reservations": [
                self._reservation_payload(row) for row in rows
            ],
            "next_cursor": (
                rows[-1].created_at.isoformat()
                if has_more and rows
                else None
            ),
        }

    @staticmethod
    def _reservation_payload(
        reservation: QuotaReservationRecord | None,
    ) -> dict[str, Any] | None:
        if reservation is None:
            return None
        return {
            "reservation_id": reservation.id,
            "user_id": reservation.user_id,
            "run_kind": reservation.run_kind,
            "platform_run_id": reservation.platform_run_id,
            "runtime_run_id": reservation.runtime_run_id,
            "reserved_tokens": reservation.reserved_tokens,
            "final_tokens": reservation.final_tokens,
            "status": reservation.status,
            "overage": reservation.overage,
            "reservation_version": reservation.reservation_version,
            "settlement_source": reservation.settlement_source,
            "evidence_summary": reservation.evidence_summary,
            "unknown_reason": reservation.unknown_reason,
            "created_at": _iso(reservation.created_at),
            "settled_at": _iso(reservation.settled_at),
        }

    @staticmethod
    def _usage_payload(record: RunUsageRecord) -> dict[str, Any]:
        return {
            "usage_id": record.id,
            "run_kind": record.run_kind,
            "platform_run_id": record.platform_run_id,
            "runtime_run_id": record.runtime_run_id,
            "user_id": record.user_id,
            "agent_id": record.agent_id,
            "project_id": record.project_id,
            "task_id": record.related_task_id,
            "cli_id": record.cli_id,
            "requested_model": record.requested_model,
            "selected_model": record.selected_model,
            "reported_model": record.reported_model,
            "usage_model": record.usage_model,
            "model_match_status": record.model_match_status,
            "usage_scope": record.usage_scope,
            "usage_mode": record.usage_mode,
            "usage_coverage": record.usage_coverage,
            "input_tokens": record.normalized_input_tokens,
            "output_tokens": record.normalized_output_tokens,
            "cache_read_tokens": record.cache_read_tokens,
            "cache_write_tokens": record.cache_write_tokens,
            "reasoning_tokens": record.reasoning_tokens,
            "total_tokens": record.total_tokens,
            "complete": bool(record.usage_complete),
            "source": record.source,
            "is_mock": bool(record.is_mock),
            "cli_reported_cost": _decimal_str(
                record.cli_reported_cost
            ),
            "cli_reported_currency": record.cli_reported_currency,
            "estimated_cost": _decimal_str(record.estimated_cost),
            "estimated_currency": record.estimated_currency,
            "price_version": record.price_version,
            "cost_status": record.cost_status,
            "cost_unknown_reason": record.cost_unknown_reason,
            "created_at": _iso(record.created_at),
        }

    def usage_summary(
        self,
        principal: Principal,
        *,
        start: datetime | None = None,
        end: datetime | None = None,
        user_id: str | None = None,
        project_id: str | None = None,
        agent_id: str | None = None,
        model_id: str | None = None,
        run_kind: str | None = None,
        group_by: str = "run_kind",
    ) -> dict[str, Any]:
        now = self.clock()
        end_at = end or now
        start_at = start or (end_at - timedelta(days=30))
        if start_at >= end_at:
            raise CostAuditError(
                422, "INVALID_TIME_RANGE", "start must be before end"
            )
        if end_at - start_at > timedelta(days=366):
            raise CostAuditError(
                422,
                "TIME_RANGE_TOO_LARGE",
                "usage range cannot exceed 366 days",
            )
        with self.session_factory() as database:
            query = select(RunUsageRecord).where(
                RunUsageRecord.company_id == principal.company_id,
                RunUsageRecord.created_at
                >= _utc_naive(start_at),
                RunUsageRecord.created_at <= _utc_naive(end_at),
            )
            if user_id:
                query = query.where(RunUsageRecord.user_id == user_id)
            if project_id:
                query = query.where(
                    RunUsageRecord.project_id == project_id
                )
            if agent_id:
                query = query.where(
                    RunUsageRecord.agent_id == agent_id
                )
            if model_id:
                query = query.where(
                    RunUsageRecord.selected_model == model_id
                )
            if run_kind:
                query = query.where(
                    RunUsageRecord.run_kind == run_kind
                )
            records = list(database.scalars(query.limit(5001)))
            if len(records) > 5000:
                raise CostAuditError(
                    422,
                    "USAGE_RESULT_TOO_LARGE",
                    "narrow the filters before aggregating usage",
                )
            if principal.company_role != "admin":
                project_ids = set(
                    database.scalars(
                        select(ProjectMemberRecord.project_id).where(
                            ProjectMemberRecord.company_id
                            == principal.company_id,
                            ProjectMemberRecord.user_id
                            == principal.user_id,
                            ProjectMemberRecord.active.is_(True),
                        )
                    )
                )
                records = [
                    row
                    for row in records
                    if row.user_id == principal.user_id
                    or (
                        row.project_id is not None
                        and row.project_id in project_ids
                    )
                ]
        groups: dict[tuple[Any, ...], list[RunUsageRecord]] = {}
        valid_group_fields = {
            "run_kind",
            "user_id",
            "project_id",
            "agent_id",
            "selected_model",
            "day",
        }
        if group_by not in valid_group_fields:
            raise CostAuditError(
                422, "INVALID_GROUP_BY", "group_by is invalid"
            )
        for row in records:
            key = (
                row.created_at.date().isoformat()
                if group_by == "day"
                else getattr(row, group_by)
            )
            groups.setdefault((key,), []).append(row)
        entries = []
        for key, rows in groups.items():
            token_rows = [row for row in rows if row.total_tokens is not None]
            unknown_count = sum(
                1 for row in rows if not row.usage_complete
            )
            cost_by_currency: dict[str, Decimal] = {}
            cost_unknown = 0
            for row in rows:
                if row.estimated_cost is None or not row.estimated_currency:
                    cost_unknown += 1
                else:
                    currency = row.estimated_currency
                    cost_by_currency[currency] = (
                        cost_by_currency.get(currency, Decimal(0))
                        + Decimal(str(row.estimated_cost))
                    )
            entries.append(
                {
                    "group": key[0],
                    "record_count": len(rows),
                    "known_token_subtotal": sum(
                        row.total_tokens or 0 for row in token_rows
                    ),
                    "known_token_count": len(token_rows),
                    "unknown_count": unknown_count,
                    "token_status": (
                        "complete"
                        if unknown_count == 0
                        else "partial"
                        if token_rows
                        else "unknown"
                    ),
                    "estimated_cost_by_currency": {
                        currency: format(amount, "f")
                        for currency, amount in sorted(
                            cost_by_currency.items()
                        )
                    },
                    "cost_unknown_count": cost_unknown,
                    "cost_status": (
                        "complete"
                        if cost_unknown == 0
                        else "partial"
                        if cost_by_currency
                        else "unknown"
                    ),
                    "is_mock": all(row.is_mock for row in rows),
                    "mock_count": sum(
                        1 for row in rows if row.is_mock
                    ),
                    "non_mock_count": sum(
                        1 for row in rows if not row.is_mock
                    ),
                }
            )
        entries.sort(
            key=lambda item: (
                item["known_token_subtotal"],
                item["record_count"],
            ),
            reverse=True,
        )
        return {
            "group_by": group_by,
            "range": {
                "start": _iso(start_at),
                "end": _iso(end_at),
            },
            "entries": entries,
            "record_count": len(records),
            "unknown_count": sum(
                1 for row in records if not row.usage_complete
            ),
            "cost_unknown_count": sum(
                1 for row in records if row.estimated_cost is None
            ),
            "currency_note": (
                "Amounts are kept separate by currency and are never summed "
                "across currencies."
            ),
        }

    def list_audit_events(
        self,
        principal: Principal,
        *,
        action: str | None = None,
        actor_id: str | None = None,
        resource_type: str | None = None,
        resource_id: str | None = None,
        result: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        limit: int = 50,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        limit = max(1, min(limit, 100))
        with self.session_factory() as database:
            query = select(SecurityAuditRecord).where(
                SecurityAuditRecord.company_id
                == principal.company_id
            )
            if action:
                query = query.where(
                    SecurityAuditRecord.action == action
                )
            if actor_id:
                query = query.where(
                    SecurityAuditRecord.actor_id == actor_id
                )
            if resource_type:
                query = query.where(
                    SecurityAuditRecord.resource_type == resource_type
                )
            if resource_id:
                query = query.where(
                    SecurityAuditRecord.resource_id == resource_id
                )
            if result:
                query = query.where(
                    SecurityAuditRecord.result_category == result
                )
            if start:
                query = query.where(
                    SecurityAuditRecord.created_at
                    >= _utc_naive(start)
                )
            if end:
                query = query.where(
                    SecurityAuditRecord.created_at <= _utc_naive(end)
                )
            if cursor:
                try:
                    cursor_at = datetime.fromisoformat(cursor)
                except ValueError as exc:
                    raise CostAuditError(
                        422, "INVALID_CURSOR", "cursor is invalid"
                    ) from exc
                query = query.where(
                    SecurityAuditRecord.created_at < cursor_at
                )
            rows = list(
                database.scalars(
                    query.order_by(
                        SecurityAuditRecord.created_at.desc(),
                        SecurityAuditRecord.id.desc(),
                    ).limit(limit + 1)
                )
            )
        has_more = len(rows) > limit
        rows = rows[:limit]
        return {
            "events": [
                {
                    "audit_id": row.id,
                    "actor_id": row.actor_id,
                    "action": row.action,
                    "resource_type": row.resource_type,
                    "resource_id": row.resource_id,
                    "result": row.result_category,
                    "request_id": row.request_id,
                    "details": safe_metadata(row.metadata_json),
                    "created_at": _iso(row.created_at),
                }
                for row in rows
            ],
            "next_cursor": (
                rows[-1].created_at.isoformat()
                if has_more and rows
                else None
            ),
            "notice": "Audit records are read-only summaries, not a tamper-proof ledger.",
        }

    def route_detail(
        self, company_id: str, run_kind: str, platform_run_id: str
    ) -> dict[str, Any] | None:
        with self.session_factory() as database:
            decision = database.scalar(
                select(RoutingDecisionRecord).where(
                    RoutingDecisionRecord.company_id == company_id,
                    RoutingDecisionRecord.run_kind == run_kind,
                    RoutingDecisionRecord.platform_run_id
                    == platform_run_id,
                )
            )
            reservation = database.scalar(
                select(QuotaReservationRecord).where(
                    QuotaReservationRecord.company_id == company_id,
                    QuotaReservationRecord.run_kind == run_kind,
                    QuotaReservationRecord.platform_run_id
                    == platform_run_id,
                )
            )
        if decision is None:
            return None
        return {
            "task_type": decision.task_type,
            "selected_cli": decision.selected_cli,
            "selected_model": decision.selected_model,
            "selected_tier": decision.selected_tier,
            "selection_source": decision.selection_source,
            "rule_version": decision.rule_version,
            "reason_code": decision.reason_code,
            "reason_text": decision.reason_text,
            "excluded_candidates": list(
                decision.excluded_candidates or []
            ),
            "price_snapshot": decision.price_snapshot,
            "quota": self._reservation_payload(reservation),
            "decided_at": _iso(decision.decided_at),
        }

    def run_usage_detail(
        self,
        company_id: str,
        run_kind: str,
        platform_run_id: str,
    ) -> dict[str, Any] | None:
        with self.session_factory() as database:
            record = database.scalar(
                select(RunUsageRecord).where(
                    RunUsageRecord.company_id == company_id,
                    RunUsageRecord.run_kind == run_kind,
                    RunUsageRecord.platform_run_id == platform_run_id,
                )
            )
        return self._usage_payload(record) if record is not None else None

    @staticmethod
    def _require_admin(principal: Principal) -> None:
        if principal.company_role != "admin":
            raise CostAuditError(
                403,
                "COMPANY_ADMIN_REQUIRED",
                "company administrator permission is required",
            )
