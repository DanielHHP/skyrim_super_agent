from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.agents.errors import AgentServiceError
from app.agents.service import AgentService
from app.core.config import Settings
from app.db.models import (
    AgentDraftRecord,
    AgentRecord,
    ChatSessionRecord,
    ConnectorRecord,
    SkillRecord,
)
from app.mcp.grants import ActiveGrant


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


class AgentDraftService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: Any,
        agents: AgentService,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.agents = agents

    async def prepare(
        self,
        grant: ActiveGrant,
        *,
        name: str,
        role_description: str,
        personality: str,
        avatar: str | None,
        model_mode: str,
        execution_config_ref: str | None,
        skill_ids: list[str],
        connector_bindings: list[dict[str, Any]],
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._prepare_sync,
            grant,
            name,
            role_description,
            personality,
            avatar,
            model_mode,
            execution_config_ref,
            skill_ids,
            connector_bindings,
        )

    async def create_agent(
        self, grant: ActiveGrant, draft_id: str
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self._consume_sync, grant, draft_id
        )
        if not result.get("idempotent"):
            self.agents.ensure_session_workspace(
                result.pop("_workspace_ref")
            )
        else:
            result.pop("_workspace_ref", None)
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

    def validate_confirmed_draft_sync(
        self, database: Any, draft: AgentDraftRecord
    ) -> None:
        self._validate_draft_resources_sync(database, draft)

    def _prepare_sync(
        self,
        grant: ActiveGrant,
        name: str,
        role_description: str,
        personality: str,
        avatar: str | None,
        model_mode: str,
        execution_config_ref: str | None,
        skill_ids: list[str],
        connector_bindings: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if grant.draft_type is not None:
            raise AgentServiceError(
                403,
                "DRAFT_GRANT_MISMATCH",
                "a continuation grant cannot prepare a new Agent",
            )
        now = _utc_naive()
        with self.session_factory.begin() as database:
            initiator = self.agents.read_active_agent_sync(
                database, grant.agent_id, for_update=False
            )
            if initiator.kind != "super":
                raise AgentServiceError(
                    403,
                    "SUPER_AGENT_REQUIRED",
                    "only SuperAgent can prepare a member Agent",
                )
            session = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == grant.session_id,
                    ChatSessionRecord.owner_identity == grant.owner_identity,
                    ChatSessionRecord.agent_id == grant.agent_id,
                )
            )
            if session is None:
                raise AgentServiceError(
                    409,
                    "SESSION_NOT_FOUND",
                    "the source Agent session is unavailable",
                )
            config = self.agents.prepare_new_config_sync(
                database,
                name=name,
                role_description=role_description,
                personality=personality,
                avatar=avatar,
                model_mode=model_mode,
                execution_config_ref=execution_config_ref,
                skill_ids=skill_ids,
                connector_bindings=connector_bindings,
            )
            connector_snapshots = (
                self.agents._connector_snapshots_sync(
                    database, config.connector_bindings
                )
            )
            draft = AgentDraftRecord(
                id=str(uuid.uuid4()),
                company_id=grant.company_id,
                draft_type="agent",
                owner_identity=grant.owner_identity,
                initiator_agent_id=grant.agent_id,
                session_id=grant.session_id,
                source_chat_run_id=grant.chat_run_id,
                consuming_chat_run_id=None,
                name=config.name,
                role_description=config.role_description,
                personality=config.personality,
                avatar=config.avatar,
                model_mode=config.model_mode,
                execution_config_ref=config.execution_config_ref,
                skill_ids=[
                    str(item["skill_id"]) for item in config.skills
                ],
                skill_snapshots=[dict(item) for item in config.skills],
                connector_bindings=config.connector_bindings,
                connector_snapshots=connector_snapshots,
                status="pending",
                confirmed_by=None,
                confirmed_at=None,
                consumed_at=None,
                cancelled_at=None,
                expires_at=now
                + timedelta(
                    seconds=self.settings.agent_draft_ttl_seconds
                ),
                created_agent_id=None,
                created_session_id=None,
                created_at=now,
                updated_at=now,
            )
            database.add(draft)
            database.flush()
            return self._draft_payload(draft)

    def _consume_sync(
        self, grant: ActiveGrant, draft_id: str
    ) -> dict[str, Any]:
        if grant.draft_type != "agent" or grant.draft_id != draft_id:
            raise AgentServiceError(
                403,
                "DRAFT_GRANT_MISMATCH",
                "this MCP grant is not bound to the requested Agent draft",
            )
        with self.session_factory.begin() as database:
            draft = database.scalar(
                select(AgentDraftRecord)
                .where(
                    AgentDraftRecord.id == draft_id,
                    AgentDraftRecord.owner_identity
                    == grant.owner_identity,
                    AgentDraftRecord.initiator_agent_id
                    == grant.agent_id,
                    AgentDraftRecord.session_id == grant.session_id,
                )
                .with_for_update()
            )
            if draft is None:
                raise AgentServiceError(
                    404, "DRAFT_NOT_FOUND", "Agent draft not found"
                )
            if draft.status == "consumed":
                if not draft.created_agent_id:
                    raise AgentServiceError(
                        409,
                        "DRAFT_CONSUMED",
                        "Agent draft was already consumed",
                    )
                agent = database.scalar(
                    select(AgentRecord).where(
                        AgentRecord.id == draft.created_agent_id,
                        AgentRecord.owner_identity
                        == grant.owner_identity,
                    )
                )
                if agent is None:
                    raise AgentServiceError(
                        409,
                        "DRAFT_CONSUMED",
                        "the created Agent is no longer available",
                    )
                return {
                    **self._created_payload(draft, agent),
                    "idempotent": True,
                    "_workspace_ref": None,
                }
            now = _utc_naive()
            if draft.expires_at <= now:
                draft.status = "expired"
                draft.updated_at = now
                raise AgentServiceError(
                    409, "DRAFT_EXPIRED", "Agent draft has expired"
                )
            if draft.status != "confirmed":
                raise AgentServiceError(
                    409,
                    "DRAFT_NOT_CONFIRMED",
                    "Agent draft must be confirmed by the user first",
                )
            initiator = self.agents.read_active_agent_sync(
                database, grant.agent_id
            )
            if initiator.kind != "super":
                raise AgentServiceError(
                    403,
                    "SUPER_AGENT_REQUIRED",
                    "only SuperAgent can create a member Agent",
                )
            session = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == draft.session_id,
                    ChatSessionRecord.owner_identity
                    == grant.owner_identity,
                    ChatSessionRecord.agent_id == grant.agent_id,
                )
            )
            if session is None:
                raise AgentServiceError(
                    409,
                    "SESSION_NOT_FOUND",
                    "the source Agent session is unavailable",
                )
            self._validate_draft_resources_sync(database, draft)
            config = self.agents.prepare_new_config_sync(
                database,
                name=draft.name,
                role_description=draft.role_description,
                personality=draft.personality,
                avatar=draft.avatar,
                model_mode=draft.model_mode,
                execution_config_ref=draft.execution_config_ref,
                skill_ids=list(draft.skill_ids or []),
                connector_bindings=list(
                    draft.connector_bindings or []
                ),
            )
            agent_id, created_session_id = (
                self.agents.insert_standard_in_transaction(
                    database,
                    config=config,
                    owner_identity=grant.owner_identity,
                    title=draft.name,
                )
            )
            draft.status = "consumed"
            draft.created_agent_id = agent_id
            draft.created_session_id = created_session_id
            draft.consuming_chat_run_id = grant.chat_run_id
            draft.consumed_at = now
            draft.updated_at = now
            database.flush()
            agent = database.get(AgentRecord, agent_id)
            created_session = database.get(
                ChatSessionRecord, created_session_id
            )
            if agent is None or created_session is None:
                raise AgentServiceError(
                    500,
                    "AGENT_CREATE_FAILED",
                    "the Agent was not created",
                )
            return {
                **self._created_payload(draft, agent),
                "idempotent": False,
                "_workspace_ref": created_session.workspace_ref,
            }

    def _validate_draft_resources_sync(
        self, database: Any, draft: AgentDraftRecord
    ) -> None:
        self.agents.resolve_execution(
            model_mode=draft.model_mode,
            execution_config_ref=draft.execution_config_ref,
        )
        for snapshot in draft.skill_snapshots or []:
            if not isinstance(snapshot, dict):
                raise AgentServiceError(
                    409, "AGENT_DRAFT_STALE", "Agent draft is stale"
                )
            skill = database.scalar(
                select(SkillRecord).where(
                    SkillRecord.id == snapshot.get("skill_id"),
                    SkillRecord.owner_identity == draft.owner_identity,
                )
            )
            if (
                skill is None
                or skill.deleted_at is not None
                or skill.content != snapshot.get("content")
                or skill.updated_at
                != _from_iso(snapshot.get("updated_at"))
            ):
                raise AgentServiceError(
                    409,
                    "AGENT_DRAFT_STALE",
                    "a bound Skill changed; ask for a new proposal",
                )
        for binding in draft.connector_bindings or []:
            if not isinstance(binding, dict):
                raise AgentServiceError(
                    409, "AGENT_DRAFT_STALE", "Agent draft is stale"
                )
            connector = database.scalar(
                select(ConnectorRecord).where(
                    ConnectorRecord.id == binding.get("connector_id"),
                    ConnectorRecord.deleted_at.is_(None),
                )
            )
            if connector is None:
                raise AgentServiceError(
                    409,
                    "AGENT_DRAFT_STALE",
                    "a selected Connector changed; ask for a new proposal",
                )
        stored_connectors = {
            str(item.get("connector_id")): item
            for item in (draft.connector_snapshots or [])
            if isinstance(item, dict)
        }
        current_connectors = {
            str(item["connector_id"]): item
            for item in self.agents._connector_snapshots_sync(
                database, list(draft.connector_bindings or [])
            )
        }
        for connector_id, stored in stored_connectors.items():
            current = current_connectors.get(connector_id)
            if (
                current is None
                or current.get("endpoint") != stored.get("endpoint")
                or current.get("auth_method")
                != stored.get("auth_method")
                or current.get("config_revision")
                != stored.get("config_revision")
            ):
                raise AgentServiceError(
                    409,
                    "AGENT_DRAFT_STALE",
                    "a selected Connector changed; ask for a new proposal",
                )
            allowed = set(binding.get("allowed_tools") or [])
            if not allowed.issubset(set(connector.allowed_tools or [])):
                raise AgentServiceError(
                    409,
                    "AGENT_DRAFT_STALE",
                    "a selected Connector changed; ask for a new proposal",
                )

    def _list_for_session_sync(
        self, owner_identity: str, session_id: str
    ) -> list[dict[str, Any]]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            drafts = list(
                database.scalars(
                    select(AgentDraftRecord)
                    .where(
                        AgentDraftRecord.owner_identity == owner_identity,
                        AgentDraftRecord.session_id == session_id,
                    )
                    .order_by(
                        AgentDraftRecord.created_at.desc(),
                        AgentDraftRecord.id.desc(),
                    )
                    .with_for_update()
                )
            )
            for draft in drafts:
                if (
                    draft.status != "consumed"
                    and draft.expires_at <= now
                ):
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
            if draft.status in {"consumed", "confirmed"}:
                return self._draft_payload(draft)
            if draft.status == "cancelled":
                raise AgentServiceError(
                    409,
                    "DRAFT_CANCELLED",
                    "a cancelled Agent draft cannot be confirmed",
                )
            if draft.expires_at <= now:
                draft.status = "expired"
                draft.updated_at = now
                raise AgentServiceError(
                    409, "DRAFT_EXPIRED", "Agent draft has expired"
                )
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
                raise AgentServiceError(
                    409,
                    "DRAFT_CONSUMED",
                    "a consumed Agent draft cannot be cancelled",
                )
            if draft.status == "expired":
                raise AgentServiceError(
                    409, "DRAFT_EXPIRED", "Agent draft has expired"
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
        with self.session_factory() as database:
            draft = self._find_draft_sync(
                database, owner_identity, session_id, draft_id
            )
            if draft.status == "consumed":
                raise AgentServiceError(
                    409,
                    "DRAFT_CONSUMED",
                    "Agent draft was already consumed",
                )
            if draft.expires_at <= now:
                raise AgentServiceError(
                    409, "DRAFT_EXPIRED", "Agent draft has expired"
                )
            if draft.status != "confirmed":
                raise AgentServiceError(
                    409,
                    "DRAFT_NOT_READY",
                    "Agent draft has not been confirmed",
                )
            session = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == session_id,
                    ChatSessionRecord.owner_identity == owner_identity,
                    ChatSessionRecord.agent_id
                    == draft.initiator_agent_id,
                )
            )
            initiator = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == draft.initiator_agent_id,
                    AgentRecord.owner_identity == owner_identity,
                    AgentRecord.status == "active",
                )
            )
            if (
                session is None
                or initiator is None
                or initiator.current_session_id != session_id
            ):
                raise AgentServiceError(
                    409,
                    "SESSION_NOT_CURRENT",
                    "select the draft's original Session before continuing",
                )
            return self._draft_payload(draft)

    def _find_draft_sync(
        self,
        database: Any,
        owner_identity: str,
        session_id: str,
        draft_id: str,
    ) -> AgentDraftRecord:
        query = select(AgentDraftRecord).where(
            AgentDraftRecord.id == draft_id,
            AgentDraftRecord.owner_identity == owner_identity,
            AgentDraftRecord.session_id == session_id,
        )
        if database.in_transaction():
            query = query.with_for_update()
        draft = database.scalar(query)
        if draft is None:
            raise AgentServiceError(
                404, "DRAFT_NOT_FOUND", "Agent draft not found"
            )
        return draft

    @staticmethod
    def _draft_payload(draft: AgentDraftRecord) -> dict[str, Any]:
        return {
            "draft_id": draft.id,
            "draft_type": "agent",
            "initiator_agent_id": draft.initiator_agent_id,
            "session_id": draft.session_id,
            "name": draft.name,
            "role_description": draft.role_description,
            "personality": draft.personality,
            "avatar": draft.avatar,
            "model_mode": draft.model_mode,
            "execution_config_ref": draft.execution_config_ref,
            "skill_ids": list(draft.skill_ids or []),
            "skills": [
                {
                    "skill_id": item.get("skill_id"),
                    "name": item.get("name"),
                    "description": item.get("description"),
                    "updated_at": item.get("updated_at"),
                }
                for item in (draft.skill_snapshots or [])
                if isinstance(item, dict)
            ],
            "connector_bindings": list(
                draft.connector_bindings or []
            ),
            "connectors": [
                {
                    "connector_id": item.get("connector_id"),
                    "name": item.get("name"),
                    "config_revision": item.get("config_revision"),
                    "allowed_tools": item.get("allowed_tools") or [],
                }
                for item in (draft.connector_snapshots or [])
                if isinstance(item, dict)
            ],
            "status": draft.status,
            "expires_at": _iso_utc(draft.expires_at),
            "created_agent_id": draft.created_agent_id,
            "created_session_id": draft.created_session_id,
            "confirmed_at": _iso_utc(draft.confirmed_at),
            "created_at": _iso_utc(draft.created_at),
        }

    @staticmethod
    def _created_payload(
        draft: AgentDraftRecord, agent: AgentRecord
    ) -> dict[str, Any]:
        return {
            "agent_id": agent.id,
            "name": agent.name,
            "kind": agent.kind,
            "current_session_id": draft.created_session_id,
            "draft_id": draft.id,
            "status": "active",
        }


def _from_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc).replace(tzinfo=None)
