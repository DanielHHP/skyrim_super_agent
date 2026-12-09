from __future__ import annotations

import asyncio
import base64
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import and_, or_, select

from app.automation.errors import AutomationServiceError
from app.automation.schedule import (
    ParsedCron,
    next_cron,
    parse_cron,
    parse_once_run_at,
    stored_utc,
    timezone_for,
    upcoming_cron,
)
from app.core.config import Settings
from app.db.models import (
    AutomationRecord,
    AutomationRunRecord,
    TaskRecord,
    TaskRunRecord,
)
from app.security.context import (
    current_actor,
    current_company,
    current_principal,
)
from app.tasks.service import ACTIVE_RUN_STATUSES, TaskService

automation_log = logging.getLogger("superagent.automation")
UTC = timezone.utc
ACTIVE_TASK_STATUSES = {"queued", "running"}


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = (
        value.replace(tzinfo=UTC)
        if value.tzinfo is None
        else value.astimezone(UTC)
    )
    return normalized.isoformat().replace("+00:00", "Z")


def _local_iso(value: datetime, timezone_name: str) -> str:
    zone = timezone_for(timezone_name)
    return value.astimezone(zone).isoformat()


@dataclass(frozen=True)
class AutomationDraft:
    name: str
    goal: str
    acceptance_criteria: str | None
    input_template_id: str | None
    type: str
    timezone: str
    run_at: str | None
    cron: str | None


@dataclass(frozen=True)
class ValidatedRule:
    type: str
    timezone: str
    run_at: datetime | None
    cron: str | None
    next_run_at: datetime | None
    parsed_cron: ParsedCron | None = None


@dataclass(frozen=True)
class ScanSummary:
    processed: int = 0
    created: int = 0
    skipped: int = 0
    failed: int = 0


