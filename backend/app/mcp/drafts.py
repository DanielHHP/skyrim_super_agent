from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.core.config import Settings
from app.db.models import TaskDraftRecord, TaskRecord
from app.mcp.grants import ActiveGrant
from app.tasks.errors import TaskServiceError
from app.tasks.service import TaskService


def _utc_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return normalized.isoformat().replace("+00:00", "Z")


class DraftServiceError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message


class TaskDraftService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: Any,
        task_service: TaskService,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.tasks = task_service
        if settings.task_draft_ttl_seconds <= 0:
            raise ValueError("TASK_DRAFT_TTL_SECONDS must be positive")

    async def prepare(
        self,
        grant: ActiveGrant,
        *,
        title: str,
        goal: str,
        acceptance_criteria: str,
        input_template_id: str | None,
    ) -> dict[str, Any]:
        prepared = await asyncio.to_thread(
            self.tasks.prepare_task_creation,
            title=title,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            input_template_id=input_template_id,
        )
        return await asyncio.to_thread(
            self._insert_sync, grant, prepared
        )

    async def create_task(
        self, grant: ActiveGrant, draft_id: str
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self._consume_sync, grant, draft_id
        )
        self.tasks.notify()
        return result

    async def list_for_session(
        self, owner_identity: str, session_id: str
    ) -> dict[str, Any]:
        rows = await asyncio.to_thread(
            self._list_for_session_sync, owner_identity, session_id
        )
        return {"drafts": rows}

    async def confirm(
        self, owner_identity: str, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._confirm_sync, owner_identity, session_id, draft_id
        )

    async def cancel(
        self, owner_identity: str, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._cancel_sync, owner_identity, session_id, draft_id
        )

    async def ready_for_continue(
        self, owner_identity: str, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._ready_for_continue_sync,
            owner_identity,
            session_id,
            draft_id,
        )

    def _insert_sync(
        self, grant: ActiveGrant, prepared: Any
    ) -> dict[str, Any]:
        now = _utc_naive()
        record = TaskDraftRecord(
            id=str(uuid.uuid4()),
            owner_identity=grant.owner_identity,
            agent_id=grant.agent_id,
            session_id=grant.session_id,
            source_chat_run_id=grant.chat_run_id,
            consuming_chat_run_id=None,
            title=prepared.title,
            goal=prepared.goal,
            acceptance_criteria=prepared.acceptance_criteria,
            input_template_id=(
                prepared.template.id if prepared.template else None
            ),
            status="pending",
            task_id=None,
            confirmed_by=None,
            confirmed_at=None,
            consumed_at=None,
            cancelled_at=None,
            expires_at=now
            + timedelta(seconds=self.settings.task_draft_ttl_seconds),
            created_at=now,
            updated_at=now,
        )
        with self.session_factory.begin() as database:
            database.add(record)
        return self._draft_payload(record)

    def _consume_sync(
        self, grant: ActiveGrant, draft_id: str
    ) -> dict[str, Any]:
        if not grant.draft_id or grant.draft_id != draft_id:
            raise DraftServiceError(
                403,
                "DRAFT_GRANT_MISMATCH",
                "this MCP grant is not bound to the requested task draft",
            )
        notify_after = False
        with self.session_factory.begin() as database:
            draft = database.scalar(
                select(TaskDraftRecord)
                .where(
                    TaskDraftRecord.id == draft_id,
                    TaskDraftRecord.owner_identity
                    == grant.owner_identity,
                    TaskDraftRecord.agent_id == grant.agent_id,
                    TaskDraftRecord.session_id == grant.session_id,
                )
                .with_for_update()
            )
            if draft is None:
                raise DraftServiceError(
                    404, "DRAFT_NOT_FOUND", "task draft not found"
                )
            if draft.status == "consumed":
                if draft.task_id:
                    try:
                        task = self.tasks._load_task_for_owner_sync(
                            draft.task_id, grant.owner_identity
                        )
                    except TaskServiceError as exc:
                        raise DraftServiceError(
                            exc.status_code, exc.code, exc.message
                        ) from exc
                    return {
                        "task_id": task["task_id"],
                        "title": task["title"],
                        "status": task["status"],
                        "draft_id": draft.id,
                        "idempotent": True,
                    }
                raise DraftServiceError(
                    409,
                    "DRAFT_CONSUMED",
                    "task draft was already consumed",
                )
            now = _utc_naive()
            if draft.expires_at <= now:
                draft.status = "expired"
                draft.updated_at = now
                raise DraftServiceError(
                    409, "DRAFT_EXPIRED", "task draft has expired"
                )
            if draft.status != "confirmed":
                raise DraftServiceError(
                    409,
                    "DRAFT_NOT_CONFIRMED",
                    "task draft must be confirmed by the user first",
                )
            try:
                task_id = self.tasks.create_queued_task_in_session(
                    database,
                    owner_identity=grant.owner_identity,
                    agent_id=grant.agent_id,
                    title=draft.title,
                    goal=draft.goal,
                    acceptance_criteria=draft.acceptance_criteria,
                    input_template_id=draft.input_template_id,
                    source_session_id=draft.session_id,
                    source_draft_id=draft.id,
                )
                database.flush()
                task_record = database.get(TaskRecord, task_id)
                if task_record is None:
                    raise TaskServiceError(
                        500, "TASK_CREATE_FAILED", "task was not created"
                    )
                task = self.tasks._task_summary(task_record)
            except TaskServiceError as exc:
                raise DraftServiceError(
                    exc.status_code, exc.code, exc.message
                ) from exc
            draft.status = "consumed"
            draft.task_id = task_id
            draft.consuming_chat_run_id = grant.chat_run_id
            draft.consumed_at = now
            draft.updated_at = now
            notify_after = True
        if notify_after:
            self.tasks.notify()
        return {
            "task_id": task["task_id"],
            "title": task["title"],
            "status": task["status"],
            "draft_id": draft_id,
            "idempotent": False,
        }

    def _list_for_session_sync(
        self, owner_identity: str, session_id: str
    ) -> list[dict[str, Any]]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            drafts = list(
                database.scalars(
                    select(TaskDraftRecord)
                    .where(
                        TaskDraftRecord.owner_identity == owner_identity,
                        TaskDraftRecord.session_id == session_id,
                    )
                    .order_by(
                        TaskDraftRecord.created_at.desc(),
                        TaskDraftRecord.id.desc(),
                    )
                    .with_for_update()
                )
            )
            for draft in drafts:
                if draft.status != "consumed" and draft.expires_at <= now:
                    draft.status = "expired"
                    draft.updated_at = now
        return [self._draft_payload(draft) for draft in drafts]

    def _confirm_sync(
        self, owner_identity: str, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            draft = self._find_draft_sync(
                database, owner_identity, session_id, draft_id
            )
            if draft.status == "consumed":
                return self._draft_payload(draft)
            if draft.status == "cancelled":
                raise DraftServiceError(
                    409,
                    "DRAFT_CANCELLED",
                    "cancelled task draft cannot be confirmed",
                )
            if draft.expires_at <= now:
                draft.status = "expired"
                draft.updated_at = now
                raise DraftServiceError(
                    409, "DRAFT_EXPIRED", "task draft has expired"
                )
            if draft.status == "pending":
                draft.status = "confirmed"
                draft.confirmed_by = owner_identity
                draft.confirmed_at = now
                draft.updated_at = now
            return self._draft_payload(draft)

    def _cancel_sync(
        self, owner_identity: str, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            draft = self._find_draft_sync(
                database, owner_identity, session_id, draft_id
            )
            if draft.status == "consumed":
                raise DraftServiceError(
                    409,
                    "DRAFT_CONSUMED",
                    "a consumed task draft cannot be cancelled",
                )
            if draft.status == "expired":
                raise DraftServiceError(
                    409, "DRAFT_EXPIRED", "task draft has expired"
                )
            if draft.status != "cancelled":
                draft.status = "cancelled"
                draft.cancelled_at = now
                draft.updated_at = now
            return self._draft_payload(draft)

    def _ready_for_continue_sync(
        self, owner_identity: str, session_id: str, draft_id: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            draft = self._find_draft_sync(
                database, owner_identity, session_id, draft_id
            )
            if draft.status == "consumed":
                raise DraftServiceError(
                    409,
                    "DRAFT_CONSUMED",
                    "task draft was already consumed",
                )
            if draft.expires_at <= now:
                draft.status = "expired"
                draft.updated_at = now
                raise DraftServiceError(
                    409, "DRAFT_EXPIRED", "task draft has expired"
                )
            if draft.status != "confirmed":
                raise DraftServiceError(
                    409,
                    "DRAFT_NOT_READY",
                    "task draft has not been confirmed",
                )
            return self._draft_payload(draft)

    def _find_draft_sync(
        self,
        database: Any,
        owner_identity: str,
        session_id: str,
        draft_id: str,
    ) -> TaskDraftRecord:
        draft = database.scalar(
            select(TaskDraftRecord)
            .where(
                TaskDraftRecord.id == draft_id,
                TaskDraftRecord.owner_identity == owner_identity,
                TaskDraftRecord.session_id == session_id,
            )
            .with_for_update()
        )
        if draft is None:
            raise DraftServiceError(
                404, "DRAFT_NOT_FOUND", "task draft not found"
            )
        return draft

    @staticmethod
    def _draft_payload(draft: TaskDraftRecord) -> dict[str, Any]:
        return {
            "draft_id": draft.id,
            "title": draft.title,
            "goal": draft.goal,
            "acceptance_criteria": draft.acceptance_criteria,
            "input_template_id": draft.input_template_id,
            "status": draft.status,
            "expires_at": _iso_utc(draft.expires_at),
            "task_id": draft.task_id,
            "confirmed_at": _iso_utc(draft.confirmed_at),
            "created_at": _iso_utc(draft.created_at),
        }
