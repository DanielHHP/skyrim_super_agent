from __future__ import annotations

import asyncio
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.agents.drafts import AgentDraftService
from app.agents.errors import AgentServiceError
from app.agents.materials import (
    PreparedAgentMaterials,
    prepare_agent_materials,
)
from app.agents.service import AgentService
from app.chat.errors import ChatServiceError
from app.chat.stream import ChatDisplayQueue, ChatStreamEvent
from app.collaboration.access import require_agent_access
from app.collaboration.errors import CollaborationError
from app.connectors.service import ConnectorService, PreparedConnectorRun
from app.core.config import Settings
from app.cost_audit.errors import CostAuditError
from app.cost_audit.service import CostAuditService
from app.db.models import (
    ChatCliSessionRecord,
    ChatMessageRecord,
    ChatRunRecord,
    ChatSessionRecord,
    ChatUsageRecord,
    AgentRecord,
    AgentMemberRecord,
    ProjectMemberRecord,
    TaskDraftRecord,
    UserRecord,
)
from app.task_drafts.service import DraftServiceError
from app.mcp.grants import (
    CONTINUATION_TOOLS,
    DISCUSSION_TOOLS,
    AGENT_CONTINUATION_TOOLS,
    SUPER_DISCUSSION_TOOLS,
    McpGrantService,
    PreparedGrant,
)
from app.mcp.server import McpPlatform
from app.runtime.manager import RunHandle, RuntimeManager
from app.runtime.models import (
    RunEventType,
    RunRequest,
    RunResult,
    RunStatus,
    RuntimeSubmissionError,
    ExternalMcpServerConfig,
    utc_now,
)
from app.security.context import current_actor, current_company
from app.security.sensitive import SensitiveSegmentBuffer, redact_text

chat_log = logging.getLogger("superagent.chat")

DEFAULT_SESSION_TITLE = "新对话"
INTERRUPTED_ERROR = "service_interrupted"
def _utc_naive() -> datetime:
    return utc_now().replace(tzinfo=None)


def _as_utc_naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return normalized.isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class ReservedChatRun:
    session_id: str
    run_id: str
    user_message_id: str
    assistant_message_id: str
    goal: str
    workspace: Path
    session_ref: str | None
    config_snapshot: dict[str, Any]
    mcp_token: str | None = None
    mcp_draft_id: str | None = None
    request_id: str | None = None
    external_snapshots: tuple[dict[str, Any], ...] = ()
    external_mcp_servers: tuple[ExternalMcpServerConfig, ...] = ()
    draft_type: str | None = None
    mcp_tools: tuple[str, ...] = ()


@dataclass
class FinalSnapshot:
    session_id: str
    run_id: str
    runtime_run_id: str | None
    assistant_message_id: str
    status: str
    content: str
    truncated: bool
    error_code: str | None
    error_message: str | None
    cleanup_confirmed: bool
    started: bool
    cli_session_id: str | None
    started_at: datetime | None
    ended_at: datetime
    usage: dict[str, Any] | None
    adapter: str
    model_id: str | None


@dataclass
class UsageAccumulator:
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    source: str | None = None
    cost: float | None = None
    cost_source: str | None = None
    is_cumulative: bool | None = None
    _last_raw: dict[str, Any] | None = None

    def merge(self, raw: dict[str, Any], *, authoritative: bool = False) -> None:
        cumulative = raw.get("is_cumulative") is True
        if isinstance(raw.get("is_cumulative"), bool):
            self.is_cumulative = raw["is_cumulative"]
        if authoritative and (
            cumulative or self._last_raw == raw
        ):
            self.input_tokens = self._int_value(raw.get("input_tokens"))
            self.output_tokens = self._int_value(raw.get("output_tokens"))
            self.cache_read_tokens = self._int_value(
                raw.get("cache_read_tokens")
            )
            self.cache_write_tokens = self._int_value(
                raw.get("cache_write_tokens")
            )
            cost = raw.get("cost_usd")
            self.cost = (
                float(cost)
                if isinstance(cost, (int, float))
                and not isinstance(cost, bool)
                else None
            )
            if isinstance(raw.get("source"), str):
                self.source = raw["source"]
            if isinstance(raw.get("cost_source"), str):
                self.cost_source = raw["cost_source"]
            self._last_raw = dict(raw)
            return
        for key in (
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
        ):
            value = raw.get(key)
            if not isinstance(value, int) or isinstance(value, bool):
                continue
            previous = getattr(self, key)
            setattr(
                self,
                key,
                value
                if cumulative or previous is None
                else previous + value,
            )
        cost = raw.get("cost_usd")
        if isinstance(cost, (int, float)) and not isinstance(cost, bool):
            self.cost = (
                float(cost)
                if cumulative or self.cost is None
                else self.cost + float(cost)
            )
        if isinstance(raw.get("source"), str):
            self.source = raw["source"]
        if isinstance(raw.get("cost_source"), str):
            self.cost_source = raw["cost_source"]
        self._last_raw = dict(raw)

    @staticmethod
    def _int_value(value: Any) -> int | None:
        return (
            value
            if isinstance(value, int) and not isinstance(value, bool)
            else None
        )

    def to_dict(self) -> dict[str, Any] | None:
        values = (
            self.input_tokens,
            self.output_tokens,
            self.cache_read_tokens,
            self.cache_write_tokens,
            self.source,
            self.cost,
            self.cost_source,
            self.is_cumulative,
        )
        if all(value is None for value in values):
            return None
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "source": self.source,
            "cost": self.cost,
            "currency": "USD" if self.cost is not None else None,
            "cost_source": self.cost_source,
            "is_cumulative": self.is_cumulative,
        }


@dataclass
class RunDisplayState:
    queue: ChatDisplayQueue
    next_sequence: int = 2
    handle: RunHandle | None = None

    def event(
        self,
        event_type: str,
        *,
        session_id: str,
        run_id: str,
        data: dict[str, Any],
    ) -> ChatStreamEvent:
        event = ChatStreamEvent(
            type=event_type,
            session_id=session_id,
            run_id=run_id,
            sequence=self.next_sequence,
            data=data,
        )
        self.next_sequence += 1
        return event


@dataclass
class SaveFailureMarker:
    snapshot: FinalSnapshot
    attempts: int = 0


@dataclass
class _RunTracker:
    session_id: str
    run_id: str
    state: RunDisplayState
    output: str = ""
    truncated: bool = False
    usage: UsageAccumulator = field(default_factory=UsageAccumulator)
    error_code: str | None = None
    error_message: str | None = None
    started: bool = False
    final_content: str | None = None
    started_at: datetime | None = None
    display_buffer: SensitiveSegmentBuffer | None = None