class AutomationService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: Any,
        task_service: TaskService,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.tasks = task_service
        self.default_identity = settings.task_identity.strip()
        self.clock = clock or _now_utc
        self._closed = False
        self._scheduler_task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._validate_settings()

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    def _validate_settings(self) -> None:
        if not self.default_identity:
            raise ValueError("task identity must not be empty")
        positive = {
            "AUTOMATION_SCHEDULER_SCAN_SECONDS": (
                self.settings.automation_scheduler_scan_seconds
            ),
            "AUTOMATION_SCHEDULER_BATCH_SIZE": (
                self.settings.automation_scheduler_batch_size
            ),
            "AUTOMATION_MAX_NAME_CHARS": (
                self.settings.automation_max_name_chars
            ),
            "AUTOMATION_MAX_GOAL_BYTES": (
                self.settings.automation_max_goal_bytes
            ),
            "AUTOMATION_MAX_ACCEPTANCE_BYTES": (
                self.settings.automation_max_acceptance_bytes
            ),
            "AUTOMATION_RUNS_PAGE_SIZE": (
                self.settings.automation_runs_page_size
            ),
        }
        invalid = [name for name, value in positive.items() if value <= 0]
        if invalid:
            raise ValueError(
                "automation settings must be positive: " + ", ".join(invalid)
            )

    async def start(self) -> None:
        if (
            not self.settings.automation_scheduler_enabled
            or self._scheduler_task is not None
        ):
            return
        self._scheduler_task = asyncio.create_task(
            self._scheduler_loop(), name="automation-scheduler"
        )

    async def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._wake.set()
        if self._scheduler_task is not None:
            self._scheduler_task.cancel()
            await asyncio.gather(
                self._scheduler_task, return_exceptions=True
            )

    def notify(self) -> None:
        self._wake.set()

    async def scan_once(
        self, owner_identity: str | None = None
    ) -> ScanSummary:
        summary = await asyncio.to_thread(
            self._scan_sync, self._now_naive(), owner_identity
        )
        if summary.created:
            self.tasks.notify()
        return summary

    async def create(self, draft: AutomationDraft) -> dict[str, Any]:
        return await asyncio.to_thread(self._create_sync, draft)

    async def list(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._list_sync)

    async def detail(self, automation_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._detail_sync, automation_id)

    async def update(
        self, automation_id: str, draft: AutomationDraft
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self._update_sync, automation_id, draft
        )
        self.notify()
        return result

    async def enable(self, automation_id: str) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self._set_enabled_sync, automation_id, True
        )
        self.notify()
        return result

    async def disable(self, automation_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._set_enabled_sync, automation_id, False
        )

    async def preview(
        self,
        *,
        type: str,
        timezone: str,
        run_at: str | None,
        cron: str | None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._preview_sync, type, timezone, run_at, cron
        )

    async def runs(
        self,
        automation_id: str,
        *,
        cursor: str | None,
        limit: int,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._runs_sync, automation_id, cursor, limit
        )

    async def resolve_overlap(
        self,
        automation_id: str,
        run_id: str,
        *,
        confirmed_stopped: bool,
        resolution_note: str,
    ) -> dict[str, Any]:
        if not confirmed_stopped:
            raise AutomationServiceError(
                422,
                "STOP_CONFIRMATION_REQUIRED",
                "confirmed_stopped must be true",
            )
        note = resolution_note.strip()
        if not 1 <= len(note) <= 2000:
            raise AutomationServiceError(
                422,
                "INVALID_RESOLUTION_NOTE",
                "resolution_note must contain 1 to 2000 characters",
            )
        return await asyncio.to_thread(
            self._resolve_overlap_sync,
            automation_id,
            run_id,
            note,
        )

    def _now_aware(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None:
            raise ValueError("automation clock must return an aware datetime")
        return value.astimezone(UTC)

    def _now_naive(self) -> datetime:
        return self._now_aware().replace(tzinfo=None)

    async def _scheduler_loop(self) -> None:
        while not self._closed:
            try:
                await self.scan_once()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                automation_log.warning(
                    "automation scheduler scan failed",
                    extra={"error_type": type(exc).__name__},
                )
            try:
                await asyncio.wait_for(
                    self._wake.wait(),
                    timeout=self.settings.automation_scheduler_scan_seconds,
                )
            except TimeoutError:
                pass
            self._wake.clear()

    def _scan_sync(
        self, now: datetime, owner_identity: str | None = None
    ) -> ScanSummary:
        principal = current_principal()
        selected_owner = owner_identity or (
            principal.user_id if principal is not None else None
        )
        owner_filter = (
            (AutomationRecord.owner_identity == selected_owner,)
            if selected_owner is not None
            else ()
        )
        with self.session_factory() as database:
            due_ids = list(
                database.scalars(
                    select(AutomationRecord.id)
                    .where(
                        *owner_filter,
                        AutomationRecord.enabled.is_(True),
                        AutomationRecord.next_run_at.is_not(None),
                        AutomationRecord.next_run_at <= now,
                    )
                    .order_by(
                        AutomationRecord.next_run_at.asc(),
                        AutomationRecord.id.asc(),
                    )
                    .limit(
                        self.settings.automation_scheduler_batch_size
                    )
                )
            )
        processed = created = skipped = failed = 0
        for automation_id in due_ids:
            try:
                result = self._fire_one_sync(automation_id, now)
            except Exception as exc:
                failed += 1
                automation_log.warning(
                    "automation trigger transaction failed",
                    extra={
                        "automation_id": automation_id,
                        "error_type": type(exc).__name__,
                    },
                )
                continue
            if result is None:
                continue
            processed += 1
            if result == "created":
                created += 1
            else:
                skipped += 1
        return ScanSummary(
            processed=processed,
            created=created,
            skipped=skipped,
            failed=failed,
        )

    def _fire_one_sync(
        self, automation_id: str, now: datetime
    ) -> str | None:
        with self.session_factory.begin() as database:
            automation = database.scalar(
                select(AutomationRecord)
                .where(
                    AutomationRecord.id == automation_id,
                )
                .with_for_update()
            )
            if (
                automation is None
                or not automation.enabled
                or automation.next_run_at is None
                or automation.next_run_at > now
            ):
                return None
            scheduled_at = automation.next_run_at
            existing = database.scalar(
                select(AutomationRunRecord).where(
                    AutomationRunRecord.automation_id == automation.id,
                    AutomationRunRecord.scheduled_at == scheduled_at,
                )
            )
            if existing is not None:
                self._advance_schedule(database, automation, now)
                return existing.result

            blocking = self._blocking_sync(database, automation.id)
            if blocking is not None:
                reason = self._blocking_reason(blocking["task_status"])
                self._add_run(
                    database,
                    automation,
                    scheduled_at=scheduled_at,
                    fired_at=now,
                    result="skipped",
                    task_id=None,
                    reason=reason,
                )
                self._advance_schedule(database, automation, now)
                return "skipped"

            task_id = self.tasks.create_queued_task_in_session(
                database,
                title=automation.name,
                goal=automation.goal,
                acceptance_criteria=automation.acceptance_criteria,
                input_template_id=automation.input_template_id,
                owner_identity=automation.owner_identity,
                company_id=automation.company_id,
                actor_identity=automation.owner_identity,
            )
            # There are no ORM relationships on these foreign keys, so flush
            # the Task explicitly before its AutomationRun child.
            database.flush()
            self._add_run(
                database,
                automation,
                scheduled_at=scheduled_at,
                fired_at=now,
                result="created",
                task_id=task_id,
                reason=None,
            )
            self._advance_schedule(database, automation, now)
            return "created"

    def _advance_schedule(
        self,
        database: Any,
        automation: AutomationRecord,
        now: datetime,
    ) -> None:
        if automation.type == "once":
            automation.enabled = False
            automation.next_run_at = None
        else:
            parsed = parse_cron(automation.cron or "")
            next_value = next_cron(
                parsed,
                timezone_for(automation.timezone),
                now.replace(tzinfo=UTC),
            )
            if next_value is None:
                raise AutomationServiceError(
                    422,
                    "NO_FUTURE_RUN",
                    "cron has no next run within five years",
                )
            automation.next_run_at = stored_utc(next_value)
        automation.updated_at = now
        database.flush()

    def _add_run(
        self,
        database: Any,
        automation: AutomationRecord,
        *,
        scheduled_at: datetime,
        fired_at: datetime,
        result: str,
        task_id: str | None,
        reason: str | None,
    ) -> str:
        run_id = str(uuid.uuid4())
        database.add(
            AutomationRunRecord(
                id=run_id,
                automation_id=automation.id,
                scheduled_at=scheduled_at,
                fired_at=fired_at,
                result=result,
                task_id=task_id,
                reason=reason,
                revision=automation.revision,
                goal_snapshot=automation.goal,
                acceptance_criteria_snapshot=(
                    automation.acceptance_criteria
                ),
                input_template_id_snapshot=(
                    automation.input_template_id
                ),
                overlap_resolved_at=None,
                resolved_by=None,
                resolution_note=None,
            )
        )
        return run_id

    def _blocking_sync(
        self, database: Any, automation_id: str
    ) -> dict[str, Any] | None:
        last_created = database.scalar(
            select(AutomationRunRecord)
            .where(
                AutomationRunRecord.automation_id == automation_id,
                AutomationRunRecord.result == "created",
                AutomationRunRecord.task_id.is_not(None),
            )
            .order_by(
                AutomationRunRecord.scheduled_at.desc(),
                AutomationRunRecord.id.desc(),
            )
            .limit(1)
        )
        if last_created is None or last_created.task_id is None:
            return None
        task = database.get(TaskRecord, last_created.task_id)
        if task is None:
            return None
        if task.status in ACTIVE_TASK_STATUSES:
            return {
                "run": last_created,
                "task": task,
                "task_status": task.status,
            }
        if (
            task.status == "interrupted"
            and last_created.overlap_resolved_at is None
        ):
            return {
                "run": last_created,
                "task": task,
                "task_status": task.status,
            }
        return None

    @staticmethod
    def _blocking_reason(task_status: str) -> str:
        if task_status in ACTIVE_TASK_STATUSES:
            return (
                "上一次实际创建的任务仍在排队或执行中，"
                "按 overlap_policy=skip 跳过本次触发。"
            )
        return (
            "上一次实际创建的任务已中断但尚未完成人工核查，"
            "按 overlap_policy=skip 跳过本次触发。"
        )

    def _create_sync(self, draft: AutomationDraft) -> dict[str, Any]:
        now = self._now_aware()
        name, goal, acceptance, template_id = self._validate_content(draft)
        rule = self._validate_create_rule(draft, now)
        automation_id = str(uuid.uuid4())
        timestamp = now.replace(tzinfo=None)
        with self.session_factory.begin() as database:
            automation = AutomationRecord(
                id=automation_id,
                company_id=self.company_id,
                owner_identity=self.identity,
                name=name,
                goal=goal,
                acceptance_criteria=acceptance,
                input_template_id=template_id,
                revision=1,
                type=rule.type,
                timezone=rule.timezone,
                run_at=rule.run_at,
                cron=rule.cron,
                enabled=True,
                next_run_at=rule.next_run_at,
                overlap_policy="skip",
                created_at=timestamp,
                updated_at=timestamp,
            )
            database.add(automation)
            database.flush()
            payload = self._automation_payload(automation)
        self.notify()
        return payload

    def _validate_content(
        self, draft: AutomationDraft
    ) -> tuple[str, str, str, str | None]:
        name = draft.name.strip()
        if not name:
            raise AutomationServiceError(
                422, "INVALID_NAME", "name must not be blank"
            )
        if len(name) > self.settings.automation_max_name_chars:
            raise AutomationServiceError(
                422, "NAME_TOO_LONG", "name exceeds the configured limit"
            )
        goal = draft.goal.strip()
        acceptance = (draft.acceptance_criteria or "").strip()
        if not goal:
            raise AutomationServiceError(
                422, "INVALID_GOAL", "goal must not be blank"
            )
        if len(goal.encode("utf-8")) > (
            self.settings.automation_max_goal_bytes
        ):
            raise AutomationServiceError(
                422, "GOAL_TOO_LONG", "goal exceeds the configured limit"
            )
        if len(acceptance.encode("utf-8")) > (
            self.settings.automation_max_acceptance_bytes
        ):
            raise AutomationServiceError(
                422,
                "ACCEPTANCE_CRITERIA_TOO_LONG",
                "acceptance criteria exceeds the configured limit",
            )
        template_id = self._clean_optional(draft.input_template_id)
        self.tasks.prepare_task_creation(
            title=name,
            goal=goal,
            acceptance_criteria=acceptance,
            input_template_id=template_id,
        )
        return name, goal, acceptance, template_id

    def _validate_create_rule(
        self, draft: AutomationDraft, now: datetime
    ) -> ValidatedRule:
        if draft.type not in {"once", "recurring"}:
            raise AutomationServiceError(
                422, "INVALID_AUTOMATION_TYPE", "type must be once or recurring"
            )
        zone = timezone_for(draft.timezone)
        timezone_name = zone.key
        run_at_text = self._clean_optional(draft.run_at)
        cron_text = self._clean_optional(draft.cron)
        if draft.type == "once":
            if cron_text is not None:
                raise AutomationServiceError(
                    422,
                    "INVALID_TIME_RULE",
                    "once automation must not include cron",
                )
            run_at = parse_once_run_at(run_at_text or "", zone)
            if run_at <= now:
                raise AutomationServiceError(
                    422,
                    "RUN_AT_NOT_FUTURE",
                    "run_at must be strictly in the future",
                )
            stored = stored_utc(run_at)
            return ValidatedRule(
                type="once",
                timezone=timezone_name,
                run_at=stored,
                cron=None,
                next_run_at=stored,
            )

        if run_at_text is not None:
            raise AutomationServiceError(
                422,
                "INVALID_TIME_RULE",
                "recurring automation must not include run_at",
            )
        parsed = parse_cron(cron_text or "")
        next_value = next_cron(parsed, zone, now)
        if next_value is None:
            raise AutomationServiceError(
                422,
                "NO_FUTURE_RUN",
                "cron has no next run within five years",
            )
        return ValidatedRule(
            type="recurring",
            timezone=timezone_name,
            run_at=None,
            cron=parsed.expression,
            next_run_at=stored_utc(next_value),
            parsed_cron=parsed,
        )

    @staticmethod
    def _clean_optional(value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    def _list_sync(self) -> dict[str, Any]:
        with self.session_factory() as database:
            automations = list(
                database.scalars(
                    select(AutomationRecord)
                    .where(
                        AutomationRecord.owner_identity == self.identity
                    )
                    .order_by(
                        AutomationRecord.created_at.desc(),
                        AutomationRecord.id.desc(),
                    )
                )
            )
        return {
            "automations": [
                self._automation_payload(item) for item in automations
            ]
        }

    def _detail_sync(self, automation_id: str) -> dict[str, Any]:
        now = self._now_aware()
        with self.session_factory() as database:
            automation = self._require_automation(
                database, automation_id, for_update=False
            )
            run_rows = list(
                database.scalars(
                    select(AutomationRunRecord)
                    .where(
                        AutomationRunRecord.automation_id == automation.id
                    )
                    .order_by(
                        AutomationRunRecord.scheduled_at.desc(),
                        AutomationRunRecord.id.desc(),
                    )
                    .limit(self.settings.automation_runs_page_size + 1)
                )
            )
            more_runs = len(run_rows) > self.settings.automation_runs_page_size
            runs = run_rows[: self.settings.automation_runs_page_size]
            blocking = self._blocking_sync(database, automation.id)
            run_payloads = self._run_payloads(database, runs)
            next_cursor = (
                self._encode_cursor(
                    automation.id,
                    runs[-1].scheduled_at,
                    runs[-1].id,
                )
                if more_runs and runs
                else None
            )
        return {
            "automation": self._automation_payload(automation),
            "upcoming": self._upcoming_for_automation(automation, now),
            "runs": run_payloads,
            "next_cursor": next_cursor,
            "blocking": (
                self._blocking_payload(blocking)
                if blocking is not None
                else None
            ),
        }

    def _update_sync(
        self, automation_id: str, draft: AutomationDraft
    ) -> dict[str, Any]:
        now = self._now_aware()
        with self.session_factory.begin() as database:
            automation = self._require_automation(
                database, automation_id, for_update=True
            )
            name, goal, acceptance, template_id = self._validate_content(
                draft
            )
            if draft.type not in {"once", "recurring"}:
                raise AutomationServiceError(
                    422,
                    "INVALID_AUTOMATION_TYPE",
                    "type must be once or recurring",
                )
            zone = timezone_for(draft.timezone)
            timezone_name = zone.key
            run_at_text = self._clean_optional(draft.run_at)
            cron_text = self._clean_optional(draft.cron)
            time_changed = (
                automation.type != draft.type
                or automation.timezone != timezone_name
            )
            if draft.type == "once":
                if cron_text is not None:
                    raise AutomationServiceError(
                        422,
                        "INVALID_TIME_RULE",
                        "once automation must not include cron",
                    )
                run_at = parse_once_run_at(run_at_text or "", zone)
                stored_run_at = stored_utc(run_at)
                time_changed = (
                    time_changed or automation.run_at != stored_run_at
                )
                if time_changed and run_at <= now:
                    raise AutomationServiceError(
                        422,
                        "RUN_AT_NOT_FUTURE",
                        "run_at must be strictly in the future",
                    )
                automation.run_at = stored_run_at
                automation.cron = None
                if time_changed:
                    automation.next_run_at = (
                        stored_run_at if automation.enabled else None
                    )
            else:
                if run_at_text is not None:
                    raise AutomationServiceError(
                        422,
                        "INVALID_TIME_RULE",
                        "recurring automation must not include run_at",
                    )
                parsed = parse_cron(cron_text or "")
                stored_cron = parsed.expression
                time_changed = (
                    time_changed or automation.cron != stored_cron
                )
                automation.cron = stored_cron
                automation.run_at = None
                if time_changed:
                    next_value = next_cron(parsed, zone, now)
                    if next_value is None:
                        raise AutomationServiceError(
                            422,
                            "NO_FUTURE_RUN",
                            "cron has no next run within five years",
                        )
                    automation.next_run_at = (
                        stored_utc(next_value)
                        if automation.enabled
                        else None
                    )
            automation.name = name
            automation.goal = goal
            automation.acceptance_criteria = acceptance
            automation.input_template_id = template_id
            automation.type = draft.type
            automation.timezone = timezone_name
            automation.revision += 1
            automation.updated_at = now.replace(tzinfo=None)
            database.flush()
            payload = self._automation_payload(automation)
        return payload

    def _set_enabled_sync(
        self, automation_id: str, enabled: bool
    ) -> dict[str, Any]:
        now = self._now_aware()
        now_stored = now.replace(tzinfo=None)
        with self.session_factory.begin() as database:
            automation = self._require_automation(
                database, automation_id, for_update=True
            )
            if automation.enabled == enabled:
                return self._automation_payload(automation)
            if enabled and automation.type == "once":
                if automation.run_at is None or automation.run_at <= now_stored:
                    raise AutomationServiceError(
                        409,
                        "ONCE_RUN_AT_EXPIRED",
                        "set a new future run_at before enabling",
                    )
                already_processed = database.scalar(
                    select(AutomationRunRecord.id).where(
                        AutomationRunRecord.automation_id == automation.id,
                        AutomationRunRecord.scheduled_at == automation.run_at,
                    )
                )
                if already_processed is not None:
                    raise AutomationServiceError(
                        409,
                        "ONCE_ALREADY_PROCESSED",
                        "set a new future run_at before enabling",
                    )
            automation.enabled = enabled
            if not enabled:
                automation.next_run_at = None
            elif automation.type == "once":
                automation.next_run_at = automation.run_at
            else:
                next_value = next_cron(
                    parse_cron(automation.cron or ""),
                    timezone_for(automation.timezone),
                    now,
                )
                if next_value is None:
                    raise AutomationServiceError(
                        422,
                        "NO_FUTURE_RUN",
                        "cron has no next run within five years",
                    )
                automation.next_run_at = stored_utc(next_value)
            automation.revision += 1
            automation.updated_at = now_stored
            database.flush()
            return self._automation_payload(automation)

    def _preview_sync(
        self,
        type: str,
        timezone_name: str,
        run_at: str | None,
        cron: str | None,
    ) -> dict[str, Any]:
        now = self._now_aware()
        rule = self._validate_create_rule(
            AutomationDraft(
                name="preview",
                goal="preview",
                acceptance_criteria=None,
                input_template_id=None,
                type=type,
                timezone=timezone_name,
                run_at=run_at,
                cron=cron,
            ),
            now,
        )
        values: list[datetime]
        if rule.type == "once":
            values = [rule.run_at.replace(tzinfo=UTC)] if rule.run_at else []
        else:
            values = upcoming_cron(
                rule.parsed_cron or parse_cron(rule.cron or ""),
                timezone_for(rule.timezone),
                now,
                count=3,
            )
        return {
            "timezone": rule.timezone,
            "upcoming": [
                {
                    "utc": _iso_utc(value),
                    "local": _local_iso(value, rule.timezone),
                }
                for value in values[:3]
            ],
        }

    def _runs_sync(
        self, automation_id: str, cursor: str | None, limit: int
    ) -> dict[str, Any]:
        if not 1 <= limit <= 100:
            raise AutomationServiceError(
                422, "INVALID_LIMIT", "limit must be between 1 and 100"
            )
        with self.session_factory() as database:
            self._require_automation(
                database, automation_id, for_update=False
            )
            query = select(AutomationRunRecord).where(
                AutomationRunRecord.automation_id == automation_id
            )
            if cursor:
                cursor_time, cursor_id = self._decode_cursor(
                    cursor, automation_id
                )
                query = query.where(
                    or_(
                        AutomationRunRecord.scheduled_at < cursor_time,
                        and_(
                            AutomationRunRecord.scheduled_at == cursor_time,
                            AutomationRunRecord.id < cursor_id,
                        ),
                    )
                )
            rows = list(
                database.scalars(
                    query.order_by(
                        AutomationRunRecord.scheduled_at.desc(),
                        AutomationRunRecord.id.desc(),
                    ).limit(limit + 1)
                )
            )
            more = len(rows) > limit
            visible = rows[:limit]
            payloads = self._run_payloads(database, visible)
        next_cursor = (
            self._encode_cursor(
                automation_id,
                visible[-1].scheduled_at,
                visible[-1].id,
            )
            if more and visible
            else None
        )
        return {"runs": payloads, "next_cursor": next_cursor}

    def _resolve_overlap_sync(
        self, automation_id: str, run_id: str, note: str
    ) -> dict[str, Any]:
        now = self._now_aware()
        with self.session_factory.begin() as database:
            automation = self._require_automation(
                database, automation_id, for_update=True
            )
            run = database.scalar(
                select(AutomationRunRecord)
                .where(AutomationRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None:
                raise AutomationServiceError(
                    404,
                    "AUTOMATION_RUN_NOT_FOUND",
                    "automation run not found",
                )
            if run.automation_id != automation.id:
                raise AutomationServiceError(
                    409,
                    "RUN_NOT_IN_AUTOMATION",
                    "automation run does not belong to this automation",
                )
            if run.overlap_resolved_at is not None:
                return self._run_payloads(database, [run])[0]
            if run.result != "created" or run.task_id is None:
                raise AutomationServiceError(
                    409,
                    "OVERLAP_NOT_RESOLVABLE",
                    "only a created run with a task can be resolved",
                )
            task = database.get(TaskRecord, run.task_id)
            if task is None:
                raise AutomationServiceError(
                    409,
                    "TASK_NOT_FOUND",
                    "the associated task no longer exists",
                )
            if task.owner_identity != self.identity:
                raise AutomationServiceError(
                    409,
                    "TASK_NOT_RESOLVABLE",
                    "the associated task is not accessible",
                )
            task_run = database.scalar(
                select(TaskRunRecord).where(
                    TaskRunRecord.task_id == task.id
                )
            )
            if (
                task.status != "interrupted"
                or (
                    task_run is not None
                    and task_run.status in ACTIVE_RUN_STATUSES
                )
            ):
                raise AutomationServiceError(
                    409,
                    "TASK_NOT_INTERRUPTED",
                    "only an interrupted task can be resolved here",
                )
            if self.tasks.has_active_task(task.id):
                raise AutomationServiceError(
                    409,
                    "RESOURCE_STILL_ACTIVE",
                    "the task resource is still active",
                )
            run.overlap_resolved_at = now.replace(tzinfo=None)
            run.resolved_by = self.identity
            run.resolution_note = note
            database.flush()
            return self._run_payloads(database, [run])[0]

    def _require_automation(
        self, database: Any, automation_id: str, *, for_update: bool
    ) -> AutomationRecord:
        query = select(AutomationRecord).where(
            AutomationRecord.id == automation_id,
            AutomationRecord.owner_identity == self.identity,
        )
        if for_update:
            query = query.with_for_update()
        automation = database.scalar(query)
        if automation is None:
            raise AutomationServiceError(
                404, "AUTOMATION_NOT_FOUND", "automation not found"
            )
        return automation

    def _upcoming_for_automation(
        self, automation: AutomationRecord, now: datetime
    ) -> list[dict[str, str]]:
        if automation.type == "once":
            if automation.run_at is None:
                return []
            run_at = automation.run_at.replace(tzinfo=UTC)
            if run_at <= now:
                return []
            values = [run_at]
        else:
            try:
                values = upcoming_cron(
                    parse_cron(automation.cron or ""),
                    timezone_for(automation.timezone),
                    now,
                    count=3,
                )
            except AutomationServiceError:
                values = []
        return [
            {
                "utc": _iso_utc(value),
                "local": _local_iso(value, automation.timezone),
            }
            for value in values[:3]
        ]

    def _run_payloads(
        self, database: Any, runs: list[AutomationRunRecord]
    ) -> list[dict[str, Any]]:
        task_ids = {item.task_id for item in runs if item.task_id}
        tasks = (
            {
                item.id: item
                for item in database.scalars(
                    select(TaskRecord).where(TaskRecord.id.in_(task_ids))
                )
            }
            if task_ids
            else {}
        )
        return [
            self._run_payload(item, tasks.get(item.task_id or ""))
            for item in runs
        ]

    def _run_payload(
        self,
        run: AutomationRunRecord,
        task: TaskRecord | None,
    ) -> dict[str, Any]:
        return {
            "run_id": run.id,
            "automation_id": run.automation_id,
            "scheduled_at": _iso_utc(run.scheduled_at),
            "fired_at": _iso_utc(run.fired_at),
            "result": run.result,
            "task_id": run.task_id,
            "task": (
                {
                    "task_id": task.id,
                    "title": task.title,
                    "status": task.status,
                    "stop_requested": task.stop_requested,
                    "review_status": task.review_status,
                }
                if task is not None
                else None
            ),
            "reason": run.reason,
            "revision": run.revision,
            "goal": run.goal_snapshot,
            "acceptance_criteria": (
                run.acceptance_criteria_snapshot
            ),
            "input_template_id": run.input_template_id_snapshot,
            "overlap_resolved_at": _iso_utc(run.overlap_resolved_at),
            "resolved_by": run.resolved_by,
            "resolution_note": run.resolution_note,
            "can_resolve_overlap": (
                run.result == "created"
                and task is not None
                and task.status == "interrupted"
                and run.overlap_resolved_at is None
            ),
        }

    @staticmethod
    def _blocking_payload(blocking: dict[str, Any]) -> dict[str, Any]:
        run = blocking["run"]
        task = blocking["task"]
        return {
            "automation_run_id": run.id,
            "task_id": task.id,
            "task_status": task.status,
            "task_title": task.title,
            "reason": AutomationService._blocking_reason(task.status),
        }

    @staticmethod
    def _automation_payload(
        automation: AutomationRecord,
    ) -> dict[str, Any]:
        return {
            "automation_id": automation.id,
            "name": automation.name,
            "goal": automation.goal,
            "acceptance_criteria": automation.acceptance_criteria,
            "input_template_id": automation.input_template_id,
            "revision": automation.revision,
            "type": automation.type,
            "timezone": automation.timezone,
            "run_at": _iso_utc(automation.run_at),
            "cron": automation.cron,
            "enabled": automation.enabled,
            "next_run_at": _iso_utc(automation.next_run_at),
            "overlap_policy": automation.overlap_policy,
            "created_at": _iso_utc(automation.created_at),
            "updated_at": _iso_utc(automation.updated_at),
        }

    @staticmethod
    def _encode_cursor(
        automation_id: str, scheduled_at: datetime, run_id: str
    ) -> str:
        raw = (
            f"v1|{automation_id}|{scheduled_at.isoformat()}|{run_id}"
        ).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii")

    @staticmethod
    def _decode_cursor(
        cursor: str, automation_id: str
    ) -> tuple[datetime, str]:
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode(
                "utf-8"
            )
            version, cursor_automation, scheduled_text, run_id = raw.split(
                "|", 3
            )
            scheduled_at = datetime.fromisoformat(scheduled_text)
        except (
            ValueError,
            UnicodeError,
            base64.binascii.Error,
        ) as exc:
            raise AutomationServiceError(
                422, "INVALID_CURSOR", "run cursor is invalid"
            ) from exc
        if (
            version != "v1"
            or cursor_automation != automation_id
            or not run_id
            or scheduled_at.tzinfo is not None
        ):
            raise AutomationServiceError(
                422, "INVALID_CURSOR", "run cursor is invalid"
            )
        return scheduled_at, run_id
