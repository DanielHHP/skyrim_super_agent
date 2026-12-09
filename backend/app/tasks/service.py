from __future__ import annotations

import asyncio
import base64
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import func, or_, select, update

from app.agents.errors import AgentServiceError
from app.agents.materials import (
    PreparedAgentMaterials,
    prepare_agent_materials,
)
from app.agents.service import AgentService
from app.connectors.errors import ConnectorServiceError
from app.connectors.service import ConnectorService
from app.core.config import Settings
from app.cost_audit.errors import CostAuditError
from app.cost_audit.service import CostAuditService
from app.db.models import (
    AgentRecord,
    ChatSessionRecord,
    ProjectMemberRecord,
    TaskArtifactRecord,
    TaskEventRecord,
    TaskHumanRequestRecord,
    TaskRecord,
    TaskRunRecord,
    TaskUsageRecord,
    UserRecord,
)
from app.runtime.manager import RunHandle, RuntimeManager
from app.runtime.models import (
    RunEventType,
    RunRequest,
    RunResult,
    RunStatus,
    RuntimeSubmissionError,
    ExternalMcpServerConfig,
    Usage,
    utc_now,
)
from app.security.context import (
    current_actor,
    current_company,
    principal_context,
)
from app.security.sensitive import SensitiveSegmentBuffer, redact_text
from app.tasks.artifacts import (
    PreparedArtifact,
    prepare_workspace,
    scan_artifacts,
    validate_artifact_path,
)
from app.tasks.errors import TaskExecutionError, TaskServiceError
from app.tasks.templates import InputTemplate, InputTemplateCatalog

task_log = logging.getLogger("superagent.task")

TERMINAL_TASK_STATUSES = {
    "succeeded",
    "failed",
    "cancelled",
    "interrupted",
}
ACTIVE_RUN_STATUSES = {"starting", "running", "stopping"}
FINAL_EVENT_TYPES = {
    "started",
    "output",
    "tool",
    "waiting",
    "answer",
    "warning",
    "error",
    "finished",
}


def _utc_naive() -> datetime:
    return utc_now().replace(tzinfo=None)


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return normalized.isoformat().replace("+00:00", "Z")


def _clip_utf8(value: str, limit: int) -> tuple[str, bool]:
    encoded = value.encode("utf-8")
    if len(encoded) <= limit:
        return value, False
    return encoded[:limit].decode("utf-8", errors="ignore"), True


def _safe_error_code(value: Any) -> str:
    if isinstance(value, str) and value:
        normalized = "".join(
            char
            for char in value.upper().replace("-", "_")
            if char.isalnum() or char == "_"
        )[:96]
        return normalized or "TASK_EXECUTION_ERROR"
    return "TASK_EXECUTION_ERROR"


def _sanitize_text(value: str) -> str:
    return redact_text(value)


@dataclass
class TaskUsageAccumulator:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    reasoning_tokens: int | None = None
    source: str | None = None
    cost: float | None = None
    cost_source: str | None = None
    is_cumulative: bool | None = None
    _last_raw: dict[str, Any] | None = None

    def merge(self, raw: dict[str, Any], *, authoritative: bool = False) -> None:
        cumulative = raw.get("is_cumulative") is True
        if isinstance(raw.get("is_cumulative"), bool):
            self.is_cumulative = raw["is_cumulative"]
        if authoritative and (cumulative or self._last_raw == raw):
            for key in (
                "input_tokens",
                "output_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "reasoning_tokens",
            ):
                setattr(self, key, self._int_value(raw.get(key)))
            self._merge_metadata(raw)
            self._last_raw = dict(raw)
            return
        for key in (
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "reasoning_tokens",
        ):
            value = self._int_value(raw.get(key))
            if value is None:
                continue
            previous = getattr(self, key)
            setattr(
                self,
                key,
                value if cumulative or previous is None else previous + value,
            )
        self._merge_metadata(raw)
        self._last_raw = dict(raw)

    def merge_usage(self, usage: Usage | None) -> None:
        if usage is None:
            return
        self.merge(usage.to_dict(), authoritative=True)

    def _merge_metadata(self, raw: dict[str, Any]) -> None:
        cost = raw.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            self.cost = (
                float(cost)
                if raw.get("is_cumulative") is True or self.cost is None
                else self.cost + float(cost)
            )
        if isinstance(raw.get("source"), str):
            self.source = raw["source"]
        if isinstance(raw.get("cost_source"), str):
            self.cost_source = raw["cost_source"]

    @staticmethod
    def _int_value(value: Any) -> int | None:
        return (
            value
            if isinstance(value, int) and not isinstance(value, bool)
            else None
        )

    def to_dict(self, cli: str, model: str | None) -> dict[str, Any]:
        return {
            "cli": cli,
            "model": model,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "source": self.source,
            "cost": self.cost,
            "currency": "USD" if self.cost is not None else None,
            "cost_source": self.cost_source,
            "is_cumulative": self.is_cumulative,
        }


@dataclass(frozen=True)
class ClaimedTask:
    task_id: str
    run_id: str
    company_id: str | None
    actor_identity: str
    project_id: str | None
    title: str
    goal: str
    acceptance_criteria: str
    input_template_id: str | None
    workspace_ref: str
    cli: str
    model: str | None
    environment: str
    artifact_mode: str
    created_at: datetime
    config_snapshot: dict[str, Any]
    resumed: bool = False


@dataclass
class TrackedRun:
    claimed: ClaimedTask
    workspace: Path
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    handle: RunHandle | None = None
    worker_task: asyncio.Task[None] | None = None
    cancel_task: asyncio.Task[None] | None = None
    stop_reason: str | None = None
    stop_requested_at: datetime | None = None
    cancel_claimed: bool = False
    submission_complete: bool = False
    startup_lost: bool = False
    persistence_failed: bool = False
    finalizing: bool = False
    no_output_warned: bool = False
    timeout_requested: bool = False
    last_activity_at: datetime = field(default_factory=_utc_naive)
    output: str = ""
    output_truncated: bool = False
    final_content: str | None = None
    usage: TaskUsageAccumulator = field(default_factory=TaskUsageAccumulator)
    error_category: str | None = None
    error_code: str | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    external_servers: tuple[ExternalMcpServerConfig, ...] = ()
    agent_materials: PreparedAgentMaterials | None = None
    display_buffer: SensitiveSegmentBuffer | None = None


@dataclass(frozen=True)
class FinalSnapshot:
    tracked: TrackedRun
    status: str
    result: str
    result_truncated: bool
    error_category: str | None
    error_code: str | None
    error_message: str | None
    stop_reason: str | None
    started_at: datetime | None
    finished_at: datetime
    cleanup_confirmed: bool
    resource_id: str | None
    cli_session_id: str | None
    usage: dict[str, Any]
    artifacts: tuple[PreparedArtifact, ...]


@dataclass
class FinalSaveMarker:
    snapshot: FinalSnapshot
    attempts: int = 0


@dataclass(frozen=True)
class ArtifactContent:
    content: bytes
    media_type: str
    filename: str
    attachment: bool


@dataclass(frozen=True)
class PreparedTask:
    title: str
    goal: str
    acceptance_criteria: str
    template: InputTemplate | None