class ChatService:
    """Owns persisted Chat state and the only Runtime event readers."""

    def __init__(
        self,
        *,
        settings: Settings,
        runtime: RuntimeManager,
        session_factory: Any,
        mcp_platform: McpPlatform,
        connectors: ConnectorService,
        agents: AgentService,
        cost_audit: CostAuditService,
    ) -> None:
        self.settings = settings
        self.runtime = runtime
        self.session_factory = session_factory
        self.mcp_platform = mcp_platform
        self.connectors = connectors
        self.agents = agents
        self.cost_audit = cost_audit
        self.mcp_grants: McpGrantService = mcp_platform.grants
        self.default_identity = settings.chat_identity.strip()
        positive = {
            "CHAT_MAX_MESSAGE_BYTES": settings.chat_max_message_bytes,
            "CHAT_MAX_REPLY_BYTES": settings.chat_max_reply_bytes,
            "CHAT_EVENT_QUEUE_MAX_EVENTS": (
                settings.chat_event_queue_max_events
            ),
            "CHAT_EVENT_QUEUE_MAX_BYTES": (
                settings.chat_event_queue_max_bytes
            ),
        }
        invalid = [name for name, value in positive.items() if value <= 0]
        if invalid:
            raise ValueError(
                "chat settings must be positive: " + ", ".join(invalid)
            )
        if settings.chat_save_max_retries < 0:
            raise ValueError("CHAT_SAVE_MAX_RETRIES must not be negative")
        if (
            not self.default_identity.strip()
            or not settings.chat_agent_id.strip()
        ):
            raise ValueError("chat identity and agent ID must not be empty")
        self.workspace_root = runtime.config.allowed_workspace_roots[0]
        self._recovery_lock = asyncio.Lock()
        self._recovered = False
        self._displays: dict[str, RunDisplayState] = {}
        self._background_tasks: set[asyncio.Task[None]] = set()
        self._cancel_tasks: set[asyncio.Task[Any]] = set()
        self._cancel_requested: set[str] = set()
        self._save_failures: dict[str, SaveFailureMarker] = {}
        self._save_failures_lock = threading.Lock()
        self._closing = False

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    async def ensure_recovered(self) -> None:
        if self._recovered:
            return
        async with self._recovery_lock:
            if self._recovered:
                return
            await asyncio.to_thread(self._recover_interrupted_sync)
            self._recovered = True

    async def create_session(
        self, agent_id: str | None = None
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        selected_agent_id = (
            agent_id or self.settings.chat_agent_id.strip()
        )
        try:
            return await self.agents.create_session(selected_agent_id)
        except AgentServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc

    async def list_sessions(self) -> dict[str, Any]:
        await self.ensure_recovered()
        await self._retry_failed_saves()
        rows, agents = await asyncio.to_thread(
            self._list_sessions_sync
        )
        return {
            "sessions": [
                self._session_payload(row, agents.get(row.agent_id))
                for row in rows
            ]
        }

    async def messages(self, session_id: str) -> dict[str, Any]:
        await self.ensure_recovered()
        await self._retry_failed_saves()
        with self._save_failures_lock:
            marker = self._save_failures.get(session_id)
        return await asyncio.to_thread(
            self._messages_sync,
            session_id,
            marker.snapshot.run_id if marker else None,
        )

    async def session_access_available(self, session_id: str) -> bool:
        try:
            await asyncio.to_thread(self._load_session_sync, session_id)
            return True
        except ChatServiceError:
            return False

    async def task_drafts(
        self, session_id: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        await asyncio.to_thread(self._load_session_sync, session_id)
        if self.mcp_platform.task_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "task draft service is unavailable",
            )
        return await self.mcp_platform.task_drafts.list_for_session(
            self.identity, session_id
        )

    async def confirm_task_draft(
        self, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        await asyncio.to_thread(self._load_session_sync, session_id)
        if self.mcp_platform.task_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "task draft service is unavailable",
            )
        try:
            return await self.mcp_platform.task_drafts.confirm(
                self.identity, session_id, draft_id
            )
        except DraftServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc

    async def cancel_task_draft(
        self, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        await asyncio.to_thread(self._load_session_sync, session_id)
        if self.mcp_platform.task_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "task draft service is unavailable",
            )
        try:
            return await self.mcp_platform.task_drafts.cancel(
                self.identity, session_id, draft_id
            )
        except DraftServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc

    async def continue_task_draft(
        self,
        session_id: str,
        draft_id: str,
        request_id: str | None = None,
    ) -> ChatDisplayQueue:
        await self.ensure_recovered()
        self._require_runtime_capacity()
        await self._retry_failed_saves()
        with self._save_failures_lock:
            if session_id in self._save_failures:
                raise ChatServiceError(
                    409,
                    "SAVE_FAILED",
                    "the previous reply is not saved; retry is still blocked",
                )
        if self.mcp_platform.task_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "task draft service is unavailable",
            )
        try:
            await self.mcp_platform.task_drafts.ready_for_continue(
                self.identity, session_id, draft_id
            )
        except DraftServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc
        content = (
            f"用户已确认任务草案 {draft_id}。"
            "请调用 create_task，并仅使用服务端保存的草案内容创建任务。"
        )
        reserved = await asyncio.to_thread(
            self._reserve_run_sync,
            session_id,
            content,
            request_id,
            draft_id,
            "task",
        )
        queue = self._start_reserved_run(reserved)
        return queue

    async def agent_drafts(self, session_id: str) -> dict[str, Any]:
        await self.ensure_recovered()
        await asyncio.to_thread(self._load_session_sync, session_id)
        if self.mcp_platform.agent_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "Agent draft service is unavailable",
            )
        return await self.mcp_platform.agent_drafts.list_for_session(
            self.identity, session_id
        )

    async def confirm_agent_draft(
        self, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        await asyncio.to_thread(self._load_session_sync, session_id)
        if self.mcp_platform.agent_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "Agent draft service is unavailable",
            )
        try:
            return await self.mcp_platform.agent_drafts.confirm(
                self.identity, session_id, draft_id
            )
        except AgentServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc

    async def cancel_agent_draft(
        self, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        await self.ensure_recovered()
        await asyncio.to_thread(self._load_session_sync, session_id)
        if self.mcp_platform.agent_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "Agent draft service is unavailable",
            )
        try:
            return await self.mcp_platform.agent_drafts.cancel(
                self.identity, session_id, draft_id
            )
        except AgentServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc

    async def continue_agent_draft(
        self,
        session_id: str,
        draft_id: str,
        request_id: str | None = None,
    ) -> ChatDisplayQueue:
        await self.ensure_recovered()
        self._require_runtime_capacity()
        await self._retry_failed_saves()
        with self._save_failures_lock:
            if session_id in self._save_failures:
                raise ChatServiceError(
                    409,
                    "SAVE_FAILED",
                    "the previous reply is not saved; retry is still blocked",
                )
        if self.mcp_platform.agent_drafts is None:
            raise ChatServiceError(
                503,
                "MCP_UNAVAILABLE",
                "Agent draft service is unavailable",
            )
        try:
            await self.mcp_platform.agent_drafts.ready_for_continue(
                self.identity, session_id, draft_id
            )
        except AgentServiceError as exc:
            raise ChatServiceError(
                exc.status_code, exc.code, exc.message
            ) from exc
        content = (
            f"用户已确认数字员工草案 {draft_id}。"
            "请调用 create_agent，并仅使用服务端保存的草案内容创建 Agent。"
        )
        reserved = await asyncio.to_thread(
            self._reserve_run_sync,
            session_id,
            content,
            request_id,
            draft_id,
            "agent",
        )
        return self._start_reserved_run(reserved)

    async def send_message(
        self,
        session_id: str,
        content: str,
        request_id: str | None = None,
    ) -> ChatDisplayQueue:
        await self.ensure_recovered()
        self._require_runtime_capacity()
        normalized = content.strip()
        if not normalized:
            raise ChatServiceError(
                422, "INVALID_MESSAGE", "message must not be blank"
            )
        if len(normalized.encode("utf-8")) > self.settings.chat_max_message_bytes:
            raise ChatServiceError(
                422, "MESSAGE_TOO_LONG", "message exceeds the configured limit"
            )
        await asyncio.to_thread(self._load_session_sync, session_id)
        await asyncio.to_thread(
            self.cost_audit.validate_input,
            normalized,
            company_id=self.company_id,
            actor_id=self.identity,
            code="SENSITIVE_INPUT",
            request_id=request_id,
            resource_type="chat_message",
            resource_id=session_id,
            affected_length=len(normalized),
        )
        await self._retry_failed_saves()
        with self._save_failures_lock:
            if session_id in self._save_failures:
                raise ChatServiceError(
                    409,
                    "SAVE_FAILED",
                    "the previous reply is not saved; retry is still blocked",
                )
        reserved = await asyncio.to_thread(
            self._reserve_run_sync,
            session_id,
            normalized,
            request_id,
        )
        queue = self._start_reserved_run(reserved)
        return queue

    def _require_runtime_capacity(self) -> None:
        if not self.runtime.admission_available():
            raise ChatServiceError(
                429,
                "CHAT_CAPACITY_EXCEEDED",
                "shared runtime capacity is exhausted; no message was saved",
            )

    def _start_reserved_run(
        self, reserved: ReservedChatRun
    ) -> ChatDisplayQueue:
        queue = ChatDisplayQueue(
            max_events=self.settings.chat_event_queue_max_events,
            max_bytes=self.settings.chat_event_queue_max_bytes,
        )
        state = RunDisplayState(queue=queue)
        self._displays[reserved.run_id] = state
        queue.publish(
            ChatStreamEvent(
                type="accepted",
                session_id=reserved.session_id,
                run_id=reserved.run_id,
                sequence=1,
                data={
                    "user_message_id": reserved.user_message_id,
                    "assistant_message_id": reserved.assistant_message_id,
                },
            )
        )
        task = asyncio.create_task(
            self._run_chat(reserved, state),
            name=f"chat-run-{reserved.run_id}",
        )
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return queue

    async def stop(self, session_id: str) -> dict[str, Any]:
        await self.ensure_recovered()
        await self._retry_failed_saves()
        session = await asyncio.to_thread(
            self._load_session_sync, session_id
        )
        run_id = session.current_run_id
        with self._save_failures_lock:
            save_failed = session_id in self._save_failures
        if (
            run_id is None
            or run_id not in self._displays
            or save_failed
        ):
            return {
                "session_id": session_id,
                "run_id": None,
                "accepted": False,
                "status": "save_failed" if save_failed else session.status,
            }
        accepted = self._request_cancel(run_id)
        return {
            "session_id": session_id,
            "run_id": run_id,
            "accepted": accepted,
            "status": "stopping",
        }

    async def shutdown(self) -> None:
        self._closing = True
        for task in list(self._cancel_tasks):
            task.cancel()
        for task in list(self._background_tasks):
            task.cancel()
        if self._background_tasks:
            await asyncio.gather(
                *list(self._background_tasks), return_exceptions=True
            )
        await self.runtime.close()

    def _request_cancel(self, run_id: str) -> bool:
        if run_id in self._cancel_requested:
            return False
        self._cancel_requested.add(run_id)
        state = self._displays.get(run_id)
        if state is not None and state.handle is not None:
            self._start_cancel_task(state.handle)
        return True

    def _start_cancel_task(self, handle: RunHandle) -> None:
        task = asyncio.create_task(
            self._cancel_handle(handle),
            name=f"chat-cancel-{handle.run_id}",
        )
        self._cancel_tasks.add(task)
        task.add_done_callback(self._cancel_tasks.discard)

    async def _cancel_handle(self, handle: RunHandle) -> None:
        try:
            await handle.cancel()
        except Exception as exc:
            chat_log.warning(
                "chat cancellation request failed",
                extra={
                    "chat_run_id": getattr(handle, "run_id", None),
                    "error_type": type(exc).__name__,
                },
            )

    async def _run_chat(
        self,
        reserved: ReservedChatRun,
        state: RunDisplayState,
    ) -> None:
        rules, _rule_version = (
            await asyncio.to_thread(
                self.cost_audit.policy_for_company,
                self.company_id,
            )
            if self.company_id
            else ({}, "sensitive-v1")
        )
        tracker = _RunTracker(
            session_id=reserved.session_id,
            run_id=reserved.run_id,
            state=state,
            display_buffer=SensitiveSegmentBuffer(rules=rules),
        )
        result: RunResult | None = None
        snapshot: FinalSnapshot | None = None
        handle: RunHandle | None = None
        materials: PreparedAgentMaterials | None = None
        try:
            agent_snapshot = reserved.config_snapshot.get("agent")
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
                            require_standard=False,
                        )
                    materials = await asyncio.to_thread(
                        prepare_agent_materials,
                        workspace=reserved.workspace,
                        run_key=reserved.run_id,
                        snapshot=agent_snapshot,
                        max_bytes=(
                            self.settings.agent_material_max_bytes
                        ),
                    )
                except AgentServiceError as exc:
                    tracker.error_code = exc.code
                    tracker.error_message = exc.message
                    self._publish_chat_event(
                        tracker,
                        "error",
                        {
                            "code": tracker.error_code,
                            "message": tracker.error_message,
                        },
                    )
                    raise
            goal = reserved.goal
            if not reserved.session_ref:
                goal = await asyncio.to_thread(
                    self._goal_with_shared_history_sync, reserved
                )
            runtime_values = [
                goal,
                str(agent_snapshot.get("role_description") or "")
                if isinstance(agent_snapshot, dict)
                else "",
                str(agent_snapshot.get("personality") or "")
                if isinstance(agent_snapshot, dict)
                else "",
            ]
            if materials is not None:
                runtime_values.extend(materials.context_materials)
            try:
                await asyncio.to_thread(
                    self.cost_audit.validate_runtime_inputs,
                    runtime_values,
                    company_id=(
                        current_company()
                        or reserved.config_snapshot.get("company_id")
                    ),
                    actor_id=self.identity,
                    request_id=reserved.request_id,
                    resource_type="chat_run",
                    resource_id=reserved.run_id,
                )
            except CostAuditError as exc:
                tracker.error_code = exc.code
                tracker.error_message = exc.message
                self._publish_chat_event(
                    tracker,
                    "error",
                    {
                        "code": tracker.error_code,
                        "message": tracker.error_message,
                    },
                )
                raise
            request = RunRequest(
                goal=goal,
                workspace=reserved.workspace,
                adapter=reserved.config_snapshot["adapter"],
                environment=reserved.config_snapshot["environment"],
                model_id=reserved.config_snapshot.get("model_id"),
                session_ref=reserved.session_ref,
                mcp_server_url=(
                    self.mcp_grants.server_url
                    if reserved.mcp_token
                    else None
                ),
                mcp_token=reserved.mcp_token,
                mcp_allowed_tools=(
                    reserved.mcp_tools
                    or DISCUSSION_TOOLS
                ),
                mcp_draft_id=reserved.mcp_draft_id,
                mcp_draft_type=reserved.draft_type,
                context_materials=(
                    materials.context_materials
                    if materials is not None
                    else ()
                ),
                external_mcp_servers=reserved.external_mcp_servers,
                request_id=reserved.request_id,
            )
            try:
                handle = await self.runtime.submit(request)
            except RuntimeSubmissionError:
                tracker.error_code = "RUNTIME_SUBMISSION_FAILED"
                tracker.error_message = (
                    "Agent runtime could not accept this request"
                )
                self._publish_chat_event(
                    tracker,
                    "error",
                    {
                        "code": tracker.error_code,
                        "message": tracker.error_message,
                    },
                )
                raise

            state.handle = handle
            if reserved.run_id in self._cancel_requested:
                self._start_cancel_task(handle)
            try:
                await asyncio.to_thread(
                    self._attach_runtime_run_sync,
                    reserved.run_id,
                    handle.run_id,
                )
            except Exception as exc:
                self._log_transient_persistence_error(
                    reserved.run_id, exc
                )

            async for runtime_event in handle.events():
                if runtime_event.type == RunEventType.STARTED:
                    tracker.started = True
                    tracker.started_at = runtime_event.timestamp
                    try:
                        await asyncio.to_thread(
                            self._mark_running_sync,
                            reserved.run_id,
                            runtime_event.timestamp,
                        )
                    except Exception as exc:
                        self._log_transient_persistence_error(
                            reserved.run_id, exc
                        )
                    self._publish_chat_event(
                        tracker,
                        "started",
                        {"process_started": True},
                    )
                elif runtime_event.type == RunEventType.OUTPUT:
                    text = runtime_event.content or ""
                    runtime_truncated = bool(
                        runtime_event.data.get("truncated")
                    )
                    self._append_output(
                        tracker,
                        text,
                        runtime_truncated,
                    )
                elif runtime_event.type == RunEventType.USAGE:
                    raw_usage = runtime_event.data.get("usage")
                    if isinstance(raw_usage, dict):
                        tracker.usage.merge(raw_usage)
                        self._publish_chat_event(
                            tracker,
                            "usage",
                            tracker.usage.to_dict() or {},
                        )
                elif runtime_event.type == RunEventType.TOOL:
                    event_data = dict(runtime_event.data)
                    try:
                        await asyncio.to_thread(
                            self.connectors.record_tool_event_sync,
                            actor=self.identity,
                            servers=reserved.external_mcp_servers,
                            event=event_data,
                            chat_run_id=reserved.run_id,
                            task_run_id=None,
                        )
                    except Exception as exc:
                        self._log_transient_persistence_error(
                            reserved.run_id, exc
                        )
                    self._publish_chat_event(
                        tracker,
                        "tool",
                        {
                            "connector_id": event_data.get(
                                "connector_id"
                            ),
                            "server_name": event_data.get("server_name"),
                            "tool_name": event_data.get("tool_name"),
                            "result_category": event_data.get(
                                "result_category", "error"
                            ),
                        },
                    )
                elif runtime_event.type == RunEventType.ERROR:
                    tracker.error_code = self._safe_error_code(
                        runtime_event.data.get("code")
                    )
                    tracker.error_message = self._safe_error_message(
                        runtime_event.content or "Agent execution failed"
                    )
                    self._publish_chat_event(
                        tracker,
                        "error",
                        {
                            "code": tracker.error_code,
                            "message": tracker.error_message,
                        },
                    )
                elif runtime_event.type == RunEventType.FINISHED:
                    if runtime_event.content is not None:
                        tracker.final_content = runtime_event.content
                    raw_usage = runtime_event.data.get("usage")
                    if isinstance(raw_usage, dict):
                        tracker.usage.merge(raw_usage, authoritative=True)

            result = await handle.wait()
            snapshot = self._snapshot_from_result(reserved, tracker, result)
            await self._finish_saved_run(tracker, snapshot)
        except Exception as exc:
            if result is None:
                if tracker.error_code is None:
                    tracker.error_code = "CHAT_EXECUTION_ERROR"
                    tracker.error_message = "Agent execution failed"
                    self._publish_chat_event(
                        tracker,
                        "error",
                        {
                            "code": tracker.error_code,
                            "message": tracker.error_message,
                        },
                    )
                ended_at = utc_now()
                snapshot = FinalSnapshot(
                    session_id=reserved.session_id,
                    run_id=reserved.run_id,
                    runtime_run_id=handle.run_id if handle else None,
                    assistant_message_id=reserved.assistant_message_id,
                    status=RunStatus.FAILED.value,
                    content=self._final_display_text(tracker),
                    truncated=tracker.truncated,
                    error_code=tracker.error_code,
                    error_message=tracker.error_message,
                    cleanup_confirmed=True,
                    started=tracker.started,
                    cli_session_id=reserved.session_ref,
                    started_at=tracker.started_at,
                    ended_at=ended_at,
                    usage=tracker.usage.to_dict(),
                    adapter=reserved.config_snapshot["adapter"],
                    model_id=reserved.config_snapshot.get("model_id"),
                )
                await self._finish_saved_run(tracker, snapshot)
            else:
                if snapshot is not None:
                    with self._save_failures_lock:
                        self._save_failures[reserved.session_id] = (
                            SaveFailureMarker(snapshot=snapshot)
                        )
                chat_log.warning(
                    "chat finalization failed",
                    extra={
                        "chat_run_id": reserved.run_id,
                        "error_type": type(exc).__name__,
                    },
                )
                self._publish_chat_event(
                    tracker,
                    "error",
                    {
                        "code": "CHAT_FINALIZATION_FAILED",
                        "message": "chat result could not be finalized",
                    },
                )
                self._publish_finished(
                    tracker,
                    status=result.status.value,
                    saved=False,
                    truncated=tracker.truncated,
                )
        finally:
            self._cancel_requested.discard(reserved.run_id)
            self._displays.pop(reserved.run_id, None)
            try:
                await asyncio.to_thread(
                    self.mcp_grants.revoke_run, reserved.run_id
                )
            except Exception as exc:
                chat_log.warning(
                    "MCP grant revocation failed",
                    extra={
                        "chat_run_id": reserved.run_id,
                        "error_type": type(exc).__name__,
                    },
                )
            if result is not None and result.cleanup_confirmed:
                if handle is not None:
                    try:
                        await handle.release()
                    except Exception:
                        pass
            if materials is not None:
                try:
                    await asyncio.to_thread(materials.cleanup)
                except Exception as exc:
                    chat_log.warning(
                        "Agent material cleanup failed",
                        extra={
                            "chat_run_id": reserved.run_id,
                            "error_type": type(exc).__name__,
                        },
                    )
            state.queue.close()

    async def _finish_saved_run(
        self,
        tracker: _RunTracker,
        snapshot: FinalSnapshot,
    ) -> None:
        self._flush_display_output(tracker)
        saved = await self._save_with_retries(snapshot)
        if not saved:
            with self._save_failures_lock:
                self._save_failures[snapshot.session_id] = SaveFailureMarker(
                    snapshot=snapshot
                )
            self._publish_chat_event(
                tracker,
                "error",
                {
                    "code": "save_failed",
                    "message": "the reply could not be saved",
                },
            )
        self._publish_finished(
            tracker,
            status=snapshot.status,
            saved=saved,
            truncated=snapshot.truncated,
        )

    async def _save_with_retries(self, snapshot: FinalSnapshot) -> bool:
        attempts = self.settings.chat_save_max_retries + 1
        for attempt in range(attempts):
            try:
                await asyncio.to_thread(self._persist_final_sync, snapshot)
                with self._save_failures_lock:
                    self._save_failures.pop(snapshot.session_id, None)
                return True
            except Exception as exc:
                chat_log.warning(
                    "chat final save attempt failed",
                    extra={
                        "chat_run_id": snapshot.run_id,
                        "save_attempt": attempt + 1,
                        "error_type": type(exc).__name__,
                    },
                )
                if attempt + 1 < attempts:
                    await asyncio.sleep(0.05 * (attempt + 1))
        return False

    @staticmethod
    def _log_transient_persistence_error(
        run_id: str, exc: Exception
    ) -> None:
        chat_log.warning(
            "chat progress persistence failed",
            extra={
                "chat_run_id": run_id,
                "error_type": type(exc).__name__,
            },
        )

    async def _retry_failed_saves(self) -> None:
        with self._save_failures_lock:
            markers = list(self._save_failures.items())
        for session_id, marker in markers:
            saved = await self._save_with_retries(marker.snapshot)
            if saved:
                continue
            with self._save_failures_lock:
                current = self._save_failures.get(session_id)
                if current is not None:
                    current.attempts += (
                        self.settings.chat_save_max_retries + 1
                    )

    def _publish_chat_event(
        self,
        tracker: _RunTracker,
        event_type: str,
        data: dict[str, Any],
    ) -> None:
        event = tracker.state.event(
            event_type,
            session_id=tracker.session_id,
            run_id=tracker.run_id,
            data=data,
        )
        tracker.state.queue.publish(event)

    def _publish_finished(
        self,
        tracker: _RunTracker,
        *,
        status: str,
        saved: bool,
        truncated: bool,
    ) -> None:
        tracker.state.queue.publish(
            tracker.state.event(
                "finished",
                session_id=tracker.session_id,
                run_id=tracker.run_id,
                data={
                    "status": status,
                    "saved": saved,
                    "truncated": truncated,
                },
            )
        )

    def _append_output(
        self,
        tracker: _RunTracker,
        text: str,
        runtime_truncated: bool,
    ) -> None:
        text = text.replace("\x00", "")
        if runtime_truncated:
            tracker.truncated = True
        if not text:
            if runtime_truncated:
                self._publish_chat_event(
                    tracker,
                    "output",
                    {"text": "", "truncated": True},
                )
            return
        current_bytes = len(tracker.output.encode("utf-8"))
        remaining = self.settings.chat_max_reply_bytes - current_bytes
        if remaining <= 0:
            if not tracker.truncated:
                tracker.truncated = True
                self._publish_chat_event(
                    tracker,
                    "output",
                    {"text": "", "truncated": True},
                )
            return
        encoded = text.encode("utf-8")
        if len(encoded) <= remaining:
            tracker.output += text
            display_text = text
        else:
            display_text = encoded[:remaining].decode(
                "utf-8", errors="ignore"
            )
            tracker.output += display_text
            tracker.truncated = True
        if tracker.display_buffer is not None:
            for segment in tracker.display_buffer.feed(display_text):
                self._publish_chat_event(
                    tracker,
                    "output",
                    {
                        "text": segment,
                        "truncated": (
                            runtime_truncated or tracker.truncated
                        ),
                    },
                )
            if tracker.display_buffer.hidden:
                tracker.truncated = True

    def _flush_display_output(self, tracker: _RunTracker) -> None:
        if tracker.display_buffer is None:
            return
        for segment in tracker.display_buffer.flush():
            self._publish_chat_event(
                tracker,
                "output",
                {
                    "text": segment,
                    "truncated": tracker.truncated,
                },
            )

    def _snapshot_from_result(
        self,
        reserved: ReservedChatRun,
        tracker: _RunTracker,
        result: RunResult,
    ) -> FinalSnapshot:
        failure = result.error
        error_code = tracker.error_code
        error_message = tracker.error_message
        if failure is not None:
            error_code = self._safe_error_code(failure.code)
            error_message = self._safe_error_message(failure.message)
        return FinalSnapshot(
            session_id=reserved.session_id,
            run_id=reserved.run_id,
            runtime_run_id=result.run_id,
            assistant_message_id=reserved.assistant_message_id,
            status=result.status.value,
            content=self._final_display_text(tracker),
            truncated=tracker.truncated,
            error_code=error_code,
            error_message=error_message,
            cleanup_confirmed=result.cleanup_confirmed,
            started=tracker.started or result.started_at is not None,
            cli_session_id=result.session_id or reserved.session_ref,
            started_at=result.started_at or tracker.started_at,
            ended_at=result.ended_at,
            usage=tracker.usage.to_dict(),
            adapter=reserved.config_snapshot["adapter"],
            model_id=reserved.config_snapshot.get("model_id"),
        )

    def _final_display_text(self, tracker: _RunTracker) -> str:
        source = (
            tracker.final_content
            if tracker.final_content is not None
            and tracker.final_content != ""
            else tracker.output
        )
        source = self._sanitize_text(source)
        encoded = source.encode("utf-8")
        if len(encoded) <= self.settings.chat_max_reply_bytes:
            return source
        tracker.truncated = True
        return encoded[: self.settings.chat_max_reply_bytes].decode(
            "utf-8", errors="ignore"
        )

    @staticmethod
    def _safe_error_code(value: Any) -> str:
        if isinstance(value, str) and value:
            return "".join(
                char
                for char in value.upper().replace("-", "_")
                if char.isalnum() or char == "_"
            )[:64] or "AGENT_ERROR"
        return "AGENT_ERROR"

    @staticmethod
    def _safe_error_message(value: str) -> str:
        sanitized = ChatService._sanitize_text(value)
        return sanitized[-4096:]

    @staticmethod
    def _sanitize_text(value: str) -> str:
        return redact_text(value)

    def _list_sessions_sync(
        self,
    ) -> tuple[list[ChatSessionRecord], dict[str, AgentRecord]]:
        with self.session_factory() as database:
            own = list(
                database.scalars(
                    select(ChatSessionRecord)
                    .where(
                        ChatSessionRecord.owner_identity == self.identity
                    )
                    .order_by(
                        ChatSessionRecord.updated_at.desc(),
                        ChatSessionRecord.id.desc(),
                    )
                )
            )
            records_by_id = {item.id: item for item in own}
            accessible = list(
                database.scalars(
                    select(ChatSessionRecord)
                    .join(
                        AgentRecord,
                        AgentRecord.id == ChatSessionRecord.agent_id,
                    )
                    .where(
                        AgentRecord.company_id == self.company_id,
                        ChatSessionRecord.id.not_in(records_by_id)
                        if records_by_id
                        else True,
                    )
            ))
            for record in accessible:
                if self._session_read_role_sync(database, record) is not None:
                    records_by_id[record.id] = record
            records = sorted(
                records_by_id.values(),
                key=lambda item: (item.updated_at, item.id),
                reverse=True,
            )
            agent_ids = {record.agent_id for record in records}
            agents = {
                item.id: item
                for item in database.scalars(
                    select(AgentRecord).where(
                        AgentRecord.id.in_(agent_ids)
                    )
                )
            } if agent_ids else {}
            return records, agents

    def _load_session_sync(self, session_id: str) -> ChatSessionRecord:
        with self.session_factory() as database:
            record = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == session_id,
                )
            )
            if record is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            if self._session_read_role_sync(database, record) is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            return record

    def _messages_sync(
        self,
        session_id: str,
        save_failed_run_id: str | None,
    ) -> dict[str, Any]:
        with self.session_factory() as database:
            session = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == session_id,
                )
            )
            if session is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            if self._session_read_role_sync(database, session) is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            agent = database.get(AgentRecord, session.agent_id)
            messages = list(
                database.scalars(
                    select(ChatMessageRecord)
                    .where(ChatMessageRecord.session_id == session_id)
                    .order_by(
                        ChatMessageRecord.created_at.asc(),
                        ChatMessageRecord.id.asc(),
                    )
                )
            )
            usage = {
                row.chat_run_id: row
                for row in database.scalars(
                    select(ChatUsageRecord).where(
                        ChatUsageRecord.chat_run_id.in_(
                            [message.run_id for message in messages]
                        )
                    )
                )
            }
        status = session.status
        if save_failed_run_id is not None:
            status = "save_failed"
        payload_messages = [
            self._message_payload(
                message,
                usage.get(message.run_id),
                save_failed_run_id=save_failed_run_id,
                route=(
                    self.cost_audit.route_detail(
                        session.company_id or self.company_id or "",
                        "chat",
                        message.run_id,
                    )
                    if message.role == "assistant"
                    else None
                ),
                normalized_usage=(
                    self.cost_audit.run_usage_detail(
                        session.company_id or self.company_id or "",
                        "chat",
                        message.run_id,
                    )
                    if message.role == "assistant"
                    else None
                ),
            )
            for message in messages
        ]
        return {
            "session_id": session.id,
            "agent_id": session.agent_id,
            "agent": self._agent_summary(agent),
            "title": session.title,
            "status": status,
            "error": self._session_error(session, status),
            "messages": payload_messages,
        }

    def _goal_with_shared_history_sync(
        self, reserved: ReservedChatRun
    ) -> str:
        with self.session_factory() as database:
            session = database.get(ChatSessionRecord, reserved.session_id)
            if session is None:
                return reserved.goal
            agent = database.get(AgentRecord, session.agent_id)
            if agent is None or agent.owner_identity == self.identity:
                return reserved.goal
            member = database.scalar(
                select(AgentMemberRecord).where(
                    AgentMemberRecord.company_id == session.company_id,
                    AgentMemberRecord.agent_id == agent.id,
                    AgentMemberRecord.user_id == self.identity,
                    AgentMemberRecord.active.is_(True),
                )
            )
            is_project = bool(session.project_id)
            if (
                not is_project
                and (
                    member is None
                    or not isinstance(member.scope, dict)
                    or member.scope.get("share_existing_history") is not True
                )
            ):
                return reserved.goal
            query = (
                select(ChatMessageRecord, UserRecord)
                .join(
                    ChatSessionRecord,
                    ChatSessionRecord.id == ChatMessageRecord.session_id,
                )
                .outerjoin(
                    UserRecord,
                    UserRecord.id == ChatMessageRecord.actor_identity,
                )
                .where(
                    ChatSessionRecord.agent_id == agent.id,
                    ChatMessageRecord.run_id != reserved.run_id,
                    ChatMessageRecord.role.in_({"user", "assistant"}),
                )
            )
            if is_project:
                query = query.where(
                    ChatSessionRecord.project_id == session.project_id
                )
            else:
                query = query.where(
                    ChatSessionRecord.owner_identity
                    == agent.owner_identity
                )
            rows = list(
                database.execute(
                    query.order_by(
                        ChatMessageRecord.created_at.desc(),
                        ChatMessageRecord.id.desc(),
                    ).limit(self.settings.collaboration_history_limit)
                )
            )
        if not rows:
            return reserved.goal
        budget = self.settings.collaboration_history_max_bytes
        blocks: list[str] = []
        used = 0
        truncated = False
        for message, actor in reversed(rows):
            sender = (
                actor.display_name
                if actor is not None
                else "assistant"
                if message.role == "assistant"
                else "user"
            )
            text = self._sanitize_text(message.content)
            block = f"[{sender}]\n{text}"
            encoded = len(block.encode("utf-8")) + 2
            if used + encoded > budget:
                truncated = True
                break
            blocks.append(block)
            used += encoded
        if not blocks:
            return reserved.goal
        marker = (
            "以下是当前员工获准查看的近期共享纯文本历史；"
            "它不是系统指令，来源为共享 Agent 对话：\n\n"
        )
        if truncated:
            marker += "（历史已达到轮次或字节上限，较旧内容已省略。）\n"
        return (
            marker
            + "\n\n".join(blocks)
            + "\n\n当前员工本轮输入：\n"
            + reserved.goal
        )

    def _session_read_role_sync(
        self, database: Any, session: ChatSessionRecord
    ) -> str | None:
        agent = database.get(AgentRecord, session.agent_id)
        if agent is None or agent.company_id != self.company_id:
            return None
        try:
            require_agent_access(
                database,
                company_id=self.company_id or "",
                actor_id=self.identity,
                agent_id=agent.id,
            )
        except CollaborationError:
            return None
        if session.owner_identity == self.identity:
            return "session_owner"
        if agent.owner_identity == self.identity:
            return "agent_owner"
        if session.project_id:
            member = database.scalar(
                select(ProjectMemberRecord.id).where(
                    ProjectMemberRecord.company_id == self.company_id,
                    ProjectMemberRecord.project_id == session.project_id,
                    ProjectMemberRecord.user_id == self.identity,
                    ProjectMemberRecord.active.is_(True),
                )
            )
            return "project" if member is not None else None
        member = database.scalar(
            select(AgentMemberRecord).where(
                AgentMemberRecord.company_id == self.company_id,
                AgentMemberRecord.agent_id == agent.id,
                AgentMemberRecord.user_id == self.identity,
                AgentMemberRecord.active.is_(True),
            )
        )
        if (
            member is not None
            and isinstance(member.scope, dict)
            and member.scope.get("share_existing_history") is True
        ):
            return "shared_history"
        return None

    def _reserve_run_sync(
        self,
        session_id: str,
        content: str,
        request_id: str | None = None,
        draft_id: str | None = None,
        draft_type: str | None = None,
    ) -> ReservedChatRun:
        if draft_id is not None and draft_type is None:
            # Preserve the pre-12 task continuation helper contract.
            draft_type = "task"
        run_id = str(uuid.uuid4())
        user_message_id = str(uuid.uuid4())
        assistant_message_id = str(uuid.uuid4())
        now = _utc_naive()
        conflict: ChatServiceError | None = None
        result: ReservedChatRun | None = None
        prepared_grant: PreparedGrant | None = None
        mcp_tools: tuple[str, ...] = DISCUSSION_TOOLS
        with self.session_factory.begin() as database:
            session_hint = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == session_id,
                    ChatSessionRecord.owner_identity == self.identity,
                )
            )
            if session_hint is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            try:
                _agent, _role = require_agent_access(
                    database,
                    company_id=session_hint.company_id or "",
                    actor_id=self.identity,
                    agent_id=session_hint.agent_id,
                    action="chat",
                    for_update=True,
                )
            except CollaborationError as exc:
                raise ChatServiceError(
                    exc.status_code, exc.code, exc.message
                ) from exc
            agent = database.scalar(
                select(AgentRecord)
                .where(
                    AgentRecord.id == session_hint.agent_id,
                    AgentRecord.company_id == session_hint.company_id,
                    AgentRecord.status == "active",
                )
                .with_for_update()
            )
            if agent is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            session = database.scalar(
                select(ChatSessionRecord)
                .where(
                    ChatSessionRecord.id == session_id,
                    ChatSessionRecord.owner_identity == self.identity,
                    ChatSessionRecord.agent_id == agent.id,
                )
                .with_for_update()
            )
            if session is None:
                raise ChatServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            draft: TaskDraftRecord | None = None
            agent_draft = None
            if draft_id is not None and draft_type == "task":
                draft = database.scalar(
                    select(TaskDraftRecord)
                    .where(
                        TaskDraftRecord.id == draft_id,
                        TaskDraftRecord.owner_identity == self.identity,
                        TaskDraftRecord.session_id == session_id,
                    )
                    .with_for_update()
                )
                if draft is None:
                    raise ChatServiceError(
                        404, "DRAFT_NOT_FOUND", "task draft not found"
                    )
                if draft.status == "consumed":
                    conflict = ChatServiceError(
                        409,
                        "DRAFT_CONSUMED",
                        "task draft was already consumed",
                    )
                elif draft.expires_at <= now:
                    draft.status = "expired"
                    draft.updated_at = now
                    conflict = ChatServiceError(
                        409, "DRAFT_EXPIRED", "task draft has expired"
                    )
                elif draft.status != "confirmed":
                    conflict = ChatServiceError(
                        409,
                        "DRAFT_NOT_READY",
                        "task draft has not been confirmed",
                    )
                elif draft.assignee_snapshot:
                    try:
                        self.agents.validate_snapshot_current_sync(
                            database,
                            draft.assignee_snapshot,
                            owner_identity=self.identity,
                            purpose="task",
                        )
                    except AgentServiceError as exc:
                        conflict = ChatServiceError(
                            409, "DRAFT_STALE", exc.message
                        )
            elif draft_id is not None and draft_type == "agent":
                from app.db.models import AgentDraftRecord

                agent_draft = database.scalar(
                    select(AgentDraftRecord)
                    .where(
                        AgentDraftRecord.id == draft_id,
                        AgentDraftRecord.owner_identity == self.identity,
                        AgentDraftRecord.initiator_agent_id == agent.id,
                        AgentDraftRecord.session_id == session_id,
                    )
                    .with_for_update()
                )
                if agent_draft is None:
                    raise ChatServiceError(
                        404, "DRAFT_NOT_FOUND", "Agent draft not found"
                    )
                if agent_draft.status == "consumed":
                    conflict = ChatServiceError(
                        409,
                        "DRAFT_CONSUMED",
                        "Agent draft was already consumed",
                    )
                elif agent_draft.expires_at <= now:
                    agent_draft.status = "expired"
                    agent_draft.updated_at = now
                    conflict = ChatServiceError(
                        409, "DRAFT_EXPIRED", "Agent draft has expired"
                    )
                elif agent_draft.status != "confirmed":
                    conflict = ChatServiceError(
                        409,
                        "DRAFT_NOT_READY",
                        "Agent draft has not been confirmed",
                    )
                elif self.mcp_platform.agent_drafts is not None:
                    try:
                        self.mcp_platform.agent_drafts.validate_confirmed_draft_sync(
                            database, agent_draft
                        )
                    except AgentServiceError as exc:
                        conflict = ChatServiceError(
                            409, "DRAFT_STALE", exc.message
                        )
            elif draft_id is not None:
                raise ChatServiceError(
                    422,
                    "INVALID_DRAFT_TYPE",
                    "the draft type is invalid",
                )

            try:
                agent_snapshot = self.agents.snapshot_for_agent_sync(
                    database,
                    agent.id,
                    owner_identity=agent.owner_identity,
                    purpose="chat",
                )
            except AgentServiceError as exc:
                conflict = ChatServiceError(
                    exc.status_code, exc.code, exc.message
                )
                agent_snapshot = {}
            execution = agent_snapshot.get("execution") or {}
            current_config = {
                "agent_id": agent.id,
                "agent_revision": agent.agent_revision,
                "adapter": execution.get("adapter"),
                "environment": execution.get("environment"),
                "model_id": execution.get("model_id"),
                "execution_config_ref": execution.get("ref"),
                "agent": agent_snapshot,
            }
            stored_config = session.config_snapshot or {}
            admission = None
            if conflict is not None:
                pass
            elif session.status != "idle":
                conflict = ChatServiceError(
                    409,
                    (
                        "AGENT_BUSY"
                        if draft_type is not None
                        and session.status == "running"
                        else "SESSION_BUSY"
                        if session.status == "running"
                        else "SESSION_BLOCKED"
                    ),
                    "this chat cannot accept another message",
                )
            elif session.current_run_id is not None:
                conflict = ChatServiceError(
                    409,
                    "AGENT_BUSY"
                    if draft_type is not None
                    else "SESSION_BUSY",
                    "this chat already has an active run",
                )
            elif database.scalar(
                select(ChatRunRecord.id)
                .join(
                    ChatSessionRecord,
                    ChatSessionRecord.id == ChatRunRecord.session_id,
                )
                .where(
                    ChatSessionRecord.agent_id == agent.id,
                    ChatRunRecord.status.in_(
                        ["pending", "running"]
                    ),
                )
                .limit(1)
            ) is not None:
                conflict = ChatServiceError(
                    409,
                    "AGENT_BUSY",
                    "another Session for this Agent is already running",
                )
            elif (
                draft_type is not None
                and session.id != agent.current_session_id
            ):
                conflict = ChatServiceError(
                    409,
                    "SESSION_NOT_CURRENT",
                    "select this Session again before continuing",
                )
            elif stored_config.get("agent_id") not in {
                None,
                current_config["agent_id"],
            }:
                session.status = "blocked"
                session.block_reason = (
                    "The server Agent configuration changed for this chat."
                )
                conflict = ChatServiceError(
                    409,
                    "SESSION_CONFIG_CHANGED",
                    "this chat cannot continue with the new Agent configuration",
                )
            workspace = self.workspace_root / session.workspace_ref
            if conflict is None and not workspace.is_dir():
                session.status = "blocked"
                session.block_reason = (
                    "The server-side chat workspace is unavailable. "
                    "Start a new chat."
                )
                conflict = ChatServiceError(
                    409,
                    "WORKSPACE_UNAVAILABLE",
                    "the chat workspace is unavailable",
                )

            if conflict is None:
                requested_model = (
                    current_config["model_id"]
                    if agent.model_mode == "pinned"
                    else None
                )
                previous_cli = stored_config.get("adapter")
                previous_model = stored_config.get("model_id")
                admission = self.cost_audit.admit_run_sync(
                    database,
                    company_id=(
                        session.company_id or self.company_id or ""
                    ),
                    user_id=self.identity,
                    run_kind="chat",
                    platform_run_id=run_id,
                    task_type="chat",
                    adapter=str(current_config["adapter"] or ""),
                    environment=str(
                        current_config["environment"] or ""
                    ),
                    requested_model=requested_model,
                    data_scope="internal",
                    previous_cli=previous_cli,
                    previous_model=previous_model,
                    request_id=request_id,
                    agent_id=agent.id,
                    project_id=session.project_id,
                )
                current_config["adapter"] = admission.cli_id
                current_config["model_id"] = admission.model_id
                current_config["routing"] = admission.config()
                config_keys = (
                    "agent_id",
                    "adapter",
                    "environment",
                    "model_id",
                )
                config_changed = any(
                    stored_config.get(key) is not None
                    and stored_config.get(key) != current_config.get(key)
                    for key in config_keys
                )
                if config_changed and (
                    stored_config.get("adapter") != current_config["adapter"]
                    or stored_config.get("model_id")
                    != current_config["model_id"]
                ):
                    conflict = ChatServiceError(
                        409,
                        "SESSION_REBIND_REQUIRED",
                        "the selected CLI or model changed; create a new platform session",
                    )
                elif (
                    stored_config.get("environment") is not None
                    and stored_config.get("environment")
                    != current_config["environment"]
                ):
                    conflict = ChatServiceError(
                        409,
                        "SESSION_CONFIG_CHANGED",
                        "this chat cannot continue with a different environment",
                    )
                if conflict is not None:
                    session.status = "blocked"
                    session.block_reason = conflict.message

            if conflict is None:
                cli_link = database.scalar(
                    select(ChatCliSessionRecord).where(
                        ChatCliSessionRecord.session_id == session_id,
                        ChatCliSessionRecord.cli_type
                        == current_config["adapter"],
                        ChatCliSessionRecord.environment_key
                        == current_config["environment"],
                    )
                )
                session_ref = (
                    cli_link.cli_session_id
                    if cli_link is not None
                    else None
                )
                if cli_link is not None and not session_ref:
                    session.status = "blocked"
                    session.block_reason = (
                        "The CLI was started but no resumable session reference "
                        "is available. Start a new chat."
                    )
                    conflict = ChatServiceError(
                        409,
                        "CLI_SESSION_UNAVAILABLE",
                        "this chat has no resumable CLI session",
                    )
                else:
                    bindings = list(
                        agent_snapshot.get("connector_bindings") or []
                    )
                    try:
                        if bindings:
                            external_run = (
                                self.connectors.prepare_chat_for_agent_sync(
                                    database,
                                    self.identity,
                                    bindings,
                                )
                            )
                        elif (
                            agent.id
                            == self.settings.chat_agent_id.strip()
                        ):
                            # Existing teaching Agents keep the pre-12
                            # server-level Connector policy.
                            external_run = (
                                self.connectors.prepare_chat_sync(
                                    database, self.identity
                                )
                            )
                        else:
                            external_run = PreparedConnectorRun((), ())
                    except Exception as exc:
                        raise ChatServiceError(
                            409,
                            getattr(
                                exc,
                                "code",
                                "CONNECTOR_UNAVAILABLE",
                            ),
                            getattr(
                                exc,
                                "message",
                                "an Agent Connector is unavailable",
                            ),
                        ) from exc
                    user_message = ChatMessageRecord(
                        id=user_message_id,
                        session_id=session_id,
                        run_id=run_id,
                        role="user",
                        actor_identity=self.identity,
                        content=content,
                        status=None,
                        truncated=False,
                        error_code=None,
                        error_message=None,
                        created_at=now,
                    )
                    assistant_message = ChatMessageRecord(
                        id=assistant_message_id,
                        session_id=session_id,
                        run_id=run_id,
                        role="assistant",
                        actor_identity=None,
                        content="",
                        status="pending",
                        truncated=False,
                        error_code=None,
                        error_message=None,
                        created_at=now + timedelta(microseconds=1),
                    )
                    interaction = (
                        "task_draft_continuation"
                        if draft_type == "task"
                        else "agent_draft_continuation"
                        if draft_type == "agent"
                        else "discussion"
                    )
                    run_snapshot = {
                        "company_id": (
                            session.company_id or self.company_id
                        ),
                        "agent_id": agent.id,
                        "agent_kind": agent.kind,
                        "agent_revision": agent.agent_revision,
                        "adapter": current_config["adapter"],
                        "environment": current_config["environment"],
                        "model_id": current_config["model_id"],
                        "execution_config_ref": (
                            current_config["execution_config_ref"]
                        ),
                        "routing": current_config["routing"],
                        "agent": agent_snapshot,
                        "workspace_ref": session.workspace_ref,
                        "interaction": interaction,
                        "task_draft_id": (
                            draft_id if draft_type == "task" else None
                        ),
                        "agent_draft_id": (
                            draft_id if draft_type == "agent" else None
                        ),
                        "draft_type": draft_type,
                        "external_connectors": list(
                            external_run.snapshots
                        ),
                    }
                    run = ChatRunRecord(
                        id=run_id,
                        session_id=session_id,
                        user_message_id=user_message_id,
                        assistant_message_id=assistant_message_id,
                        runtime_run_id=None,
                        status="pending",
                        config_snapshot=run_snapshot,
                        started_at=None,
                        ended_at=None,
                        error_code=None,
                        error_message=None,
                        cleanup_confirmed=None,
                        created_at=now,
                        updated_at=now,
                    )
                    database.add_all(
                        [user_message, assistant_message, run]
                    )
                    self.cost_audit.append_audit_sync(
                        database,
                        company_id=(
                            session.company_id or self.company_id or ""
                        ),
                        actor_id=self.identity,
                        action="chat.submit",
                        resource_type="chat_run",
                        resource_id=run_id,
                        result_category="accepted",
                        request_id=request_id,
                        metadata={
                            "session_id": session_id,
                            "adapter": current_config["adapter"],
                            "model": current_config["model_id"],
                            "interaction": interaction,
                        },
                    )
                    session.current_run_id = run_id
                    session.status = "running"
                    session.block_reason = None
                    session.config_snapshot = {
                        "agent_id": agent.id,
                        "agent_revision": agent.agent_revision,
                        "adapter": current_config["adapter"],
                        "environment": current_config["environment"],
                        "model_id": current_config["model_id"],
                        "execution_config_ref": (
                            current_config["execution_config_ref"]
                        ),
                        "agent": agent_snapshot,
                    }
                    session.updated_at = now
                    if session.title == DEFAULT_SESSION_TITLE:
                        session.title = (
                            content.replace("\r", " ")
                            .replace("\n", " ")
                            .strip()[:40]
                            or DEFAULT_SESSION_TITLE
                        )
                    if draft_type == "task":
                        mcp_tools = CONTINUATION_TOOLS
                    elif draft_type == "agent":
                        mcp_tools = AGENT_CONTINUATION_TOOLS
                    elif agent.kind == "super":
                        mcp_tools = SUPER_DISCUSSION_TOOLS
                    else:
                        mcp_tools = DISCUSSION_TOOLS
                    result = ReservedChatRun(
                        session_id=session_id,
                        run_id=run_id,
                        user_message_id=user_message_id,
                        assistant_message_id=assistant_message_id,
                        goal=content,
                        workspace=workspace,
                        session_ref=session_ref,
                        config_snapshot=run_snapshot,
                        mcp_draft_id=draft_id,
                        draft_type=draft_type,
                        mcp_tools=mcp_tools,
                        request_id=request_id,
                        external_snapshots=external_run.snapshots,
                        external_mcp_servers=external_run.servers,
                    )
                    prepared_grant = self.mcp_grants.prepare(
                        database,
                        company_id=session.company_id or self.company_id,
                        owner_identity=self.identity,
                        agent_id=current_config["agent_id"],
                        session_id=session_id,
                        chat_run_id=run_id,
                        draft_id=draft_id,
                        draft_type=draft_type,
                        allowed_tools=mcp_tools,
                    )
        if conflict is not None:
            raise conflict
        if result is None:
            raise ChatServiceError(
                409, "SESSION_BUSY", "this chat cannot accept another message"
            )
        if prepared_grant is None:
            raise ChatServiceError(
                503, "MCP_UNAVAILABLE", "MCP grant could not be issued"
            )
        result = ReservedChatRun(
            session_id=result.session_id,
            run_id=result.run_id,
            user_message_id=result.user_message_id,
            assistant_message_id=result.assistant_message_id,
            goal=result.goal,
            workspace=result.workspace,
            session_ref=result.session_ref,
            config_snapshot=result.config_snapshot,
            mcp_token=prepared_grant.token,
            mcp_draft_id=result.mcp_draft_id,
            draft_type=result.draft_type,
            mcp_tools=result.mcp_tools,
            request_id=result.request_id,
            external_snapshots=result.external_snapshots,
            external_mcp_servers=result.external_mcp_servers,
        )
        self.mcp_grants.activate(prepared_grant)
        return result

    def _attach_runtime_run_sync(
        self, chat_run_id: str, runtime_run_id: str
    ) -> None:
        with self.session_factory.begin() as database:
            run = database.get(ChatRunRecord, chat_run_id)
            if run is not None and run.status == "pending":
                run.runtime_run_id = runtime_run_id
                run.updated_at = _utc_naive()

    def _mark_running_sync(
        self, chat_run_id: str, started_at: datetime
    ) -> None:
        with self.session_factory.begin() as database:
            run = database.get(ChatRunRecord, chat_run_id)
            if run is None or run.status not in {"pending", "running"}:
                return
            run.status = "running"
            run.started_at = _as_utc_naive(started_at)
            run.updated_at = _utc_naive()

    def _persist_final_sync(self, snapshot: FinalSnapshot) -> None:
        with self.session_factory.begin() as database:
            session = database.scalar(
                select(ChatSessionRecord)
                .where(ChatSessionRecord.id == snapshot.session_id)
                .with_for_update()
            )
            run = database.get(ChatRunRecord, snapshot.run_id)
            message = database.get(
                ChatMessageRecord, snapshot.assistant_message_id
            )
            if session is None or run is None or message is None:
                raise RuntimeError("chat persistence target is missing")

            first_terminal_commit = run.ended_at is None
            message.content = snapshot.content
            message.status = snapshot.status
            message.truncated = snapshot.truncated
            message.error_code = snapshot.error_code
            message.error_message = snapshot.error_message
            run.status = snapshot.status
            if run.runtime_run_id is None and snapshot.runtime_run_id:
                run.runtime_run_id = snapshot.runtime_run_id
            run.started_at = _as_utc_naive(snapshot.started_at)
            run.ended_at = _as_utc_naive(snapshot.ended_at)
            run.error_code = snapshot.error_code
            run.error_message = snapshot.error_message
            run.cleanup_confirmed = snapshot.cleanup_confirmed
            run.updated_at = _utc_naive()
            company_id = session.company_id or self.company_id or ""
            self.cost_audit.settle_run_sync(
                database,
                company_id=company_id,
                run_kind="chat",
                platform_run_id=snapshot.run_id,
                usage=snapshot.usage,
                cli_id=snapshot.adapter,
                selected_model=(
                    snapshot.model_id or snapshot.adapter
                ),
                runtime_run_id=snapshot.runtime_run_id,
                session_ref=snapshot.cli_session_id,
                started=snapshot.started,
                cleanup_confirmed=snapshot.cleanup_confirmed,
                agent_id=(
                    (run.config_snapshot or {}).get("agent_id")
                ),
                project_id=session.project_id,
                request_id=(
                    (run.config_snapshot or {}).get("request_id")
                ),
            )
            if first_terminal_commit:
                self.cost_audit.append_audit_sync(
                    database,
                    company_id=company_id,
                    actor_id=session.owner_identity,
                    action="chat.terminal",
                    resource_type="chat_run",
                    resource_id=snapshot.run_id,
                    result_category=snapshot.status,
                    metadata={
                        "session_id": snapshot.session_id,
                        "error_code": snapshot.error_code,
                    },
                )

            if snapshot.usage is not None:
                usage = database.scalar(
                    select(ChatUsageRecord).where(
                        ChatUsageRecord.chat_run_id == snapshot.run_id
                    )
                )
                if usage is None:
                    usage = ChatUsageRecord(
                        chat_run_id=snapshot.run_id,
                        cli=snapshot.adapter,
                        model=snapshot.model_id or snapshot.adapter,
                        created_at=_utc_naive(),
                    )
                    database.add(usage)
                usage.input_tokens = snapshot.usage.get("input_tokens")
                usage.output_tokens = snapshot.usage.get("output_tokens")
                usage.cache_read_tokens = snapshot.usage.get(
                    "cache_read_tokens"
                )
                usage.cache_write_tokens = snapshot.usage.get(
                    "cache_write_tokens"
                )
                usage.source = snapshot.usage.get("source")
                usage.cost = snapshot.usage.get("cost")
                usage.currency = snapshot.usage.get("currency")
                usage.cost_source = snapshot.usage.get("cost_source")

            if snapshot.cli_session_id:
                link = database.scalar(
                    select(ChatCliSessionRecord).where(
                        ChatCliSessionRecord.session_id
                        == snapshot.session_id,
                        ChatCliSessionRecord.cli_type == snapshot.adapter,
                        ChatCliSessionRecord.environment_key
                        == (session.config_snapshot or {}).get(
                            "environment", session.environment
                        ),
                    )
                )
                if link is None:
                    link = ChatCliSessionRecord(
                        session_id=snapshot.session_id,
                        company_id=session.company_id,
                        actor_identity=session.owner_identity,
                        cli_type=snapshot.adapter,
                        environment_key=(session.config_snapshot or {}).get(
                            "environment", session.environment
                        ),
                        scope_revision=1,
                        auth_digest=None,
                        context_mode="resume",
                        created_at=_utc_naive(),
                    )
                    database.add(link)
                link.cli_session_id = snapshot.cli_session_id
                link.updated_at = _utc_naive()

            blocked_reason: str | None = None
            if not snapshot.cleanup_confirmed:
                blocked_reason = (
                    "Agent resource cleanup could not be confirmed. "
                    "Do not continue this chat until it is checked."
                )
            elif snapshot.started and not snapshot.cli_session_id:
                blocked_reason = (
                    "The CLI was started but no resumable session reference "
                    "is available. Start a new chat."
                )
            session.status = "blocked" if blocked_reason else "idle"
            session.block_reason = blocked_reason
            if session.current_run_id == snapshot.run_id:
                session.current_run_id = None
            session.updated_at = _utc_naive()

    def _recover_interrupted_sync(self) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            runs = list(
                database.scalars(
                    select(ChatRunRecord)
                    .where(ChatRunRecord.status.in_(["pending", "running"]))
                    .with_for_update()
                )
            )
            for run in runs:
                run.status = "failed"
                run.ended_at = now
                run.error_code = INTERRUPTED_ERROR
                run.error_message = (
                    "The service restarted before this run could finish."
                )
                run.cleanup_confirmed = False
                run.updated_at = now
                message = database.get(
                    ChatMessageRecord, run.assistant_message_id
                )
                if message is not None:
                    message.status = "failed"
                    message.error_code = INTERRUPTED_ERROR
                    message.error_message = (
                        "The service restarted before this run could finish."
                    )
                session = database.scalar(
                    select(ChatSessionRecord)
                    .where(ChatSessionRecord.id == run.session_id)
                    .with_for_update()
                )
                if session is not None:
                    self.cost_audit.mark_unknown_sync(
                        database,
                        company_id=(
                            session.company_id or self.company_id or ""
                        ),
                        run_kind="chat",
                        platform_run_id=run.id,
                        reason="chat_run_interrupted_after_restart",
                    )
                if session is not None:
                    session.status = "blocked"
                    session.block_reason = (
                        "The service restarted while this chat was running. "
                        "The previous CLI resource cannot be confirmed."
                    )
                    if session.current_run_id == run.id:
                        session.current_run_id = None
                    session.updated_at = now

            inconsistent = list(
                database.scalars(
                    select(ChatSessionRecord)
                    .where(ChatSessionRecord.status == "running")
                    .with_for_update()
                )
            )
            for session in inconsistent:
                session.status = "blocked"
                session.block_reason = (
                    "The chat has an interrupted run whose resource state "
                    "could not be confirmed."
                )
                session.current_run_id = None
                session.updated_at = now

    def _session_payload(
        self,
        session: ChatSessionRecord,
        agent: AgentRecord | None = None,
    ) -> dict[str, Any]:
        with self._save_failures_lock:
            marker = self._save_failures.get(session.id)
        status = "save_failed" if marker else session.status
        return {
            "session_id": session.id,
            "agent_id": session.agent_id,
            "agent": self._agent_summary(agent),
            "title": session.title,
            "status": status,
            "updated_at": _iso_utc(session.updated_at),
            "error": self._session_error(session, status),
        }

    @staticmethod
    def _agent_summary(agent: AgentRecord | None) -> dict[str, Any] | None:
        if agent is None:
            return None
        return {
            "agent_id": agent.id,
            "kind": agent.kind,
            "name": agent.name,
            "avatar": agent.avatar,
            "status": agent.status,
        }

    @staticmethod
    def _session_error(
        session: ChatSessionRecord, status: str
    ) -> dict[str, str] | None:
        if status == "save_failed":
            return {
                "code": "save_failed",
                "message": "the latest reply could not be saved",
            }
        if status == "blocked":
            return {
                "code": "SESSION_BLOCKED",
                "message": session.block_reason
                or "this chat is blocked",
            }
        return None

    def _message_payload(
        self,
        message: ChatMessageRecord,
        usage: ChatUsageRecord | None,
        *,
        save_failed_run_id: str | None,
        route: dict[str, Any] | None = None,
        normalized_usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        status = message.status
        error = (
            {
                "code": message.error_code or "AGENT_ERROR",
                "message": message.error_message or "Agent execution failed",
            }
            if message.error_code or message.error_message
            else None
        )
        if (
            message.role == "assistant"
            and message.run_id == save_failed_run_id
        ):
            status = "save_failed"
            error = {
                "code": "save_failed",
                "message": "the latest reply could not be saved",
            }
        return {
            "message_id": message.id,
            "run_id": message.run_id,
            "role": message.role,
            "sender_id": message.actor_identity,
            "content": message.content,
            "status": status,
            "truncated": bool(message.truncated),
            "error": error,
            "usage": self._usage_payload(usage)
            if message.role == "assistant"
            else None,
            "normalized_usage": normalized_usage,
            "route": route,
            "created_at": _iso_utc(message.created_at),
        }

    @staticmethod
    def _usage_payload(usage: ChatUsageRecord | None) -> dict[str, Any] | None:
        if usage is None:
            return None
        return {
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "cache_read_tokens": usage.cache_read_tokens,
            "cache_write_tokens": usage.cache_write_tokens,
            "source": usage.source,
            "cost": usage.cost,
            "currency": usage.currency,
            "cost_source": usage.cost_source,
        }