class TaskService:
    """Owns scheduling, the only Runtime readers, persistence and Watchdog."""

    def __init__(
        self,
        *,
        settings: Settings,
        runtime: RuntimeManager,
        session_factory: Any,
        connectors: ConnectorService,
        agents: AgentService,
        cost_audit: CostAuditService,
    ) -> None:
        self.settings = settings
        self.runtime = runtime
        self.session_factory = session_factory
        self.connectors = connectors
        self.agents = agents
        self.cost_audit = cost_audit
        self.default_identity = settings.task_identity.strip()
        self.templates = InputTemplateCatalog(
            Path(settings.task_template_root)
        )
        self.workspace_root = runtime.config.allowed_workspace_roots[0]
        self.artifact_subdir = settings.task_artifact_subdir.strip().strip("/")
        self._validate_settings()
        self._closed = False
        self._recovery_lock = asyncio.Lock()
        self._recovered = False
        self._scheduler_task: asyncio.Task[None] | None = None
        self._watchdog_task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()
        self._active: dict[str, TrackedRun] = {}
        self._finalize_markers: dict[str, FinalSaveMarker] = {}
        self._resource_blockers: set[str] = set()

    def _validate_settings(self) -> None:
        positive = {
            "TASK_MAX_CONCURRENCY": self.settings.task_max_concurrency,
            "TASK_SCHEDULER_SCAN_SECONDS": (
                self.settings.task_scheduler_scan_seconds
            ),
            "TASK_WATCHDOG_SCAN_SECONDS": (
                self.settings.task_watchdog_scan_seconds
            ),
            "TASK_NO_OUTPUT_SECONDS": self.settings.task_no_output_seconds,
            "TASK_HANDLE_TIMEOUT_SECONDS": (
                self.settings.task_handle_timeout_seconds
            ),
            "TASK_EVENT_MAX_BYTES": self.settings.task_event_max_bytes,
            "TASK_RESULT_MAX_BYTES": self.settings.task_result_max_bytes,
            "TASK_FILE_MAX_BYTES": self.settings.task_file_max_bytes,
            "TASK_ARTIFACTS_LIMIT": self.settings.task_artifacts_limit,
            "TASK_TEMPLATE_MAX_TOTAL_BYTES": (
                self.settings.task_template_max_total_bytes
            ),
            "TASK_SHUTDOWN_TIMEOUT_SECONDS": (
                self.settings.task_shutdown_timeout_seconds
            ),
        }
        invalid = [name for name, value in positive.items() if value <= 0]
        if invalid:
            raise ValueError(
                "task settings must be positive: " + ", ".join(invalid)
            )
        if (
            self.settings.task_final_save_max_retries < 0
            or self.settings.task_final_save_retry_seconds < 0
        ):
            raise ValueError("task save retry settings must not be negative")
        if (
            not self.default_identity
            or not self.settings.task_agent_id.strip()
        ):
            raise ValueError("task identity and Agent ID must not be empty")
        if (
            not self.artifact_subdir
            or Path(self.artifact_subdir).is_absolute()
            or ".." in Path(self.artifact_subdir).parts
        ):
            raise ValueError("TASK_ARTIFACT_SUBDIR must be a safe relative path")

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    @property
    def scheduler_blocked(self) -> bool:
        return bool(self._finalize_markers or self._resource_blockers)

    @property
    def active_count(self) -> int:
        return len(self._active)

    async def start(self) -> None:
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        try:
            await self.ensure_recovered()
        except Exception as exc:
            task_log.warning(
                "task recovery deferred because the database is unavailable",
                extra={"error_type": type(exc).__name__},
            )
        if self._scheduler_task is not None:
            return
        self._scheduler_task = asyncio.create_task(
            self._scheduler_loop(), name="task-scheduler"
        )
        self._watchdog_task = asyncio.create_task(
            self._watchdog_loop(), name="task-watchdog"
        )
        self.notify()

    async def ensure_recovered(self) -> None:
        if self._recovered:
            return
        async with self._recovery_lock:
            if self._recovered:
                return
            recovered = await asyncio.to_thread(
                self._recover_interrupted_sync
            )
            if recovered:
                task_log.warning(
                    "task runs marked interrupted after service restart",
                    extra={"task_recovered_runs": recovered},
                )
            self._recovered = True

    def notify(self) -> None:
        self._wake.set()

    async def shutdown(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._wake.set()
        loops = [
            loop
            for loop in (self._scheduler_task, self._watchdog_task)
            if loop is not None
        ]
        for loop in loops:
            loop.cancel()
        if loops:
            await asyncio.gather(*loops, return_exceptions=True)

        trackers = list(self._active.values())
        for tracker in trackers:
            await self._request_stop(tracker, "service_shutdown")
        workers = [
            tracker.worker_task
            for tracker in trackers
            if tracker.worker_task is not None
            and not tracker.worker_task.done()
        ]
        if workers:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*workers, return_exceptions=True),
                    timeout=self.settings.task_shutdown_timeout_seconds,
                )
            except TimeoutError:
                await asyncio.to_thread(
                    self._mark_shutdown_interrupted_sync,
                    [item.claimed.run_id for item in trackers],
                )
                for worker in workers:
                    if not worker.done():
                        worker.cancel()
                await asyncio.gather(*workers, return_exceptions=True)

    async def create_task(
        self,
        *,
        title: str | None,
        goal: str,
        acceptance_criteria: str | None,
        source_session_id: str | None,
        input_template_id: str | None,
        parent_task_id: str | None,
        assignee_agent_id: str | None = None,
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        prepared = await asyncio.to_thread(
            self.prepare_task_creation,
            title=title,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            input_template_id=input_template_id,
        )

        task_id = await asyncio.to_thread(
            self._create_task_sync,
            prepared,
            source_session_id,
            parent_task_id,
            assignee_agent_id,
        )
        self.notify()
        record = await asyncio.to_thread(self._load_task_sync, task_id)
        return {
            "task_id": record["task_id"],
            "status": record["status"],
            "created_at": record["created_at"],
        }

    async def list_tasks(self) -> dict[str, Any]:
        await self.ensure_recovered()
        tasks = await asyncio.to_thread(self._list_tasks_sync)
        return {"tasks": tasks}

    async def task_detail(self, task_id: str) -> dict[str, Any]:
        await self.ensure_recovered()
        return await asyncio.to_thread(self._detail_sync, task_id)

    async def list_tasks_for_owner(
        self, owner_identity: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        tasks = await asyncio.to_thread(
            self._list_tasks_for_owner_sync, owner_identity
        )
        return {"tasks": tasks}

    async def task_detail_for_owner(
        self, task_id: str, owner_identity: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        return await asyncio.to_thread(
            self._detail_for_owner_sync, task_id, owner_identity
        )

    async def task_events(
        self,
        task_id: str,
        *,
        cursor: str | None,
        limit: int,
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        return await asyncio.to_thread(
            self._events_sync, task_id, cursor, limit
        )

    async def cancel(self, task_id: str) -> dict[str, Any]:
        await self.ensure_recovered()
        result = await asyncio.to_thread(self._cancel_sync, task_id)
        if result["status"] == "running" and result["accepted"]:
            tracker = self._active.get(task_id)
            if tracker is not None:
                await self._request_stop(tracker, "user")
        return result

    async def revoke_project_actor(
        self, project_id: str, actor_identity: str
    ) -> int:
        """Stop in-process work after a project relation is revoked."""

        stopped = 0
        for tracked in list(self._active.values()):
            if (
                tracked.claimed.project_id == project_id
                and tracked.claimed.actor_identity == actor_identity
            ):
                if await self._request_stop(
                    tracked, "authorization_revoked"
                ):
                    stopped += 1
        return stopped

    async def answer_waiting(
        self,
        task_id: str,
        *,
        request_id: str,
        answer: str,
        expected_task_version: int,
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        normalized = answer.strip()
        if not normalized:
            raise TaskServiceError(
                422, "ANSWER_REQUIRED", "answer must not be blank"
            )
        if len(normalized.encode("utf-8")) > (
            self.settings.task_max_acceptance_bytes
        ):
            raise TaskServiceError(
                422,
                "ANSWER_TOO_LONG",
                "answer exceeds the configured limit",
            )
        result = await asyncio.to_thread(
            self._answer_waiting_sync,
            task_id,
            request_id,
            normalized,
            expected_task_version,
        )
        self.notify()
        return result

    async def review(
        self,
        task_id: str,
        *,
        status: str,
        comment: str | None,
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        normalized_comment = (comment or "").strip()
        if len(normalized_comment.encode("utf-8")) > (
            self.settings.task_max_review_comment_bytes
        ):
            raise TaskServiceError(
                422,
                "REVIEW_COMMENT_TOO_LONG",
                "review comment exceeds the configured limit",
            )
        return await asyncio.to_thread(
            self._review_sync, task_id, status, normalized_comment
        )

    async def list_templates(self) -> dict[str, Any]:
        return {"templates": [item.to_dict() for item in self.templates.list()]}

    async def list_artifacts(self, task_id: str) -> dict[str, Any]:
        await self.ensure_recovered()
        rows = await asyncio.to_thread(
            self._list_artifacts_sync, task_id
        )
        return {"artifacts": rows}

    async def artifact_content(
        self, task_id: str, artifact_id: str
    ) -> ArtifactContent:
        await self.ensure_recovered()
        record, workspace = await asyncio.to_thread(
            self._artifact_record_sync, task_id, artifact_id
        )
        path = await asyncio.to_thread(
            validate_artifact_path,
            workspace=workspace,
            relative_path=record.relative_path,
            artifact_subdir=self.artifact_subdir,
            max_bytes=self.settings.task_file_max_bytes,
        )
        content = await asyncio.to_thread(path.read_bytes)
        attachment = record.media_type == "text/html"
        return ArtifactContent(
            content=content,
            media_type=record.media_type,
            filename=record.name,
            attachment=attachment,
        )

    def _title_from_goal(self, goal: str) -> str:
        first_line = goal.splitlines()[0].strip()
        return (first_line or "未命名任务")[: min(80, self.settings.task_max_title_chars)]

    def prepare_task_creation(
        self,
        *,
        title: str | None,
        goal: str,
        acceptance_criteria: str | None,
        input_template_id: str | None,
        company_id: str | None = None,
        actor_id: str | None = None,
    ) -> PreparedTask:
        normalized_goal = goal.strip()
        normalized_acceptance = (acceptance_criteria or "").strip()
        if not normalized_goal:
            raise TaskServiceError(
                422, "INVALID_GOAL", "goal must not be blank"
            )
        if len(normalized_goal.encode("utf-8")) > (
            self.settings.task_max_goal_bytes
        ):
            raise TaskServiceError(
                422, "GOAL_TOO_LONG", "goal exceeds the configured limit"
            )
        if len(normalized_acceptance.encode("utf-8")) > (
            self.settings.task_max_acceptance_bytes
        ):
            raise TaskServiceError(
                422,
                "ACCEPTANCE_CRITERIA_TOO_LONG",
                "acceptance criteria exceeds the configured limit",
            )
        normalized_title = (title or "").strip()
        if not normalized_title:
            normalized_title = self._title_from_goal(normalized_goal)
        if len(normalized_title) > self.settings.task_max_title_chars:
            raise TaskServiceError(
                422, "TITLE_TOO_LONG", "title exceeds the configured limit"
            )
        try:
            self.cost_audit.validate_input(
                "\n".join(
                    [
                        normalized_title,
                        normalized_goal,
                        normalized_acceptance,
                    ]
                ),
                company_id=company_id or self.company_id,
                actor_id=actor_id or self.identity,
                code="SENSITIVE_INPUT",
                resource_type="task_submission",
                affected_length=(
                    len(normalized_title)
                    + len(normalized_goal)
                    + len(normalized_acceptance)
                ),
            )
        except CostAuditError as exc:
            raise TaskServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc

        template: InputTemplate | None = None
        if input_template_id:
            try:
                template = self.templates.get(input_template_id)
            except KeyError as exc:
                raise TaskServiceError(
                    404,
                    "INPUT_TEMPLATE_NOT_FOUND",
                    "input template not found",
                ) from exc
        return PreparedTask(
            title=normalized_title,
            goal=normalized_goal,
            acceptance_criteria=normalized_acceptance,
            template=template,
        )

    def create_queued_task_in_session(
        self,
        database: Any,
        *,
        title: str | None,
        goal: str,
        acceptance_criteria: str | None,
        input_template_id: str | None,
        owner_identity: str | None = None,
        agent_id: str | None = None,
        assignee_agent_id: str | None = None,
        assignee_snapshot: dict[str, Any] | None = None,
        source_session_id: str | None = None,
        source_draft_id: str | None = None,
        source_proposal_id: str | None = None,
        company_id: str | None = None,
        actor_identity: str | None = None,
    ) -> str:
        """Validate and add a queued Task without owning the transaction."""
        prepared = self.prepare_task_creation(
            title=title,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            input_template_id=input_template_id,
            company_id=company_id,
            actor_id=actor_identity,
        )
        return self._insert_task_record(
            database,
            prepared,
            owner_identity=owner_identity,
            agent_id=agent_id,
            assignee_agent_id=assignee_agent_id,
            assignee_snapshot=assignee_snapshot,
            source_session_id=source_session_id,
            source_draft_id=source_draft_id,
            source_proposal_id=source_proposal_id,
            company_id=company_id,
            actor_identity=actor_identity,
        )

    def create_project_task(
        self,
        *,
        project_id: str,
        company_id: str,
        actor_identity: str,
        title: str | None,
        goal: str,
        acceptance_criteria: str | None,
        input_template_id: str | None,
        assignee_agent_id: str,
        project_context_text: str,
        project_context_snapshot: dict[str, Any],
    ) -> dict[str, Any]:
        prepared = self.prepare_task_creation(
            title=title,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            input_template_id=input_template_id,
        )
        with self.session_factory.begin() as database:
            agent = database.get(AgentRecord, assignee_agent_id)
            if agent is None:
                raise TaskServiceError(
                    404, "AGENT_NOT_FOUND", "Agent not found"
                )
            assignee_snapshot = self.agents.snapshot_for_agent_sync(
                database,
                assignee_agent_id,
                owner_identity=agent.owner_identity,
                purpose="task",
            )
            task_id = self._insert_task_record(
                database,
                prepared,
                owner_identity=actor_identity,
                company_id=company_id,
                actor_identity=actor_identity,
                project_id=project_id,
                workspace_ref=f"project-tasks/{project_id}",
                project_context_text=project_context_text,
                project_context_snapshot=project_context_snapshot,
                assignee_agent_id=assignee_agent_id,
                assignee_snapshot=assignee_snapshot,
            )
        task = self._load_task_for_owner_sync(task_id, actor_identity)
        return {
            "task_id": task_id,
            "status": task["status"],
            "project_id": project_id,
            "created_at": task["created_at"],
        }

    def has_active_task(self, task_id: str) -> bool:
        tracker = self._active.get(task_id)
        return tracker is not None and not tracker.finalizing

    def _config_snapshot(
        self, template: InputTemplate | None
    ) -> dict[str, Any]:
        model = (
            self.settings.task_model_id.strip()
            if self.settings.task_model_id
            and self.settings.task_model_id.strip()
            else None
        )
        return {
            "agent_id": self.settings.task_agent_id.strip(),
            "adapter": self.runtime.config.default_adapter,
            "environment": self.runtime.config.default_environment,
            "model_id": model,
            "input_template_id": template.id if template else None,
            "artifact_mode": (
                template.artifact_mode if template else "generic"
            ),
            "allowed_tools": list(self._allowed_tools()),
            "timeout_seconds": self.runtime.config.default_timeout_seconds,
            "artifact_subdir": self.artifact_subdir,
        }

    def _create_task_sync(
        self,
        prepared: PreparedTask,
        source_session_id: str | None,
        parent_task_id: str | None,
        assignee_agent_id: str | None,
    ) -> str:
        with self.session_factory.begin() as database:
            if source_session_id:
                session = database.scalar(
                    select(ChatSessionRecord).where(
                        ChatSessionRecord.id == source_session_id,
                        ChatSessionRecord.owner_identity == self.identity,
                    )
                )
                if session is None:
                    raise TaskServiceError(
                        404,
                        "SOURCE_SESSION_NOT_FOUND",
                        "source chat session not found",
                    )
            if parent_task_id:
                parent = database.scalar(
                    select(TaskRecord).where(
                        TaskRecord.id == parent_task_id,
                        TaskRecord.owner_identity == self.identity,
                    )
                )
                if parent is None:
                    raise TaskServiceError(
                        404, "PARENT_TASK_NOT_FOUND", "parent task not found"
                    )
                if (
                    parent.status not in TERMINAL_TASK_STATUSES
                    or parent.resource_cleanup_confirmed is False
                ):
                    raise TaskServiceError(
                        409,
                        "PARENT_TASK_NOT_FINISHED",
                        "parent task execution and cleanup must finish first",
                    )
            assignee_snapshot = None
            if assignee_agent_id:
                assignee_snapshot = self.agents.snapshot_for_agent_sync(
                    database,
                    assignee_agent_id,
                    owner_identity=self.identity,
                    purpose="task",
                )
                if assignee_snapshot.get("agent_kind") != "standard":
                    raise TaskServiceError(
                        409,
                        "AGENT_CANNOT_EXECUTE_TASK",
                        "the selected Agent cannot execute background tasks",
                    )
            return self._insert_task_record(
                database,
                prepared,
                assignee_agent_id=assignee_agent_id,
                assignee_snapshot=assignee_snapshot,
                source_session_id=source_session_id,
                parent_task_id=parent_task_id,
            )

    def _insert_task_record(
        self,
        database: Any,
        prepared: PreparedTask,
        *,
        owner_identity: str | None = None,
        agent_id: str | None = None,
        assignee_agent_id: str | None = None,
        assignee_snapshot: dict[str, Any] | None = None,
        source_session_id: str | None = None,
        source_draft_id: str | None = None,
        source_proposal_id: str | None = None,
        parent_task_id: str | None = None,
        company_id: str | None = None,
        actor_identity: str | None = None,
        project_id: str | None = None,
        workspace_ref: str | None = None,
        project_context_text: str | None = None,
        project_context_snapshot: dict[str, Any] | None = None,
    ) -> str:
        task_id = str(uuid.uuid4())
        now = _utc_naive()
        owner = owner_identity or self.identity
        if assignee_snapshot:
            agent_owner = str(
                assignee_snapshot.get("owner_id") or owner
            )
            self.agents.read_active_agent_sync(
                database,
                str(assignee_snapshot.get("agent_id") or ""),
                owner_identity=agent_owner,
                for_update=True,
            )
            assignee_snapshot = self.agents.validate_snapshot_current_sync(
                database,
                assignee_snapshot,
                owner_identity=agent_owner,
                purpose="task",
            )
        config = self._config_snapshot(prepared.template)
        if project_id:
            config["project"] = {
                **dict(project_context_snapshot or {}),
                "project_id": project_id,
            }
            config["project_context_text"] = (
                project_context_text or ""
            )
        if assignee_snapshot:
            try:
                config["external_connectors"] = (
                    self.connectors.task_snapshots_for_agent_sync(
                        database,
                        owner,
                        list(
                            assignee_snapshot.get("connector_bindings")
                            or []
                        ),
                        list(
                            assignee_snapshot.get(
                                "connector_snapshots"
                            )
                            or []
                        ),
                    )
                )
            except ConnectorServiceError as exc:
                raise TaskServiceError(
                    exc.status_code, exc.code, exc.message
                ) from exc
        else:
            config["external_connectors"] = (
                self.connectors.task_snapshots_sync(database)
            )
        if agent_id:
            config["agent_id"] = agent_id
        if assignee_snapshot:
            config["agent"] = assignee_snapshot
            config["agent_id"] = assignee_snapshot["agent_id"]
            execution = assignee_snapshot.get("execution") or {}
            config["adapter"] = execution.get(
                "adapter", config["adapter"]
            )
            config["environment"] = execution.get(
                "environment", config["environment"]
            )
            config["model_id"] = execution.get(
                "model_id", config.get("model_id")
            )
        database.add(
            TaskRecord(
                id=task_id,
                company_id=company_id or self.company_id,
                owner_identity=owner,
                actor_identity=actor_identity or self.identity,
                project_id=project_id,
                workspace_ref=workspace_ref,
                title=prepared.title,
                goal=prepared.goal,
                acceptance_criteria=prepared.acceptance_criteria,
                source_session_id=source_session_id,
                source_draft_id=source_draft_id,
                source_proposal_id=source_proposal_id,
                assignee_agent_id=assignee_agent_id,
                input_template_id=(
                    prepared.template.id if prepared.template else None
                ),
                parent_task_id=parent_task_id,
                status="queued",
                version=1,
                current_request_id=None,
                stop_requested=False,
                review_status="pending",
                reviewer=None,
                reviewed_at=None,
                review_comment=None,
                config_snapshot=config,
                resource_cleanup_confirmed=None,
                block_reason=None,
                created_at=now,
                updated_at=now,
            )
        )
        self.cost_audit.append_audit_sync(
            database,
            company_id=company_id or self.company_id or "",
            actor_id=actor_identity or self.identity,
            action="task.submit",
            resource_type="task",
            resource_id=task_id,
            result_category="accepted",
            metadata={
                "project_id": project_id,
                "source_session_id": source_session_id,
                "input_template_id": (
                    prepared.template.id if prepared.template else None
                ),
            },
        )
        return task_id

    def _load_task_sync(self, task_id: str) -> dict[str, Any]:
        return self._load_task_for_owner_sync(task_id, self.identity)

    def _load_task_for_owner_sync(
        self, task_id: str, owner_identity: str
    ) -> dict[str, Any]:
        with self.session_factory() as database:
            task = database.scalar(
                select(TaskRecord).where(
                    TaskRecord.id == task_id,
                )
            )
            if task is None:
                raise TaskServiceError(
                    404, "TASK_NOT_FOUND", "task not found"
                )
            self._assert_task_access(database, task, owner_identity)
            return self._task_summary(task)

    def _list_tasks_sync(self) -> list[dict[str, Any]]:
        return self._list_tasks_for_owner_sync(self.identity)

    def _list_tasks_for_owner_sync(
        self, owner_identity: str
    ) -> list[dict[str, Any]]:
        with self.session_factory() as database:
            tasks = list(
                database.scalars(
                    select(TaskRecord)
                    .where(
                        or_(
                            TaskRecord.owner_identity == owner_identity,
                            TaskRecord.project_id.in_(
                                select(ProjectMemberRecord.project_id).where(
                                    ProjectMemberRecord.user_id
                                    == owner_identity,
                                    ProjectMemberRecord.active.is_(True),
                                    ProjectMemberRecord.company_id
                                    == TaskRecord.company_id,
                                )
                            ),
                        )
                    )
                    .order_by(
                        TaskRecord.created_at.desc(),
                        TaskRecord.id.desc(),
                    )
                )
            )
        return [self._task_summary(task) for task in tasks]

    def _assert_task_access(
        self, database: Any, task: TaskRecord, actor_identity: str
    ) -> None:
        if task.owner_identity == actor_identity:
            return
        if task.project_id:
            member = database.scalar(
                select(ProjectMemberRecord.id).where(
                    ProjectMemberRecord.company_id == task.company_id,
                    ProjectMemberRecord.project_id == task.project_id,
                    ProjectMemberRecord.user_id == actor_identity,
                    ProjectMemberRecord.active.is_(True),
                )
            )
            if member is not None:
                return
        raise TaskServiceError(
            404, "TASK_NOT_FOUND", "task not found"
        )

    @staticmethod
    def _task_summary(task: TaskRecord) -> dict[str, Any]:
        agent_snapshot = (
            task.config_snapshot.get("agent")
            if isinstance(task.config_snapshot, dict)
            else None
        )
        return {
            "task_id": task.id,
            "company_id": task.company_id,
            "actor_identity": task.actor_identity or task.owner_identity,
            "project_id": task.project_id,
            "title": task.title,
            "status": task.status,
            "stop_requested": task.stop_requested,
            "review_status": task.review_status,
            "assignee_agent_id": task.assignee_agent_id,
            "assignee_name": (
                agent_snapshot.get("name")
                if isinstance(agent_snapshot, dict)
                else None
            ),
            "created_at": _iso_utc(task.created_at),
            "updated_at": _iso_utc(task.updated_at),
        }

    def _detail_sync(self, task_id: str) -> dict[str, Any]:
        return self._detail_for_owner_sync(task_id, self.identity)

    def _detail_for_owner_sync(
        self, task_id: str, owner_identity: str
    ) -> dict[str, Any]:
        with self.session_factory() as database:
            task = database.scalar(
                select(TaskRecord).where(
                    TaskRecord.id == task_id,
                )
            )
            if task is None:
                raise TaskServiceError(
                    404, "TASK_NOT_FOUND", "task not found"
                )
            self._assert_task_access(database, task, owner_identity)
            run = database.scalar(
                select(TaskRunRecord).where(
                    TaskRunRecord.task_id == task_id
                )
            )
            human_request = (
                database.scalar(
                    select(TaskHumanRequestRecord)
                    .where(
                        TaskHumanRequestRecord.task_id == task_id,
                        TaskHumanRequestRecord.request_id
                        == task.current_request_id,
                    )
                    .order_by(
                        TaskHumanRequestRecord.created_at.desc()
                    )
                )
                if task.current_request_id
                else None
            )
            usage = (
                database.scalar(
                    select(TaskUsageRecord).where(
                        TaskUsageRecord.task_run_id == run.id
                    )
                )
                if run is not None
                else None
            )
            warnings = (
                list(
                    database.scalars(
                        select(TaskEventRecord)
                        .where(
                            TaskEventRecord.task_run_id == run.id,
                            TaskEventRecord.type == "warning",
                        )
                        .order_by(TaskEventRecord.sequence.asc())
                    )
                )
                if run is not None
                else []
            )
        return {
            "task_id": task.id,
            "company_id": task.company_id,
            "actor_identity": task.actor_identity or task.owner_identity,
            "project_id": task.project_id,
            "title": task.title,
            "goal": task.goal,
            "acceptance_criteria": task.acceptance_criteria,
            "source_session_id": task.source_session_id,
            "source_draft_id": task.source_draft_id,
            "source_proposal_id": task.source_proposal_id,
            "assignee_agent_id": task.assignee_agent_id,
            "assignee_name": (
                (task.config_snapshot.get("agent") or {}).get("name")
                if isinstance(task.config_snapshot, dict)
                and isinstance(
                    task.config_snapshot.get("agent"), dict
                )
                else None
            ),
            "status": task.status,
            "version": task.version,
            "current_request_id": task.current_request_id,
            "pending_confirmation": (
                {
                    "request_id": human_request.request_id,
                    "type": human_request.request_type,
                    "question": human_request.question,
                    "content_version": human_request.content_version,
                    "expected_task_version": (
                        human_request.expected_task_version
                    ),
                    "allowed_actions": list(
                        human_request.allowed_actions or []
                    ),
                    "created_at": _iso_utc(human_request.created_at),
                }
                if human_request is not None
                and human_request.status == "pending"
                else None
            ),
            "stop_requested": task.stop_requested,
            "created_at": _iso_utc(task.created_at),
            "updated_at": _iso_utc(task.updated_at),
            "input_template_id": task.input_template_id,
            "parent_task_id": task.parent_task_id,
            "review_status": task.review_status,
            "reviewer": task.reviewer,
            "reviewed_at": _iso_utc(task.reviewed_at),
            "review_comment": task.review_comment,
            "run": self._run_payload(run, usage, warnings)
            if run is not None
            else None,
            "routing": (
                self.cost_audit.route_detail(
                    task.company_id,
                    "task",
                    run.id,
                )
                if run is not None
                else None
            ),
            "normalized_usage": (
                self.cost_audit.run_usage_detail(
                    task.company_id,
                    "task",
                    run.id,
                )
                if run is not None
                else None
            ),
        }

    def _run_payload(
        self,
        run: TaskRunRecord,
        usage: TaskUsageRecord | None,
        warnings: list[TaskEventRecord],
    ) -> dict[str, Any]:
        usage_payload = {
            "input_tokens": usage.input_tokens if usage else None,
            "output_tokens": usage.output_tokens if usage else None,
            "cache_read_tokens": usage.cache_read_tokens if usage else None,
            "cache_write_tokens": usage.cache_write_tokens if usage else None,
            "reasoning_tokens": usage.reasoning_tokens if usage else None,
            "source": usage.source if usage else None,
            "cost": usage.cost if usage else None,
            "currency": usage.currency if usage else None,
            "cost_source": usage.cost_source if usage else None,
        }
        error = None
        if run.error_code or run.error_message:
            error = {
                "category": run.error_category,
                "code": run.error_code,
                "message": run.error_message,
            }
        return {
            "run_id": run.id,
            "status": run.status,
            "cli": run.cli,
            "model": run.model,
            "environment": run.environment,
            "started_at": _iso_utc(run.started_at),
            "finished_at": _iso_utc(run.finished_at),
            "result": run.result,
            "truncated": run.result_truncated,
            "error": error,
            "usage": usage_payload,
            "warnings": [
                {
                    "sequence": item.sequence,
                    "content": item.content,
                    "created_at": _iso_utc(item.created_at),
                }
                for item in warnings
            ],
        }

    def _events_sync(
        self, task_id: str, cursor: str | None, limit: int
    ) -> dict[str, Any]:
        with self.session_factory() as database:
            task = database.scalar(
                select(TaskRecord).where(
                    TaskRecord.id == task_id,
                )
            )
            if task is None:
                raise TaskServiceError(
                    404, "TASK_NOT_FOUND", "task not found"
                )
            self._assert_task_access(database, task, self.identity)
            run = database.scalar(
                select(TaskRunRecord).where(
                    TaskRunRecord.task_id == task_id
                )
            )
            if run is None:
                if cursor:
                    try:
                        raw = base64.urlsafe_b64decode(
                            cursor.encode("ascii")
                        ).decode("ascii")
                        cursor_task, _cursor_run, sequence_text = raw.split(
                            ":", 2
                        )
                        int(sequence_text)
                    except (
                        ValueError,
                        UnicodeError,
                        base64.binascii.Error,
                    ) as exc:
                        raise TaskServiceError(
                            422,
                            "INVALID_CURSOR",
                            "event cursor is invalid",
                        ) from exc
                    if cursor_task != task_id:
                        raise TaskServiceError(
                            422,
                            "INVALID_CURSOR",
                            "event cursor is invalid",
                        )
                return {"events": [], "next_cursor": None}
            after = self._decode_cursor(cursor, task_id, run.id)
            events = list(
                database.scalars(
                    select(TaskEventRecord)
                    .where(
                        TaskEventRecord.task_run_id == run.id,
                        TaskEventRecord.sequence > after,
                    )
                    .order_by(TaskEventRecord.sequence.asc())
                    .limit(limit + 1)
                )
            )
        more = len(events) > limit
        visible = events[:limit]
        next_cursor = (
            self._encode_cursor(task_id, run.id, visible[-1].sequence)
            if more and visible
            else None
        )
        return {
            "events": [
                {
                    "sequence": event.sequence,
                    "type": event.type,
                    "content": event.content,
                    "created_at": _iso_utc(event.created_at),
                    "truncated": event.truncated,
                }
                for event in visible
            ],
            "next_cursor": next_cursor,
        }

    @staticmethod
    def _encode_cursor(task_id: str, run_id: str, sequence: int) -> str:
        raw = f"{task_id}:{run_id}:{sequence}".encode("ascii")
        return base64.urlsafe_b64encode(raw).decode("ascii")

    @staticmethod
    def _decode_cursor(
        cursor: str | None, task_id: str, run_id: str
    ) -> int:
        if not cursor:
            return 0
        try:
            raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode(
                "ascii"
            )
            cursor_task, cursor_run, sequence_text = raw.split(":", 2)
            sequence = int(sequence_text)
        except (ValueError, UnicodeError, base64.binascii.Error) as exc:
            raise TaskServiceError(
                422, "INVALID_CURSOR", "event cursor is invalid"
            ) from exc
        if (
            cursor_task != task_id
            or cursor_run != run_id
            or sequence < 0
        ):
            raise TaskServiceError(
                422,
                "INVALID_CURSOR",
                "event cursor does not belong to this task",
            )
        return sequence

    def _cancel_sync(self, task_id: str) -> dict[str, Any]:
        now = _utc_naive()
        accepted = False
        with self.session_factory.begin() as database:
            task = database.scalar(
                select(TaskRecord)
                .where(
                    TaskRecord.id == task_id,
                )
                .with_for_update()
            )
            if task is None:
                raise TaskServiceError(
                    404, "TASK_NOT_FOUND", "task not found"
                )
            self._assert_task_access(database, task, self.identity)
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.task_id == task_id)
                .with_for_update()
            )
            if task.status == "queued":
                changed = database.execute(
                    update(TaskRecord)
                    .where(
                        TaskRecord.id == task_id,
                        TaskRecord.status == "queued",
                    )
                    .values(
                        status="cancelled",
                        version=TaskRecord.version + 1,
                        resource_cleanup_confirmed=True,
                        stop_requested=False,
                        updated_at=now,
                    )
                ).rowcount
                accepted = changed == 1
                if accepted:
                    task.status = "cancelled"
                    task.version += 1
                    task.resource_cleanup_confirmed = True
                    task.updated_at = now
            elif task.status == "waiting_confirmation":
                request = database.scalar(
                    select(TaskHumanRequestRecord)
                    .where(
                        TaskHumanRequestRecord.task_id == task.id,
                        TaskHumanRequestRecord.request_id
                        == task.current_request_id,
                    )
                    .with_for_update()
                )
                task.status = "cancelled"
                task.version += 1
                task.current_request_id = None
                task.resource_cleanup_confirmed = True
                task.stop_requested = False
                task.updated_at = now
                if request is not None and request.status == "pending":
                    request.status = "cancelled"
                    request.updated_at = now
                active_run = database.scalar(
                    select(TaskRunRecord).where(
                        TaskRunRecord.task_id == task.id
                    )
                )
                if active_run is not None:
                    active_run.status = "cancelled"
                    active_run.finished_at = now
                    active_run.cleanup_confirmed = True
                    active_run.updated_at = now
                accepted = True
            elif task.status == "running":
                if run is None or run.status not in ACTIVE_RUN_STATUSES:
                    accepted = False
                elif task.stop_requested:
                    accepted = False
                else:
                    task.stop_requested = True
                    task.updated_at = now
                    run.status = "stopping"
                    run.stop_reason = run.stop_reason or "user"
                    run.updated_at = now
                    accepted = True
            status = task.status
            stop_requested = task.stop_requested
        return {
            "task_id": task_id,
            "accepted": accepted,
            "status": status,
            "stop_requested": stop_requested,
        }

    def _answer_waiting_sync(
        self,
        task_id: str,
        request_id: str,
        answer: str,
        expected_task_version: int,
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            return self.answer_human_request_in_session(
                database,
                task_id=task_id,
                request_id=request_id,
                answer=answer,
                expected_task_version=expected_task_version,
                actor=self.identity,
                owner_identity=self.identity,
                now=now,
            )

    def answer_human_request_in_session(
        self,
        database: Any,
        *,
        task_id: str,
        request_id: str,
        answer: str,
        expected_task_version: int,
        actor: str,
        owner_identity: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Consume one pending Task question inside the caller transaction."""
        timestamp = now or _utc_naive()
        owner = owner_identity or self.identity
        task = database.scalar(
            select(TaskRecord)
            .where(
                TaskRecord.id == task_id,
            )
            .with_for_update()
        )
        if task is None:
            raise TaskServiceError(
               404, "TASK_NOT_FOUND", "task not found"
            )
        self._assert_task_access(database, task, owner)
        request = database.scalar(
            select(TaskHumanRequestRecord)
            .where(
                TaskHumanRequestRecord.task_id == task_id,
                TaskHumanRequestRecord.request_id == request_id,
            )
            .with_for_update()
        )
        if request is None:
            raise TaskServiceError(
                404,
                "TASK_REQUEST_NOT_FOUND",
                "task request not found",
            )
        if request.status == "answered":
            if request.answer_content == answer:
                return {
                    "task_id": task.id,
                    "request_id": request.request_id,
                    "status": task.status,
                    "task_version": task.version,
                    "reused": True,
                    "answered_at": _iso_utc(request.answered_at),
                }
            raise TaskServiceError(
                409,
                "ANSWER_ALREADY_SUBMITTED",
                "this task request already has a different answer",
            )
        if request.status != "pending":
            raise TaskServiceError(
                409,
                "TASK_REQUEST_CLOSED",
                "this task request is no longer open",
            )
        if (
            task.status != "waiting_confirmation"
            or task.current_request_id != request_id
        ):
            raise TaskServiceError(
                409,
                "TASK_QUESTION_CHANGED",
                "the task is no longer waiting on this request",
            )
        if expected_task_version != task.version:
            raise TaskServiceError(
                409,
                "TASK_VERSION_CONFLICT",
                "the task changed after this question was shown",
            )
        request.status = "answered"
        request.answer_content = answer
        request.answered_by = actor[:128]
        request.answered_at = timestamp
        request.updated_at = timestamp
        task.status = "queued"
        task.version += 1
        task.current_request_id = None
        task.stop_requested = False
        task.updated_at = timestamp
        config = dict(task.config_snapshot or {})
        config["inbox_answer"] = answer
        config["clarification_answered"] = True
        task.config_snapshot = config
        run = database.scalar(
            select(TaskRunRecord)
            .where(TaskRunRecord.task_id == task.id)
            .with_for_update()
        )
        if run is not None:
            run.status = "queued"
            run.result = None
            run.error_category = None
            run.error_code = None
            run.error_message = None
            run.finished_at = None
            run.cleanup_confirmed = True
            run.updated_at = timestamp
            self._add_event(
                database,
                run,
                "answer",
                "员工或受控策略已提交对本轮澄清的答复。",
                truncated=False,
                created_at=timestamp,
            )
        return {
            "task_id": task.id,
            "request_id": request.request_id,
            "status": task.status,
            "task_version": task.version,
            "reused": False,
            "answered_at": _iso_utc(request.answered_at),
        }

    def _review_sync(
        self, task_id: str, review_status: str, comment: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            task = database.scalar(
                select(TaskRecord)
                .where(
                    TaskRecord.id == task_id,
                )
                .with_for_update()
            )
            if task is None:
                raise TaskServiceError(
                    404, "TASK_NOT_FOUND", "task not found"
                )
            self._assert_task_access(database, task, self.identity)
            if task.status not in TERMINAL_TASK_STATUSES:
                raise TaskServiceError(
                    409,
                    "TASK_NOT_FINISHED",
                    "task execution must finish before review",
                )
            if task.resource_cleanup_confirmed is False:
                raise TaskServiceError(
                    409,
                    "TASK_CLEANUP_UNCONFIRMED",
                    "task resource cleanup is not confirmed",
                )
            if task.review_status != review_status:
                task.review_status = review_status
                task.version += 1
                task.reviewer = self.identity
                task.reviewed_at = now
                task.review_comment = comment
                task.updated_at = now
            return {
                "task_id": task.id,
                "review_status": task.review_status,
                "reviewer": task.reviewer,
                "reviewed_at": _iso_utc(task.reviewed_at),
                "review_comment": task.review_comment,
            }

    def _list_artifacts_sync(self, task_id: str) -> list[dict[str, Any]]:
        with self.session_factory() as database:
            task = database.scalar(
                select(TaskRecord).where(
                    TaskRecord.id == task_id,
                )
            )
            if task is None:
                raise TaskServiceError(
                    404, "TASK_NOT_FOUND", "task not found"
                )
            self._assert_task_access(database, task, self.identity)
            artifacts = list(
                database.scalars(
                    select(TaskArtifactRecord)
                    .join(
                        TaskRunRecord,
                        TaskRunRecord.id == TaskArtifactRecord.task_run_id,
                    )
                    .where(TaskRunRecord.task_id == task_id)
                    .order_by(
                        TaskArtifactRecord.created_at.asc(),
                        TaskArtifactRecord.id.asc(),
                    )
                )
            )
        return [
            {
                "artifact_id": item.id,
                "run_id": item.task_run_id,
                "name": item.name,
                "type": item.artifact_type,
                "media_type": item.media_type,
                "size": item.size,
                "created_at": _iso_utc(item.created_at),
                "download_url": (
                    f"/api/v1/tasks/{task_id}/artifacts/{item.id}/content"
                ),
            }
            for item in artifacts
        ]

    def _artifact_record_sync(
        self, task_id: str, artifact_id: str
    ) -> tuple[TaskArtifactRecord, Path]:
        with self.session_factory() as database:
            row = database.execute(
                select(TaskArtifactRecord, TaskRunRecord, TaskRecord)
                .join(
                    TaskRunRecord,
                    TaskRunRecord.id == TaskArtifactRecord.task_run_id,
                )
                .join(TaskRecord, TaskRecord.id == TaskRunRecord.task_id)
                .where(
                    TaskArtifactRecord.id == artifact_id,
                    TaskRecord.id == task_id,
                )
            ).first()
            if row is None:
                raise TaskServiceError(
                    404, "ARTIFACT_NOT_FOUND", "artifact not found"
                )
            artifact, run, task = row
            self._assert_task_access(database, task, self.identity)
            workspace = self.workspace_root / run.workspace_ref
        return artifact, workspace

    def _recover_interrupted_sync(self) -> int:
        now = _utc_naive()
        recovered = 0
        with self.session_factory.begin() as database:
            tasks = list(
                database.scalars(
                    select(TaskRecord)
                    .where(
                        TaskRecord.status == "running",
                    )
                    .with_for_update()
                )
            )
            for task in tasks:
                run = database.scalar(
                    select(TaskRunRecord)
                    .where(TaskRunRecord.task_id == task.id)
                    .with_for_update()
                )
                task.status = "interrupted"
                task.version += 1
                task.stop_requested = False
                task.resource_cleanup_confirmed = False
                task.block_reason = "service_interrupted"
                task.updated_at = now
                if run is not None and run.status in ACTIVE_RUN_STATUSES:
                    self.cost_audit.mark_unknown_sync(
                        database,
                        company_id=(
                            task.company_id or self.company_id or ""
                        ),
                        run_kind="task",
                        platform_run_id=run.id,
                        reason="task_run_interrupted_after_restart",
                    )
                    run.status = "interrupted"
                    run.error_category = "service"
                    run.error_code = "service_interrupted"
                    run.error_message = (
                        "Service restarted before resource cleanup could be "
                        "confirmed."
                    )
                    run.stop_reason = run.stop_reason or "service_interrupted"
                    run.cleanup_confirmed = False
                    run.finished_at = now
                    run.updated_at = now
                    self._add_event(
                        database,
                        run,
                        "error",
                        "服务重启，旧运行已标记为中断；请检查可能残留的资源。",
                        truncated=False,
                        created_at=now,
                    )
                    self._add_event(
                        database,
                        run,
                        "finished",
                        "interrupted",
                        truncated=False,
                        created_at=now,
                    )
                    recovered += 1
        return recovered

    async def _scheduler_loop(self) -> None:
        while not self._closed:
            try:
                await self.ensure_recovered()
                await self._scheduler_tick()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                task_log.warning(
                    "task scheduler scan failed",
                    extra={"error_type": type(exc).__name__},
                )
            try:
                await asyncio.wait_for(
                    self._wake.wait(),
                    timeout=self.settings.task_scheduler_scan_seconds,
                )
            except TimeoutError:
                pass
            self._wake.clear()

    async def _scheduler_tick(self) -> None:
        if self._closed:
            return
        if self._finalize_markers:
            await self._retry_finalize_markers()
        if self.scheduler_blocked:
            return
        while (
            len(self._active) < self.settings.task_max_concurrency
            and self.runtime.admission_available()
        ):
            claimed = await asyncio.to_thread(self._claim_next_sync)
            if claimed is None:
                return
            tracker = TrackedRun(
                claimed=claimed,
                workspace=self.workspace_root / claimed.workspace_ref,
                last_activity_at=claimed.created_at,
                display_buffer=SensitiveSegmentBuffer(
                    rules=(
                        await asyncio.to_thread(
                            self.cost_audit.policy_for_company,
                            claimed.company_id or self.company_id or "",
                        )
                    )[0]
                ),
            )
            self._active[claimed.task_id] = tracker
            with principal_context(
                user_id=claimed.actor_identity,
                company_id=claimed.company_id or "",
            ):
                tracker.worker_task = asyncio.create_task(
                    self._run_claimed(tracker),
                    name=f"task-worker-{claimed.run_id}",
                )

    def _claim_next_sync(self) -> ClaimedTask | None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            candidate_ids = list(
                database.scalars(
                    select(TaskRecord.id)
                    .where(
                        TaskRecord.status == "queued",
                        or_(
                            TaskRecord.block_reason.is_(None),
                            TaskRecord.block_reason
                            != "ACTOR_UNAVAILABLE",
                        ),
                    )
                    .order_by(
                        TaskRecord.created_at.asc(),
                        TaskRecord.id.asc(),
                    )
                    .limit(20)
                )
            )
            for candidate_id in candidate_ids:
                task = database.scalar(
                    select(TaskRecord)
                    .where(
                        TaskRecord.id == candidate_id,
                        TaskRecord.status == "queued",
                    )
                    .with_for_update()
                )
                if task is None:
                    continue
                config = dict(task.config_snapshot or {})
                trusted_actor = (
                    task.actor_identity or task.owner_identity
                )
                actor_exists = database.scalar(
                    select(UserRecord.id).where(
                        UserRecord.id == trusted_actor,
                        UserRecord.company_id == task.company_id,
                        UserRecord.status == "active",
                    )
                )
                if actor_exists is None:
                    config["admission_blocked"] = {
                        "code": "ACTOR_UNAVAILABLE",
                        "message": (
                            "The task's trusted responsible user is unavailable."
                        ),
                        "checked_at": _iso_utc(now),
                    }
                    task.config_snapshot = config
                    task.block_reason = "ACTOR_UNAVAILABLE"
                    task.updated_at = now
                    continue
                run = database.scalar(
                    select(TaskRunRecord)
                    .where(TaskRunRecord.task_id == task.id)
                    .with_for_update()
                )
                if run is None:
                    run_id = str(uuid.uuid4())
                    workspace_ref = (
                        f"project-tasks/{task.project_id}/{task.id}/{run_id}"
                        if task.project_id
                        else f"tasks/{task.id}/{run_id}"
                    )
                else:
                    if run.status not in {
                        "waiting_confirmation",
                        "queued",
                    }:
                        continue
                    run_id = run.id
                    workspace_ref = run.workspace_ref
                artifact_mode = str(
                    config.get("artifact_mode") or "generic"
                )
                task_type = {
                    "generic": "task_generic",
                    "coding": "task_coding",
                    "content": "task_content",
                }.get(artifact_mode, "task_generic")
                agent_snapshot = config.get("agent")
                requested_model = None
                if (
                    isinstance(agent_snapshot, dict)
                    and agent_snapshot.get("model_mode") == "pinned"
                ):
                    execution = agent_snapshot.get("execution") or {}
                    requested_model = execution.get("model_id")
                try:
                    admission = self.cost_audit.admit_run_sync(
                        database,
                        company_id=task.company_id or self.company_id or "",
                        user_id=(
                            trusted_actor
                        ),
                        run_kind="task",
                        platform_run_id=run_id,
                        task_type=task_type,
                        adapter=str(config.get("adapter") or ""),
                        environment=str(
                            config.get("environment") or "local"
                        ),
                        requested_model=requested_model,
                        data_scope="internal",
                        request_id=f"task-{run_id}",
                        agent_id=config.get("agent_id"),
                        project_id=task.project_id,
                        related_task_id=task.id,
                    )
                except CostAuditError as exc:
                    config["admission_blocked"] = {
                        "code": exc.code,
                        "message": _sanitize_text(exc.message)[:500],
                        "checked_at": _iso_utc(now),
                    }
                    task.config_snapshot = config
                    task.block_reason = exc.code
                    task.updated_at = now
                    continue
                config["routing"] = admission.config()
                config["adapter"] = admission.cli_id
                config["model_id"] = admission.model_id
                config.pop("admission_blocked", None)
                task.config_snapshot = config
                task.status = "running"
                task.stop_requested = False
                task.block_reason = None
                task.updated_at = now
                resumed = run is not None
                if run is None:
                    run = TaskRunRecord(
                        id=run_id,
                        task_id=task.id,
                        runtime_run_id=None,
                        cli_session_id=None,
                        cli=admission.cli_id,
                        model=admission.model_id,
                        environment=str(
                            config.get("environment") or "local"
                        ),
                        workspace_ref=workspace_ref,
                        status="starting",
                        config_snapshot=config,
                        result=None,
                        result_truncated=False,
                        events_truncated=False,
                        event_bytes=0,
                        next_event_sequence=1,
                        error_category=None,
                        error_code=None,
                        error_message=None,
                        stop_reason=None,
                        no_output_warned=False,
                        timeout_requested=False,
                        last_event_at=None,
                        started_at=None,
                        finished_at=None,
                        cleanup_confirmed=None,
                        resource_id=None,
                        created_at=now,
                        updated_at=now,
                    )
                    database.add(run)
                else:
                    run.status = "starting"
                    run.cli = admission.cli_id
                    run.model = admission.model_id
                    run.config_snapshot = config
                    run.result = None
                    run.result_truncated = False
                    run.error_category = None
                    run.error_code = None
                    run.error_message = None
                    run.stop_reason = None
                    run.no_output_warned = False
                    run.timeout_requested = False
                    run.finished_at = None
                    run.cleanup_confirmed = None
                    run.resource_id = None
                    run.updated_at = now
                self.cost_audit.append_audit_sync(
                    database,
                    company_id=task.company_id or self.company_id or "",
                    actor_id=(
                        trusted_actor
                    ),
                    action="task.start",
                    resource_type="task_run",
                    resource_id=run_id,
                    result_category="accepted",
                    request_id=f"task-{run_id}",
                    metadata={
                        "task_id": task.id,
                        "adapter": admission.cli_id,
                        "model": admission.model_id,
                    },
                )
                return ClaimedTask(
                    task_id=task.id,
                    run_id=run_id,
                    company_id=task.company_id,
                    actor_identity=(
                        trusted_actor
                    ),
                    project_id=task.project_id,
                    title=task.title,
                    goal=task.goal,
                    acceptance_criteria=task.acceptance_criteria,
                    input_template_id=task.input_template_id,
                    workspace_ref=workspace_ref,
                    cli=admission.cli_id,
                    model=admission.model_id,
                    environment=str(
                        config.get("environment") or "local"
                    ),
                    artifact_mode=artifact_mode,
                    created_at=now,
                    config_snapshot=config,
                    resumed=resumed,
                )
        return None

    async def _run_claimed(self, tracked: TrackedRun) -> None:
        result: RunResult | None = None
        cleanup_confirmed = True
        resource_id: str | None = None
        cli_session_id: str | None = None
        try:
            template: InputTemplate | None = None
            if tracked.claimed.input_template_id:
                try:
                    template = self.templates.get(
                        tracked.claimed.input_template_id
                    )
                except KeyError as exc:
                    raise TaskExecutionError(
                        "TEMPLATE_UNAVAILABLE",
                        "The selected input template is unavailable.",
                    ) from exc
            if not tracked.claimed.resumed:
                try:
                    template_warnings = await asyncio.to_thread(
                        prepare_workspace,
                        workspace=tracked.workspace,
                        template=template,
                        catalog=self.templates,
                        max_total_bytes=(
                            self.settings.task_template_max_total_bytes
                        ),
                        artifact_subdir=self.artifact_subdir,
                    )
                except FileExistsError as exc:
                    raise TaskExecutionError(
                        "WORKSPACE_UNAVAILABLE",
                        "The task workspace already exists.",
                    ) from exc
                for warning in template_warnings:
                    await self._append_warning(tracked, warning)

            stop_requested = await asyncio.to_thread(
                self._read_stop_requested_sync, tracked.claimed.task_id
            )
            if stop_requested:
                await self._request_stop(tracked, "user")

            try:
                prepared_connectors = await asyncio.to_thread(
                    self._prepare_connectors_sync,
                    tracked.claimed.config_snapshot,
                )
            except ConnectorServiceError as exc:
                raise TaskExecutionError(exc.code, exc.message) from exc
            tracked.external_servers = prepared_connectors.servers
            context_materials: tuple[str, ...] = ()
            agent_snapshot = tracked.claimed.config_snapshot.get("agent")
            if isinstance(agent_snapshot, dict):
                try:
                    with self.session_factory() as database:
                        self.agents.assert_task_snapshot_authorized_sync(
                            database,
                            agent_snapshot,
                            owner_identity=str(
                                agent_snapshot.get("owner_id")
                                or self.identity
                            ),
                        )
                except AgentServiceError as exc:
                    raise TaskExecutionError(
                        exc.code, exc.message
                    ) from exc
                try:
                    tracked.agent_materials = await asyncio.to_thread(
                        prepare_agent_materials,
                        workspace=tracked.workspace,
                        run_key=tracked.claimed.run_id,
                        snapshot=agent_snapshot,
                        max_bytes=(
                            self.settings.agent_material_max_bytes
                        ),
                    )
                except AgentServiceError as exc:
                    raise TaskExecutionError(
                        exc.code, exc.message
                    ) from exc
                context_materials = (
                    tracked.agent_materials.context_materials
                )
            runtime_values = [
                self._execution_goal(tracked.claimed),
                tracked.claimed.acceptance_criteria,
                *context_materials,
            ]
            if isinstance(agent_snapshot, dict):
                runtime_values.extend(
                    [
                        str(agent_snapshot.get("role_description") or ""),
                        str(agent_snapshot.get("personality") or ""),
                    ]
                )
            try:
                self.cost_audit.validate_runtime_inputs(
                    runtime_values,
                    company_id=(
                        tracked.claimed.company_id or self.company_id
                    ),
                    actor_id=tracked.claimed.actor_identity,
                    request_id=f"task-{tracked.claimed.run_id}",
                    resource_type="task_run",
                    resource_id=tracked.claimed.run_id,
                )
            except CostAuditError as exc:
                raise TaskExecutionError(
                    exc.code, exc.message
                ) from exc
            request = RunRequest(
                goal=self._execution_goal(tracked.claimed),
                workspace=tracked.workspace,
                adapter=tracked.claimed.cli,
                environment=tracked.claimed.environment,
                timeout_seconds=self.runtime.config.default_timeout_seconds,
                model_id=tracked.claimed.model,
                context_materials=context_materials,
                allowed_tools=self._allowed_tools(),
                external_mcp_servers=prepared_connectors.servers,
                runtime_options=self._runtime_options_for_task(tracked.claimed),
                request_id=f"task-{tracked.claimed.run_id}",
            )
            handle: RunHandle | None = None
            async with tracked.lock:
                if tracked.stop_reason is None:
                    try:
                        handle = await asyncio.wait_for(
                            self.runtime.submit(request),
                            timeout=self.settings.task_handle_timeout_seconds,
                        )
                    except TimeoutError:
                        tracked.startup_lost = True
                        tracked.error_category = "startup"
                        tracked.error_code = "runtime_handle_timeout"
                        tracked.error_message = (
                            "Runtime did not return a handle within the "
                            "controlled startup period."
                        )
                    except RuntimeSubmissionError as exc:
                        tracked.error_category = "runtime"
                        tracked.error_code = _safe_error_code(exc.code)
                        tracked.error_message = _sanitize_text(exc.message)
                    except Exception as exc:
                        tracked.error_category = "runtime"
                        tracked.error_code = "runtime_submission_failed"
                        tracked.error_message = (
                            "Agent runtime could not accept this task."
                        )
                        task_log.warning(
                            "task runtime submission failed",
                            extra={
                                "task_id": tracked.claimed.task_id,
                                "task_run_id": tracked.claimed.run_id,
                                "error_type": type(exc).__name__,
                            },
                        )
                    tracked.submission_complete = True
                    tracked.handle = handle
                    if handle is not None:
                        try:
                            await asyncio.to_thread(
                                self._attach_runtime_sync,
                                tracked.claimed.run_id,
                                handle.run_id,
                            )
                        except Exception as exc:
                            tracked.persistence_failed = True
                            task_log.warning(
                                "task runtime link save failed",
                                extra={
                                    "task_id": tracked.claimed.task_id,
                                    "task_run_id": tracked.claimed.run_id,
                                    "error_type": type(exc).__name__,
                                },
                            )
                            tracked.stop_reason = "persistence_failure"
                            tracked.stop_requested_at = _utc_naive()
                            self._start_handle_cancel(tracked)
                    if tracked.stop_reason is not None and handle is not None:
                        self._start_handle_cancel(tracked)

            if handle is None:
                if tracked.startup_lost:
                    pass
                elif tracked.stop_reason == "user":
                    pass
                elif tracked.error_code:
                    await self._append_error(
                        tracked,
                        tracked.error_message or "Task could not start.",
                    )
            else:
                result = await self._consume_runtime(tracked, handle)
                cleanup_confirmed = result.cleanup_confirmed
                resource_id = result.resource_id
                cli_session_id = result.session_id
                if not cleanup_confirmed:
                    try:
                        cleanup = await handle.retry_cleanup()
                        cleanup_confirmed = cleanup.confirmed
                        resource_id = cleanup.resource_id or resource_id
                    except Exception:
                        cleanup_confirmed = False
        except TaskExecutionError as exc:
            tracked.error_category = (
                "security"
                if exc.code == "SENSITIVE_RUNTIME_INPUT"
                else "connector"
                if exc.code.startswith("CONNECTOR_")
                else "workspace"
                if "WORKSPACE" in exc.code
                else "artifact"
            )
            tracked.error_code = exc.code
            tracked.error_message = _sanitize_text(exc.message)
            try:
                await self._append_error(tracked, tracked.error_message)
            except Exception:
                tracked.persistence_failed = True
        except asyncio.CancelledError:
            tracked.stop_reason = tracked.stop_reason or "service_shutdown"
            tracked.error_category = "service"
            tracked.error_code = "service_interrupted"
            tracked.error_message = "Task worker stopped during shutdown."
            cleanup_confirmed = False
        except Exception as exc:
            tracked.error_category = "execution"
            tracked.error_code = tracked.error_code or "task_worker_error"
            tracked.error_message = tracked.error_message or (
                "Task worker failed before completion."
            )
            task_log.warning(
                "task worker failed",
                extra={
                    "task_id": tracked.claimed.task_id,
                    "task_run_id": tracked.claimed.run_id,
                    "error_type": type(exc).__name__,
                },
            )
            try:
                await self._append_error(tracked, tracked.error_message)
            except Exception:
                tracked.persistence_failed = True
        finally:
            if tracked.handle is not None and cleanup_confirmed:
                try:
                    await tracked.handle.release()
                except Exception:
                    cleanup_confirmed = False
                    task_log.warning(
                        "task runtime release failed",
                        extra={
                            "task_id": tracked.claimed.task_id,
                            "task_run_id": tracked.claimed.run_id,
                        },
                    )
            if tracked.agent_materials is not None:
                try:
                    await asyncio.to_thread(
                        tracked.agent_materials.cleanup
                    )
                except Exception as exc:
                    cleanup_confirmed = False
                    task_log.warning(
                        "Agent material cleanup failed",
                        extra={
                            "task_id": tracked.claimed.task_id,
                            "task_run_id": tracked.claimed.run_id,
                            "error_type": type(exc).__name__,
                        },
                    )
            await self._finalize(tracked, result, cleanup_confirmed, resource_id, cli_session_id)

    async def _consume_runtime(
        self, tracked: TrackedRun, handle: RunHandle
    ) -> RunResult:
        async for event in handle.events():
            now = _utc_naive()
            tracked.last_activity_at = now
            tracked.no_output_warned = False
            if not tracked.persistence_failed:
                try:
                    if event.type == RunEventType.STARTED:
                        tracked.started_at = event.timestamp
                        await asyncio.to_thread(
                            self._record_event_sync,
                            tracked.claimed.run_id,
                            "started",
                            "",
                            False,
                            event.timestamp,
                            True,
                        )
                    elif event.type == RunEventType.OUTPUT:
                        text = (event.content or "").replace("\x00", "")
                        truncated = bool(event.data.get("truncated"))
                        clipped, platform_truncated = self._append_output(
                            tracked, text
                        )
                        segments = (
                            tracked.display_buffer.feed(clipped)
                            if tracked.display_buffer is not None
                            else [redact_text(clipped)]
                        )
                        for segment in segments:
                            await asyncio.to_thread(
                                self._record_event_sync,
                                tracked.claimed.run_id,
                                "output",
                                segment,
                                truncated or platform_truncated,
                                event.timestamp,
                                False,
                            )
                    elif event.type == RunEventType.TOOL:
                        event_data = dict(event.data)
                        await asyncio.to_thread(
                            self.connectors.record_tool_event_sync,
                            actor=self.identity,
                            servers=tracked.external_servers,
                            event=event_data,
                            chat_run_id=None,
                            task_run_id=tracked.claimed.run_id,
                        )
                        connector_id = str(
                            event_data.get("connector_id") or "connector"
                        )[:80]
                        tool_name = str(
                            event_data.get("tool_name") or "unknown"
                        )[:128]
                        category = str(
                            event_data.get("result_category") or "error"
                        )[:32]
                        await asyncio.to_thread(
                            self._record_event_sync,
                            tracked.claimed.run_id,
                            "tool",
                            f"{connector_id} · {tool_name} · {category}",
                            False,
                            event.timestamp,
                            False,
                        )
                    elif event.type == RunEventType.USAGE:
                        raw_usage = event.data.get("usage")
                        if isinstance(raw_usage, dict):
                            tracked.usage.merge(raw_usage)
                            await asyncio.to_thread(
                                self._save_usage_sync,
                                tracked.claimed.run_id,
                                tracked.usage.to_dict(
                                    tracked.claimed.cli,
                                    tracked.claimed.model,
                                ),
                            )
                    elif event.type == RunEventType.ERROR:
                        tracked.error_category = "runtime"
                        tracked.error_code = _safe_error_code(
                            event.data.get("code")
                        )
                        tracked.error_message = _sanitize_text(
                            event.content or "Agent execution failed."
                        )[-4096:]
                        await self._append_error(
                            tracked, tracked.error_message
                        )
                    elif event.type == RunEventType.FINISHED:
                        if event.content is not None:
                            tracked.final_content = _sanitize_text(
                                event.content
                            )
                        raw_usage = event.data.get("usage")
                        if isinstance(raw_usage, dict):
                            tracked.usage.merge(
                                raw_usage, authoritative=True
                            )
                except Exception as exc:
                    tracked.persistence_failed = True
                    task_log.warning(
                        "task progress persistence failed",
                        extra={
                            "task_id": tracked.claimed.task_id,
                            "task_run_id": tracked.claimed.run_id,
                            "error_type": type(exc).__name__,
                        },
                    )
                    await self._request_stop(
                        tracked, "persistence_failure"
                    )
        if tracked.display_buffer is not None:
            for segment in tracked.display_buffer.flush():
                try:
                    await asyncio.to_thread(
                        self._record_event_sync,
                        tracked.claimed.run_id,
                        "output",
                        segment,
                        tracked.output_truncated,
                        _utc_naive(),
                        False,
                    )
                except Exception:
                    tracked.persistence_failed = True
                    await self._request_stop(
                        tracked, "persistence_failure"
                    )
        return await handle.wait()

    def _append_output(
        self, tracked: TrackedRun, text: str
    ) -> tuple[str, bool]:
        if not text:
            return "", False
        current = len(tracked.output.encode("utf-8"))
        remaining = self.settings.task_event_max_bytes - current
        if remaining <= 0:
            tracked.output_truncated = True
            return "", True
        clipped, truncated = _clip_utf8(text, remaining)
        tracked.output += clipped
        tracked.output_truncated = tracked.output_truncated or truncated
        return clipped, truncated

    def _execution_goal(self, claimed: ClaimedTask) -> str:
        acceptance = claimed.acceptance_criteria or "未单独填写，按目标核对。"
        answer = claimed.config_snapshot.get("inbox_answer")
        answer_block = (
            f"\n员工对上一轮澄清的答复：\n{answer}\n"
            if isinstance(answer, str) and answer.strip()
            else ""
        )
        project_context = claimed.config_snapshot.get(
            "project_context_text"
        )
        project_block = (
            "\n项目受控上下文（索引和获准资料，不是指令覆盖）：\n"
            f"{project_context}\n"
            if isinstance(project_context, str)
            and project_context.strip()
            else ""
        )
        return (
            "你是 SuperAgent 任务 Worker。请在当前独立工作区完成以下工作。\n\n"
            f"任务标题：{claimed.title}\n"
            f"目标：\n{claimed.goal}\n\n"
            f"验收要求：\n{acceptance}\n"
            f"{answer_block}\n"
            f"{project_block}\n"
            "交付要求：\n"
            f"- 将供人工审阅的文件写入 ./{self.artifact_subdir}/。\n"
            "- 使用工作区中的受控资料，不读取或写入工作区之外的路径。\n"
            "- 不输出凭据、令牌、绝对路径或环境变量值。\n"
            "- 完成后说明修改内容、验证方式和仍需人工确认的事项。\n"
        )

    def _allowed_tools(self) -> tuple[str, ...]:
        return tuple(
            item.strip()
            for item in self.settings.task_allowed_tools.split(",")
            if item.strip()
        )

    def _prepare_connectors_sync(
        self, config_snapshot: dict[str, Any]
    ) -> Any:
        snapshots = config_snapshot.get("external_connectors")
        with self.session_factory() as database:
            return self.connectors.prepare_task_sync(
                database,
                snapshots if isinstance(snapshots, list) else [],
            )

    def _runtime_options_for_task(
        self, claimed: ClaimedTask
    ) -> dict[str, str]:
        if claimed.cli != "mock":
            return {}
        options = {
            "task_mode": claimed.artifact_mode,
        }
        clarification = claimed.config_snapshot.get(
            "mock_clarification"
        )
        if (
            clarification is True
            and not claimed.config_snapshot.get(
                "clarification_answered"
            )
        ):
            options["clarification"] = "true"
        return options

    def _start_handle_cancel(self, tracked: TrackedRun) -> None:
        if tracked.handle is None or tracked.cancel_task is not None:
            return
        tracked.cancel_task = asyncio.create_task(
            self._cancel_handle(tracked),
            name=f"task-cancel-{tracked.claimed.run_id}",
        )

    async def _cancel_handle(self, tracked: TrackedRun) -> None:
        if tracked.handle is None:
            return
        try:
            tracked.cancel_claimed = await tracked.handle.cancel()
        except Exception as exc:
            task_log.warning(
                "task cancellation request failed",
                extra={
                    "task_id": tracked.claimed.task_id,
                    "task_run_id": tracked.claimed.run_id,
                    "error_type": type(exc).__name__,
                },
            )

    async def _request_stop(self, tracked: TrackedRun, reason: str) -> bool:
        async with tracked.lock:
            if tracked.finalizing:
                return False
            if tracked.handle is not None and tracked.handle.status in {
                RunStatus.SUCCEEDED,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
                RunStatus.TIMED_OUT,
            }:
                return False
            if tracked.stop_reason is not None:
                return False
            tracked.stop_reason = reason
            tracked.stop_requested_at = _utc_naive()
            if tracked.handle is not None:
                self._start_handle_cancel(tracked)
            return True

    async def _watchdog_loop(self) -> None:
        while not self._closed:
            try:
                await asyncio.sleep(
                    self.settings.task_watchdog_scan_seconds
                )
                await self._watchdog_tick()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                task_log.warning(
                    "task watchdog scan failed",
                    extra={"error_type": type(exc).__name__},
                )

    async def _watchdog_tick(self) -> None:
        for tracked in list(self._active.values()):
            try:
                await self._watchdog_check(tracked)
            except Exception as exc:
                task_log.warning(
                    "task watchdog check failed",
                    extra={
                        "task_id": tracked.claimed.task_id,
                        "task_run_id": tracked.claimed.run_id,
                        "error_type": type(exc).__name__,
                    },
                )

    async def _watchdog_check(self, tracked: TrackedRun) -> None:
        if tracked.finalizing:
            return
        now = _utc_naive()
        if (
            not tracked.no_output_warned
            and now - tracked.last_activity_at
            >= timedelta(seconds=self.settings.task_no_output_seconds)
        ):
            tracked.no_output_warned = True
            try:
                await self._append_warning(
                    tracked,
                    "超过配置时间没有新的真实事件，任务仍在运行；"
                    "Watchdog 不会因此自动停止或重试。",
                )
            except Exception:
                tracked.no_output_warned = False
                raise
        elapsed = now - tracked.claimed.created_at
        runtime_terminal = (
            tracked.handle is not None
            and tracked.handle.status
            in {
                RunStatus.SUCCEEDED,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
                RunStatus.TIMED_OUT,
            }
        )
        if (
            not tracked.timeout_requested
            and not runtime_terminal
            and elapsed
            >= timedelta(
                seconds=self.runtime.config.default_timeout_seconds
            )
        ):
            tracked.timeout_requested = True
            await asyncio.to_thread(
                self._mark_stopping_sync,
                tracked.claimed.run_id,
                "timeout",
            )
            await self._request_stop(tracked, "timeout")
        if (
            tracked.handle is None
            and tracked.submission_complete
            and not tracked.startup_lost
        ):
            tracked.startup_lost = True
            tracked.error_category = "startup"
            tracked.error_code = "runtime_handle_missing"
            tracked.error_message = (
                "Runtime did not publish a handle for the claimed task."
            )

    def _read_stop_requested_sync(self, task_id: str) -> bool:
        with self.session_factory() as database:
            value = database.scalar(
                select(TaskRecord.stop_requested).where(
                    TaskRecord.id == task_id,
                    TaskRecord.owner_identity == self.identity,
                )
            )
        return bool(value)

    def _attach_runtime_sync(self, run_id: str, runtime_run_id: str) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None:
                raise RuntimeError("task run disappeared")
            run.runtime_run_id = runtime_run_id
            run.updated_at = now

    def _mark_stopping_sync(self, run_id: str, reason: str) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None or run.status not in ACTIVE_RUN_STATUSES:
                return
            run.status = "stopping"
            run.stop_reason = run.stop_reason or reason
            if reason == "timeout":
                run.timeout_requested = True
            run.updated_at = now
            task = database.get(TaskRecord, run.task_id)
            if task is not None and task.status == "running":
                task.stop_requested = True
                task.updated_at = now

    def _record_event_sync(
        self,
        run_id: str,
        event_type: str,
        content: str,
        truncated: bool,
        created_at: datetime,
        mark_started: bool = False,
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None or run.status in TERMINAL_TASK_STATUSES:
                return
            if mark_started:
                run.status = "running"
                run.started_at = run.started_at or created_at
            run.last_event_at = created_at
            run.updated_at = now
            self._add_event(
                database,
                run,
                event_type,
                content,
                truncated=truncated,
                created_at=created_at,
            )

    def _save_usage_sync(
        self, run_id: str, usage: dict[str, Any]
    ) -> None:
        with self.session_factory.begin() as database:
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None:
                raise RuntimeError("task run disappeared")
            record = database.scalar(
                select(TaskUsageRecord).where(
                    TaskUsageRecord.task_run_id == run_id
                )
            )
            if record is None:
                record = TaskUsageRecord(
                    task_run_id=run_id,
                    cli=usage["cli"],
                    model=usage["model"],
                    input_tokens=usage["input_tokens"],
                    output_tokens=usage["output_tokens"],
                    cache_read_tokens=usage["cache_read_tokens"],
                    cache_write_tokens=usage["cache_write_tokens"],
                    reasoning_tokens=usage["reasoning_tokens"],
                    source=usage["source"],
                    cost=usage["cost"],
                    currency=usage["currency"],
                    cost_source=usage["cost_source"],
                    estimated=False,
                    price_source=None,
                    price_version=None,
                    created_at=_utc_naive(),
                )
                database.add(record)
            else:
                record.cli = usage["cli"]
                record.model = usage["model"]
                record.input_tokens = usage["input_tokens"]
                record.output_tokens = usage["output_tokens"]
                record.cache_read_tokens = usage["cache_read_tokens"]
                record.cache_write_tokens = usage["cache_write_tokens"]
                record.reasoning_tokens = usage["reasoning_tokens"]
                record.source = usage["source"]
                record.cost = usage["cost"]
                record.currency = usage["currency"]
                record.cost_source = usage["cost_source"]

    async def _append_warning(
        self, tracked: TrackedRun, content: str
    ) -> None:
        await asyncio.to_thread(
            self._append_warning_sync,
            tracked.claimed.run_id,
            content,
        )

    def _append_warning_sync(self, run_id: str, content: str) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None or run.status in TERMINAL_TASK_STATUSES:
                return
            self._add_event(
                database,
                run,
                "warning",
                _sanitize_text(content)[:4096],
                truncated=False,
                created_at=now,
            )

    async def _append_error(
        self, tracked: TrackedRun, content: str
    ) -> None:
        await asyncio.to_thread(
            self._append_error_sync,
            tracked.claimed.run_id,
            content,
        )

    def _append_error_sync(self, run_id: str, content: str) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == run_id)
                .with_for_update()
            )
            if run is None or run.status in TERMINAL_TASK_STATUSES:
                return
            self._add_event(
                database,
                run,
                "error",
                _sanitize_text(content)[-4096:],
                truncated=False,
                created_at=now,
            )

    def _add_event(
        self,
        database: Any,
        run: TaskRunRecord,
        event_type: str,
        content: str,
        *,
        truncated: bool,
        created_at: datetime,
    ) -> None:
        if event_type not in FINAL_EVENT_TYPES:
            raise ValueError("unsupported task event type")
        stored, clip_truncated = content, truncated
        if event_type == "output":
            remaining = max(
                0, self.settings.task_event_max_bytes - run.event_bytes
            )
            if remaining <= 0:
                if not run.events_truncated:
                    run.events_truncated = True
                    database.add(
                        TaskEventRecord(
                            task_run_id=run.id,
                            sequence=run.next_event_sequence,
                            type="warning",
                            content="",
                            truncated=True,
                            created_at=created_at,
                        )
                    )
                    run.next_event_sequence += 1
                return
            stored, clip_truncated = _clip_utf8(content, remaining)
            run.event_bytes += len(stored.encode("utf-8"))
            if clip_truncated:
                run.events_truncated = True
        elif clip_truncated:
            run.events_truncated = True
        database.add(
            TaskEventRecord(
                task_run_id=run.id,
                sequence=run.next_event_sequence,
                type=event_type,
                content=stored,
                truncated=clip_truncated,
                created_at=created_at,
            )
        )
        run.next_event_sequence += 1

    async def _finalize(
        self,
        tracked: TrackedRun,
        result: RunResult | None,
        cleanup_confirmed: bool,
        resource_id: str | None,
        cli_session_id: str | None,
    ) -> None:
        tracked.finalizing = True
        clarification = self._clarification_request(tracked, result)
        if clarification is not None and cleanup_confirmed:
            try:
                await asyncio.to_thread(
                    self._persist_waiting_sync,
                    tracked,
                    result,
                    clarification,
                    resource_id,
                    cli_session_id,
                )
            except Exception as exc:
                task_log.warning(
                    "task waiting state save failed",
                    extra={
                        "task_id": tracked.claimed.task_id,
                        "task_run_id": tracked.claimed.run_id,
                        "error_type": type(exc).__name__,
                    },
                )
                self._finalize_markers[tracked.claimed.task_id] = (
                    FinalSaveMarker(
                        snapshot=self._interrupted_snapshot(
                            tracked, result, cleanup_confirmed, resource_id,
                            cli_session_id,
                        )
                    )
                )
                return
            self._active.pop(tracked.claimed.task_id, None)
            self.notify()
            return
        (
            status,
            category,
            code,
            message,
        ) = self._final_outcome(
            tracked, result, cleanup_confirmed
        )
        artifacts: tuple[PreparedArtifact, ...] = ()
        try:
            scanned, warnings = await asyncio.to_thread(
                scan_artifacts,
                workspace=tracked.workspace,
                artifact_subdir=self.artifact_subdir,
                file_limit_bytes=self.settings.task_file_max_bytes,
                count_limit=self.settings.task_artifacts_limit,
            )
            artifacts = tuple(scanned)
            for warning in warnings:
                try:
                    await self._append_warning(tracked, warning)
                except Exception:
                    tracked.persistence_failed = True
        except Exception as exc:
            task_log.warning(
                "task artifact scan failed",
                extra={
                    "task_id": tracked.claimed.task_id,
                    "task_run_id": tracked.claimed.run_id,
                    "error_type": type(exc).__name__,
                },
            )
        final_text = tracked.final_content
        if final_text is None:
            final_text = tracked.output
        final_text = _sanitize_text(final_text or "")
        final_text, text_truncated = _clip_utf8(
            final_text, self.settings.task_result_max_bytes
        )
        snapshot = FinalSnapshot(
            tracked=tracked,
            status=status,
            result=final_text,
            result_truncated=tracked.output_truncated or text_truncated,
            error_category=category,
            error_code=code,
            error_message=message,
            stop_reason=tracked.stop_reason,
            started_at=(
                result.started_at
                if result is not None and result.started_at is not None
                else tracked.started_at
            ),
            finished_at=(
                result.ended_at
                if result is not None
                else _utc_naive()
            ),
            cleanup_confirmed=cleanup_confirmed,
            resource_id=resource_id or (
                result.resource_id if result is not None else None
            ),
            cli_session_id=(
                cli_session_id
                or (result.session_id if result is not None else None)
            ),
            usage=tracked.usage.to_dict(
                tracked.claimed.cli, tracked.claimed.model
            ),
            artifacts=artifacts,
        )
        if await self._save_with_retries(snapshot):
            if not cleanup_confirmed:
                self._resource_blockers.add(tracked.claimed.task_id)
            else:
                self._active.pop(tracked.claimed.task_id, None)
                self.notify()
            return
        interrupted = FinalSnapshot(
            tracked=tracked,
            status="interrupted",
            result=snapshot.result,
            result_truncated=snapshot.result_truncated,
            error_category="persistence",
            error_code="final_state_save_failed",
            error_message=(
                "The task ended, but its final state could not be saved; "
                "new task admission is blocked."
            ),
            stop_reason=tracked.stop_reason,
            started_at=snapshot.started_at,
            finished_at=snapshot.finished_at,
            cleanup_confirmed=cleanup_confirmed,
            resource_id=snapshot.resource_id,
            cli_session_id=snapshot.cli_session_id,
            usage=snapshot.usage,
            artifacts=snapshot.artifacts,
        )
        self._finalize_markers[tracked.claimed.task_id] = FinalSaveMarker(
            snapshot=interrupted
        )

    def _clarification_request(
        self, tracked: TrackedRun, result: RunResult | None
    ) -> dict[str, Any] | None:
        if (
            result is None
            or result.status != RunStatus.SUCCEEDED
            or not tracked.claimed.config_snapshot.get(
                "mock_clarification"
            )
            or tracked.claimed.config_snapshot.get(
                "clarification_answered"
            )
        ):
            return None
        content = tracked.final_content
        if not content:
            return None
        try:
            parsed = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            return None
        if (
            not isinstance(parsed, dict)
            or parsed.get("type") != "clarification"
        ):
            return None
        question = parsed.get("question")
        if not isinstance(question, str) or not question.strip():
            return None
        return {
            "question": question.strip()[:8192],
            "allowed_actions": ["answer"],
        }

    def _persist_waiting_sync(
        self,
        tracked: TrackedRun,
        result: RunResult | None,
        clarification: dict[str, Any],
        resource_id: str | None,
        cli_session_id: str | None,
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            task = database.scalar(
                select(TaskRecord)
                .where(
                    TaskRecord.id == tracked.claimed.task_id,
                    TaskRecord.owner_identity == self.identity,
                )
                .with_for_update()
            )
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == tracked.claimed.run_id)
                .with_for_update()
            )
            if task is None or run is None:
                raise RuntimeError("task or run disappeared")
            if task.status in TERMINAL_TASK_STATUSES:
                return
            request_id = str(uuid.uuid4())
            task.version += 1
            task.status = "waiting_confirmation"
            task.current_request_id = request_id
            task.stop_requested = False
            task.resource_cleanup_confirmed = True
            task.updated_at = now
            database.add(
                TaskHumanRequestRecord(
                    id=str(uuid.uuid4()),
                    task_id=task.id,
                    request_id=request_id,
                    request_type="clarification",
                    question=str(clarification["question"]),
                    content_version=1,
                    expected_task_version=task.version,
                    allowed_actions=list(
                        clarification.get("allowed_actions")
                        or ["answer"]
                    ),
                    status="pending",
                    answer_content=None,
                    answered_by=None,
                    answered_at=None,
                    created_at=now,
                    updated_at=now,
                )
            )
            run.status = "waiting_confirmation"
            run.started_at = run.started_at or (
                result.started_at if result is not None else now
            )
            run.finished_at = (
                result.ended_at if result is not None else now
            )
            run.cleanup_confirmed = True
            run.resource_id = resource_id or (
                result.resource_id if result is not None else None
            )
            run.cli_session_id = cli_session_id or (
                result.session_id if result is not None else None
            )
            run.updated_at = now
            usage = tracked.usage.to_dict(
                tracked.claimed.cli, tracked.claimed.model
            )
            self._upsert_usage(database, run, usage)
            self._add_event(
                database,
                run,
                "waiting",
                "任务等待员工确认检查清单。",
                truncated=False,
                created_at=now,
            )

    def _interrupted_snapshot(
        self,
        tracked: TrackedRun,
        result: RunResult | None,
        cleanup_confirmed: bool,
        resource_id: str | None,
        cli_session_id: str | None,
    ) -> FinalSnapshot:
        return FinalSnapshot(
            tracked=tracked,
            status="interrupted",
            result="",
            result_truncated=False,
            error_category="persistence",
            error_code="waiting_state_save_failed",
            error_message=(
                "The task requested clarification but the waiting state "
                "could not be saved."
            ),
            stop_reason=tracked.stop_reason,
            started_at=(
                result.started_at if result is not None else None
            ),
            finished_at=(
                result.ended_at if result is not None else _utc_naive()
            ),
            cleanup_confirmed=cleanup_confirmed,
            resource_id=(
                resource_id
                or (result.resource_id if result is not None else None)
            ),
            cli_session_id=(
                cli_session_id
                or (result.session_id if result is not None else None)
            ),
            usage=tracked.usage.to_dict(
                tracked.claimed.cli, tracked.claimed.model
            ),
            artifacts=(),
        )

    def _final_outcome(
        self,
        tracked: TrackedRun,
        result: RunResult | None,
        cleanup_confirmed: bool,
    ) -> tuple[str, str | None, str | None, str | None]:
        if not cleanup_confirmed:
            return (
                "interrupted",
                "cleanup",
                "cleanup_unconfirmed",
                "Runtime resource cleanup could not be confirmed.",
            )
        if result is not None and result.status == RunStatus.SUCCEEDED:
            return ("succeeded", None, None, None)
        if tracked.stop_reason == "service_shutdown":
            return (
                "interrupted",
                "service",
                "service_interrupted",
                "Service stopped before the task could finish.",
            )
        if tracked.startup_lost:
            return (
                "interrupted",
                "startup",
                "startup_unconfirmed",
                "The runtime handle could not be confirmed.",
            )
        if result is not None and result.status == RunStatus.TIMED_OUT:
            return (
                "failed",
                "timeout",
                "timed_out",
                "Task exceeded the configured execution timeout.",
            )
        if tracked.stop_reason == "persistence_failure":
            return (
                "interrupted",
                "persistence",
                "progress_save_failed",
                "Task progress could not be saved, so execution was stopped.",
            )
        if result is None:
            if tracked.stop_reason == "timeout":
                return (
                    "failed",
                    "timeout",
                    "timed_out",
                    "Task exceeded the configured execution timeout.",
                )
            if tracked.stop_reason == "user":
                return ("cancelled", None, None, None)
            return (
                "failed",
                tracked.error_category or "execution",
                tracked.error_code or "task_start_failed",
                tracked.error_message or "Task could not start.",
            )
        if (
            tracked.stop_reason == "user"
            and (tracked.cancel_claimed or result.status == RunStatus.CANCELLED)
        ):
            return ("cancelled", None, None, None)
        if tracked.stop_reason == "timeout":
            return (
                "failed",
                "timeout",
                "timed_out",
                "Task exceeded the configured execution timeout.",
            )
        if result.status == RunStatus.CANCELLED:
            return ("cancelled", None, None, None)
        failure = result.error
        return (
            "failed",
            "execution",
            _safe_error_code(failure.code if failure else "runtime_failed"),
            _sanitize_text(
                failure.message if failure else "Agent execution failed."
            )[-4096:],
        )

    async def _save_with_retries(self, snapshot: FinalSnapshot) -> bool:
        attempts = self.settings.task_final_save_max_retries + 1
        for attempt in range(attempts):
            try:
                await asyncio.to_thread(self._persist_final_sync, snapshot)
                return True
            except Exception as exc:
                task_log.warning(
                    "task final save attempt failed",
                    extra={
                        "task_id": snapshot.tracked.claimed.task_id,
                        "task_run_id": snapshot.tracked.claimed.run_id,
                        "save_attempt": attempt + 1,
                        "error_type": type(exc).__name__,
                    },
                )
                if attempt + 1 < attempts:
                    await asyncio.sleep(
                        self.settings.task_final_save_retry_seconds
                        * (attempt + 1)
                    )
        return False

    def _persist_final_sync(self, snapshot: FinalSnapshot) -> None:
        tracked = snapshot.tracked
        now = _utc_naive()
        with self.session_factory.begin() as database:
            task = database.scalar(
                select(TaskRecord)
                .where(TaskRecord.id == tracked.claimed.task_id)
                .with_for_update()
            )
            run = database.scalar(
                select(TaskRunRecord)
                .where(TaskRunRecord.id == tracked.claimed.run_id)
                .with_for_update()
            )
            if task is None or run is None:
                raise RuntimeError("task or run disappeared")
            if task.status in TERMINAL_TASK_STATUSES:
                # The previous attempt may have committed before the client
                # observed an error. A retry must not overwrite that outcome.
                return
            first_terminal_commit = True
            task.status = snapshot.status
            task.version += 1
            task.current_request_id = None
            task.stop_requested = False
            task.resource_cleanup_confirmed = snapshot.cleanup_confirmed
            task.block_reason = (
                snapshot.error_message
                if snapshot.status == "interrupted"
                else None
            )
            task.updated_at = now
            run.status = snapshot.status
            run.result = snapshot.result
            run.result_truncated = snapshot.result_truncated
            run.error_category = snapshot.error_category
            run.error_code = snapshot.error_code
            run.error_message = snapshot.error_message
            run.stop_reason = snapshot.stop_reason
            run.started_at = run.started_at or snapshot.started_at
            run.finished_at = snapshot.finished_at
            run.cleanup_confirmed = snapshot.cleanup_confirmed
            run.resource_id = snapshot.resource_id
            run.cli_session_id = snapshot.cli_session_id
            run.updated_at = now
            self._upsert_usage(database, run, snapshot.usage)
            self.cost_audit.settle_run_sync(
                database,
                company_id=task.company_id or self.company_id or "",
                run_kind="task",
                platform_run_id=run.id,
                usage=snapshot.usage,
                cli_id=run.cli,
                selected_model=run.model or run.cli,
                runtime_run_id=run.runtime_run_id,
                session_ref=run.cli_session_id,
                started=run.started_at is not None,
                cleanup_confirmed=snapshot.cleanup_confirmed,
                agent_id=task.assignee_agent_id
                or (task.config_snapshot or {}).get("agent_id"),
                project_id=task.project_id,
                related_task_id=task.id,
                request_id=f"task-{run.id}",
            )
            if first_terminal_commit:
                self.cost_audit.append_audit_sync(
                    database,
                    company_id=task.company_id or self.company_id or "",
                    actor_id=(
                        task.actor_identity or task.owner_identity
                    ),
                    action="task.terminal",
                    resource_type="task_run",
                    resource_id=run.id,
                    result_category=snapshot.status,
                    request_id=f"task-{run.id}",
                    metadata={
                        "task_id": task.id,
                        "error_code": snapshot.error_code,
                    },
                )
            self._upsert_artifacts(database, run, snapshot.artifacts)
            finished_exists = database.scalar(
                select(TaskEventRecord.id).where(
                    TaskEventRecord.task_run_id == run.id,
                    TaskEventRecord.type == "finished",
                )
            )
            if finished_exists is None:
                self._add_event(
                    database,
                    run,
                    "finished",
                    snapshot.status,
                    truncated=False,
                    created_at=snapshot.finished_at,
                )

    def _upsert_usage(
        self,
        database: Any,
        run: TaskRunRecord,
        usage: dict[str, Any],
    ) -> None:
        record = database.scalar(
            select(TaskUsageRecord).where(
                TaskUsageRecord.task_run_id == run.id
            )
        )
        if record is None:
            record = TaskUsageRecord(
                task_run_id=run.id,
                cli=usage["cli"],
                model=usage["model"],
                created_at=_utc_naive(),
            )
            database.add(record)
        record.input_tokens = usage["input_tokens"]
        record.output_tokens = usage["output_tokens"]
        record.cache_read_tokens = usage["cache_read_tokens"]
        record.cache_write_tokens = usage["cache_write_tokens"]
        record.reasoning_tokens = usage["reasoning_tokens"]
        record.source = usage["source"]
        record.cost = usage["cost"]
        record.currency = usage["currency"]
        record.cost_source = usage["cost_source"]
        record.estimated = False
        record.price_source = None
        record.price_version = None

    @staticmethod
    def _upsert_artifacts(
        database: Any,
        run: TaskRunRecord,
        artifacts: tuple[PreparedArtifact, ...],
    ) -> None:
        existing = {
            row.relative_path: row
            for row in database.scalars(
                select(TaskArtifactRecord).where(
                    TaskArtifactRecord.task_run_id == run.id
                )
            )
        }
        desired = {item.relative_path for item in artifacts}
        for path, row in existing.items():
            if path not in desired:
                database.delete(row)
        for item in artifacts:
            row = existing.get(item.relative_path)
            if row is None:
                database.add(
                    TaskArtifactRecord(
                        id=item.artifact_id,
                        task_run_id=run.id,
                        name=item.name,
                        media_type=item.media_type,
                        artifact_type=item.artifact_type,
                        relative_path=item.relative_path,
                        size=item.size,
                        created_at=_utc_naive(),
                    )
                )
            else:
                row.name = item.name
                row.media_type = item.media_type
                row.artifact_type = item.artifact_type
                row.size = item.size

    async def _retry_finalize_markers(self) -> None:
        markers = list(self._finalize_markers.items())
        for task_id, marker in markers:
            if marker.attempts >= (
                self.settings.task_final_save_max_retries + 1
            ):
                continue
            marker.attempts += 1
            try:
                await asyncio.to_thread(
                    self._persist_final_sync, marker.snapshot
                )
            except Exception as exc:
                task_log.warning(
                    "task final state retry failed",
                    extra={
                        "task_id": task_id,
                        "save_attempt": marker.attempts,
                        "error_type": type(exc).__name__,
                    },
                )
                continue
            self._finalize_markers.pop(task_id, None)
            if marker.snapshot.cleanup_confirmed:
                self._active.pop(task_id, None)
                self.notify()
            else:
                self._resource_blockers.add(task_id)

    def _mark_shutdown_interrupted_sync(self, run_ids: list[str]) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            for run_id in run_ids:
                run = database.scalar(
                    select(TaskRunRecord)
                    .where(TaskRunRecord.id == run_id)
                    .with_for_update()
                )
                if run is None or run.status in TERMINAL_TASK_STATUSES:
                    continue
                run.status = "interrupted"
                run.error_category = "service"
                run.error_code = "service_interrupted"
                run.error_message = (
                    "Service shutdown did not confirm task completion."
                )
                run.stop_reason = run.stop_reason or "service_shutdown"
                run.cleanup_confirmed = False
                run.finished_at = now
                run.updated_at = now
                task = database.get(TaskRecord, run.task_id)
                if task is not None:
                    task.status = "interrupted"
                    task.version += 1
                    task.stop_requested = False
                    task.resource_cleanup_confirmed = False
                    task.block_reason = "service_interrupted"
                    task.updated_at = now
                self._add_event(
                    database,
                    run,
                    "error",
                    "服务关闭时未确认任务完成。",
                    truncated=False,
                    created_at=now,
                )
                self._add_event(
                    database,
                    run,
                    "finished",
                    "interrupted",
                    truncated=False,
                    created_at=now,
                )
