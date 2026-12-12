from __future__ import annotations

import asyncio
import hashlib
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from app.agents.errors import AgentServiceError
from app.collaboration.access import require_agent_access
from app.collaboration.errors import CollaborationError
from app.connectors.service import BUILTIN_CONNECTOR_ID
from app.core.config import Settings
from app.db.models import (
    AgentRecord,
    AgentMemberRecord,
    AgentSkillRecord,
    ChatRunRecord,
    ChatSessionRecord,
    ConnectorRecord,
    ProjectItemRecord,
    ProjectMemberRecord,
    ProjectRecord,
    SkillRecord,
    TaskRecord,
    UserRecord,
)
from app.runtime.manager import RuntimeManager
from app.security.context import current_actor, current_company

ACTIVE_CHAT_STATUSES = {"pending", "running", "stopping"}
ACTIVE_TASK_STATUSES = {"queued", "running"}
SUPER_NAME = "SuperAgent"
SUPER_ROLE = (
    "理解员工目标，先复用已有数字员工；需要新成员或后台任务时，"
    "只能提出待人工确认的草案。"
)
SUPER_PERSONALITY = "清晰、审慎，先说明假设和边界。"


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


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _super_id(owner: str) -> str:
    return str(
        uuid.uuid5(
            uuid.NAMESPACE_URL,
            f"superagent:agent:{owner}:super",
        )
    )


@dataclass(frozen=True)
class ResolvedExecution:
    ref: str
    adapter: str
    environment: str
    model_id: str | None
    config_version: str


@dataclass(frozen=True)
class PreparedAgentConfig:
    name: str
    role_description: str
    personality: str
    avatar: str | None
    model_mode: str
    execution_config_ref: str | None
    connector_bindings: list[dict[str, Any]]
    skills: tuple[dict[str, Any], ...]


class AgentService:
    def __init__(
        self,
        *,
        settings: Settings,
        runtime: RuntimeManager,
        session_factory: Any,
    ) -> None:
        self.settings = settings
        self.runtime = runtime
        self.session_factory = session_factory
        self.default_identity = settings.chat_identity.strip()
        self.workspace_root = runtime.config.allowed_workspace_roots[0]
        if not self.default_identity:
            raise ValueError("Agent identity must not be empty")
        positive = {
            "AGENT_DRAFT_TTL_SECONDS": settings.agent_draft_ttl_seconds,
            "AGENT_MAX_NAME_CHARS": settings.agent_max_name_chars,
            "AGENT_MAX_ROLE_BYTES": settings.agent_max_role_bytes,
            "AGENT_MAX_PERSONALITY_BYTES": (
                settings.agent_max_personality_bytes
            ),
            "AGENT_MAX_SKILLS": settings.agent_max_skills,
            "AGENT_MAX_PER_OWNER": settings.agent_max_per_owner,
            "AGENT_MATERIAL_MAX_BYTES": (
                settings.agent_material_max_bytes
            ),
        }
        invalid = [name for name, value in positive.items() if value <= 0]
        if invalid:
            raise ValueError(
                "Agent settings must be positive: " + ", ".join(invalid)
            )

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    async def ensure_super_agent(
        self, owner_identity: str | None = None
    ) -> dict[str, Any]:
        owner = owner_identity or self.identity
        await asyncio.to_thread(self._ensure_super_sync, owner)
        agent_id = await asyncio.to_thread(self._super_id_sync, owner)
        if owner_identity is None:
            return await self.get(agent_id)
        return await asyncio.to_thread(self._get_for_owner_sync, agent_id, owner)

    async def list(self) -> dict[str, Any]:
        await asyncio.to_thread(self._ensure_super_sync)
        rows = await asyncio.to_thread(self._list_sync)
        return {
            "agents": rows,
            "execution_configs": self.allowed_execution_configs(),
        }

    async def get(self, agent_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._get_sync, agent_id)

    async def create(
        self,
        *,
        name: str,
        role_description: str = "",
        personality: str = "",
        avatar: str | None = None,
        model_mode: str = "default",
        execution_config_ref: str | None = None,
        skill_ids: list[str] | None = None,
        connector_bindings: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._create_sync,
            name=name,
            role_description=role_description,
            personality=personality,
            avatar=avatar,
            model_mode=model_mode,
            execution_config_ref=execution_config_ref,
            skill_ids=skill_ids or [],
            connector_bindings=connector_bindings or [],
        )

    async def update(
        self,
        agent_id: str,
        *,
        name: str | None = None,
        role_description: str | None = None,
        personality: str | None = None,
        avatar: str | None = None,
        model_mode: str | None = None,
        execution_config_ref: str | None = None,
        skill_ids: list[str] | None = None,
        connector_bindings: list[dict[str, Any]] | None = None,
        fields_set: set[str] | None = None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._update_sync,
            agent_id,
            name=name,
            role_description=role_description,
            personality=personality,
            avatar=avatar,
            model_mode=model_mode,
            execution_config_ref=execution_config_ref,
            skill_ids=skill_ids,
            connector_bindings=connector_bindings,
            fields_set=fields_set or set(),
        )

    async def delete(self, agent_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._delete_sync, agent_id)

    async def sessions(self, agent_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._sessions_sync, agent_id)

    async def create_session(
        self, agent_id: str, project_id: str | None = None
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._create_session_sync, agent_id, project_id
        )

    async def select_session(
        self, agent_id: str, session_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._select_session_sync, agent_id, session_id
        )

    def allowed_execution_configs(self) -> list[dict[str, Any]]:
        adapters = sorted(self.runtime.adapters)
        environments = sorted(self.runtime.environments)
        refs: dict[str, tuple[str, str, str | None]] = {}
        for adapter in adapters:
            for environment in environments:
                ref = f"{adapter}:{environment}"
                refs[ref] = (adapter, environment, None)
        for raw in self.settings.agent_allowed_execution_configs.split(","):
            ref = raw.strip()
            if not ref:
                continue
            parsed = self._parse_execution_ref(ref)
            if parsed is not None:
                refs[ref] = parsed
        return [
            {
                "ref": ref,
                "adapter": values[0],
                "environment": values[1],
                "model_id": values[2],
                "config_version": (
                    f"{values[0]}:{values[1]}:{values[2] or 'default'}"
                ),
            }
            for ref, values in sorted(refs.items())
        ]

    def resolve_execution(
        self,
        *,
        model_mode: str,
        execution_config_ref: str | None,
        purpose: str = "chat",
    ) -> ResolvedExecution:
        if model_mode == "default":
            if execution_config_ref is not None:
                raise AgentServiceError(
                    422,
                    "DEFAULT_CONFIG_REF_NOT_ALLOWED",
                    "model_mode=default does not accept execution_config_ref",
                )
            adapter = self.runtime.config.default_adapter
            environment = self.runtime.config.default_environment
            raw_model = (
                self.settings.chat_model_id
                if purpose == "chat"
                else self.settings.task_model_id
            )
            model = raw_model.strip() if raw_model and raw_model.strip() else None
            ref = f"{adapter}:{environment}"
        elif model_mode == "pinned":
            if not execution_config_ref:
                raise AgentServiceError(
                    422,
                    "EXECUTION_CONFIG_REQUIRED",
                    "pinned Agent configuration requires a reference",
                )
            allowed = {
                item["ref"]: item
                for item in self.allowed_execution_configs()
            }
            item = allowed.get(execution_config_ref)
            if item is None:
                raise AgentServiceError(
                    422,
                    "EXECUTION_CONFIG_NOT_ALLOWED",
                    "the selected execution configuration is not allowed",
                )
            adapter = str(item["adapter"])
            environment = str(item["environment"])
            model = item["model_id"]
            ref = execution_config_ref
        else:
            raise AgentServiceError(
                422,
                "INVALID_MODEL_MODE",
                "model_mode must be default or pinned",
            )
        return ResolvedExecution(
            ref=ref,
            adapter=adapter,
            environment=environment,
            model_id=model,
            config_version=f"{adapter}:{environment}:{model or 'default'}",
        )

    def read_active_agent_sync(
        self,
        database: Any,
        agent_id: str,
        *,
        owner_identity: str | None = None,
        for_update: bool = False,
    ) -> AgentRecord:
        query = select(AgentRecord).where(
            AgentRecord.id == agent_id,
            AgentRecord.owner_identity
            == (owner_identity or self.identity),
            AgentRecord.status == "active",
        )
        if for_update:
            query = query.with_for_update()
        record = database.scalar(query)
        if record is None:
            raise AgentServiceError(
                404, "AGENT_NOT_FOUND", "Agent not found"
            )
        return record

    def prepare_new_config_sync(
        self,
        database: Any,
        *,
        name: str,
        role_description: str,
        personality: str,
        avatar: str | None,
        model_mode: str,
        execution_config_ref: str | None,
        skill_ids: list[str],
        connector_bindings: list[dict[str, Any]],
        purpose: str = "chat",
    ) -> PreparedAgentConfig:
        normalized_name = name.strip()
        if not normalized_name:
            raise AgentServiceError(
                422, "AGENT_NAME_REQUIRED", "Agent name is required"
            )
        if len(normalized_name) > self.settings.agent_max_name_chars:
            raise AgentServiceError(
                422,
                "AGENT_NAME_TOO_LONG",
                "Agent name exceeds the configured limit",
            )
        normalized_role = role_description.strip()
        normalized_personality = personality.strip()
        if len(normalized_role.encode("utf-8")) > (
            self.settings.agent_max_role_bytes
        ):
            raise AgentServiceError(
                422,
                "AGENT_ROLE_TOO_LONG",
                "Agent role description exceeds the configured limit",
            )
        if len(normalized_personality.encode("utf-8")) > (
            self.settings.agent_max_personality_bytes
        ):
            raise AgentServiceError(
                422,
                "AGENT_PERSONALITY_TOO_LONG",
                "Agent personality exceeds the configured limit",
            )
        self.resolve_execution(
            model_mode=model_mode,
            execution_config_ref=execution_config_ref,
            purpose=purpose,
        )
        skills = self._validate_skills_sync(database, skill_ids)
        bindings = self._validate_connectors_sync(
            database, connector_bindings
        )
        return PreparedAgentConfig(
            name=normalized_name,
            role_description=normalized_role,
            personality=normalized_personality,
            avatar=(avatar.strip()[:32] if avatar and avatar.strip() else None),
            model_mode=model_mode,
            execution_config_ref=execution_config_ref,
            connector_bindings=bindings,
            skills=skills,
        )

    def snapshot_for_agent_sync(
        self,
        database: Any,
        agent_id: str,
        *,
        owner_identity: str | None = None,
        purpose: str = "chat",
        for_update: bool = False,
    ) -> dict[str, Any]:
        agent = self.read_active_agent_sync(
            database,
            agent_id,
            owner_identity=owner_identity,
            for_update=for_update,
        )
        execution = self.resolve_execution(
            model_mode=agent.model_mode,
            execution_config_ref=agent.execution_config_ref,
            purpose=purpose,
        )
        skill_ids = self._skill_ids_sync(database, agent.id)
        skills = self._validate_skills_sync(database, skill_ids)
        connector_snapshots = self._connector_snapshots_sync(
            database, list(agent.connector_bindings or [])
        )
        return {
            "agent_id": agent.id,
            "owner_id": agent.owner_identity,
            "agent_kind": agent.kind,
            "agent_revision": agent.agent_revision,
            "name": agent.name,
            "role_description": agent.role_description,
            "personality": agent.personality,
            "model_mode": agent.model_mode,
            "execution_config_ref": agent.execution_config_ref,
            "execution": {
                "ref": execution.ref,
                "adapter": execution.adapter,
                "environment": execution.environment,
                "model_id": execution.model_id,
                "config_version": execution.config_version,
            },
            "skills": list(skills),
            "connector_bindings": list(agent.connector_bindings or []),
            "connector_snapshots": connector_snapshots,
        }

    def snapshot_for_super_agent_sync(
        self,
        database: Any,
        *,
        owner_identity: str,
        company_id: str | None = None,
        purpose: str = "inbox_analysis",
        for_update: bool = False,
    ) -> dict[str, Any]:
        query = select(AgentRecord).where(
            AgentRecord.owner_identity == owner_identity,
            AgentRecord.kind == "super",
            AgentRecord.status == "active",
        )
        if company_id is not None:
            query = query.where(AgentRecord.company_id == company_id)
        if for_update:
            query = query.with_for_update()
        agent = database.scalar(query)
        if agent is None:
            raise AgentServiceError(
                503,
                "SUPER_AGENT_UNAVAILABLE",
                "the owner's SuperAgent is unavailable",
            )
        return self.snapshot_for_agent_sync(
            database,
            agent.id,
            owner_identity=owner_identity,
            purpose=purpose,
            for_update=for_update,
        )

    def validate_snapshot_current_sync(
        self,
        database: Any,
        snapshot: dict[str, Any],
        *,
        owner_identity: str,
        purpose: str,
    ) -> dict[str, Any]:
        agent_id = str(snapshot.get("agent_id") or "")
        if not agent_id:
            raise AgentServiceError(
                409, "AGENT_SNAPSHOT_INVALID", "Agent snapshot is invalid"
            )
        current = self.snapshot_for_agent_sync(
            database,
            agent_id,
            owner_identity=owner_identity,
            purpose=purpose,
        )
        expected_revision = snapshot.get("agent_revision")
        if current["agent_revision"] != expected_revision:
            raise AgentServiceError(
                409,
                "AGENT_DRAFT_STALE",
                "the Agent changed; ask for a new proposal and confirmation",
            )
        current_skills = {
            item["skill_id"]: item["content_digest"]
            for item in current["skills"]
        }
        for item in snapshot.get("skills") or []:
            if not isinstance(item, dict):
                continue
            skill_id = str(item.get("skill_id") or "")
            if current_skills.get(skill_id) != item.get("content_digest"):
                raise AgentServiceError(
                    409,
                    "AGENT_DRAFT_STALE",
                    "a bound Skill changed; ask for a new proposal",
                )
        for item in snapshot.get("connector_snapshots") or []:
            if not isinstance(item, dict):
                continue
            current = self._connector_snapshots_sync(
                database,
                [
                    {
                        "connector_id": item.get("connector_id"),
                        "allowed_tools": item.get("allowed_tools") or [],
                    }
                ],
            )
            if (
                not current
                or current[0].get("endpoint") != item.get("endpoint")
                or current[0].get("auth_method") != item.get("auth_method")
                or current[0].get("config_revision")
                != item.get("config_revision")
            ):
                raise AgentServiceError(
                    409,
                    "AGENT_DRAFT_STALE",
                    "a selected Connector changed; ask for a new proposal",
                )
        return current

    def assert_task_snapshot_authorized_sync(
        self,
        database: Any,
        snapshot: dict[str, Any],
        *,
        owner_identity: str,
        require_standard: bool = True,
    ) -> AgentRecord:
        agent_id = str(snapshot.get("agent_id") or "")
        agent = self.read_active_agent_sync(
            database,
            agent_id,
            owner_identity=owner_identity,
        )
        if require_standard and agent.kind != "standard":
            raise AgentServiceError(
                409,
                "AGENT_CANNOT_EXECUTE_TASK",
                "the assigned Agent cannot execute a background task",
            )
        current_skill_ids = set(
            self._skill_ids_sync(database, agent.id)
        )
        for item in snapshot.get("skills") or []:
            if not isinstance(item, dict):
                raise AgentServiceError(
                    409,
                    "AGENT_SKILL_UNAVAILABLE",
                    "an Agent Skill snapshot is invalid",
                )
            skill_id = str(item.get("skill_id") or "")
            if skill_id not in current_skill_ids:
                raise AgentServiceError(
                    409,
                    "AGENT_SKILL_UNAVAILABLE",
                    "a previously bound Skill was revoked",
                )
            skill = database.get(SkillRecord, skill_id)
            if (
                skill is None
                or skill.owner_identity != owner_identity
                or skill.deleted_at is not None
            ):
                raise AgentServiceError(
                    409,
                    "AGENT_SKILL_UNAVAILABLE",
                    "a previously bound Skill is no longer available",
                )
        current_bindings = {
            str(item.get("connector_id")): set(
                item.get("allowed_tools") or []
            )
            for item in (agent.connector_bindings or [])
            if isinstance(item, dict)
        }
        for item in snapshot.get("connector_bindings") or []:
            if not isinstance(item, dict):
                continue
            connector_id = str(item.get("connector_id") or "")
            requested = set(item.get("allowed_tools") or [])
            if not requested.issubset(
                current_bindings.get(connector_id, set())
            ):
                raise AgentServiceError(
                    409,
                    "CONNECTOR_AUTHORIZATION_REVOKED",
                    "a previously bound Connector permission was revoked",
                )
        for item in snapshot.get("connector_snapshots") or []:
            if not isinstance(item, dict):
                continue
            current = self._connector_snapshots_sync(
                database,
                [
                    {
                        "connector_id": item.get("connector_id"),
                        "allowed_tools": item.get("allowed_tools") or [],
                    }
                ],
            )
            if (
                not current
                or current[0].get("endpoint") != item.get("endpoint")
                or current[0].get("auth_method") != item.get("auth_method")
                or current[0].get("config_revision")
                != item.get("config_revision")
            ):
                raise AgentServiceError(
                    409,
                    "CONNECTOR_CONFIG_CHANGED",
                    "the Connector endpoint or authorization changed",
                )
        execution = snapshot.get("execution") or {}
        adapter = str(execution.get("adapter") or "")
        environment = str(execution.get("environment") or "")
        if (
            adapter not in self.runtime.adapters
            or environment not in self.runtime.environments
        ):
            raise AgentServiceError(
                409,
                "EXECUTION_CONFIG_UNAVAILABLE",
                "the task Agent execution configuration is unavailable",
            )
        return agent

    def insert_standard_in_transaction(
        self,
        database: Any,
        *,
        config: PreparedAgentConfig,
        owner_identity: str | None = None,
        title: str | None = None,
    ) -> tuple[str, str]:
        owner = owner_identity or self.identity
        self._check_owner_limit_sync(database, owner)
        now = _utc_naive()
        agent_id = str(uuid.uuid4())
        agent = AgentRecord(
            id=agent_id,
            company_id=self.company_id,
            owner_identity=owner,
            kind="standard",
            name=config.name,
            role_description=config.role_description,
            personality=config.personality,
            avatar=config.avatar,
            model_mode=config.model_mode,
            execution_config_ref=config.execution_config_ref,
            connector_bindings=config.connector_bindings,
            status="active",
            agent_revision=1,
            current_session_id=None,
            deleted_by=None,
            deleted_at=None,
            created_at=now,
            updated_at=now,
        )
        database.add(agent)
        database.flush()
        self._replace_skills_sync(
            database,
            agent_id,
            [str(item["skill_id"]) for item in config.skills],
        )
        session_id = self._insert_first_session_sync(
            database,
            agent,
            title=title or config.name,
        )
        return agent_id, session_id

    def ensure_session_workspace(self, workspace_ref: str) -> None:
        workspace = self.workspace_root / workspace_ref
        workspace.mkdir(parents=True, exist_ok=True)

    def _parse_execution_ref(
        self, ref: str
    ) -> tuple[str, str, str | None] | None:
        parts = ref.split(":")
        if len(parts) not in {2, 3}:
            return None
        adapter, environment = parts[0].lower(), parts[1].lower()
        if (
            adapter not in self.runtime.adapters
            or environment not in self.runtime.environments
        ):
            return None
        model = parts[2] if len(parts) == 3 and parts[2] else None
        return adapter, environment, model

    def _ensure_super_sync(self, owner_identity: str | None = None) -> None:
        for attempt in range(2):
            try:
                self._ensure_super_once_sync(owner_identity)
                return
            except IntegrityError:
                if attempt == 1:
                    raise AgentServiceError(
                        409,
                        "SUPER_AGENT_INITIALIZATION_CONFLICT",
                        "SuperAgent could not be initialized safely",
                    )

    def _ensure_super_once_sync(
        self, owner_identity: str | None = None
    ) -> None:
        owner = owner_identity or self.identity
        now = _utc_naive()
        with self.session_factory.begin() as database:
            company_id = self.company_id or database.scalar(
                select(UserRecord.company_id).where(UserRecord.id == owner)
            )
            if company_id is None:
                raise AgentServiceError(
                    404,
                    "USER_NOT_FOUND",
                    "the Agent owner is unavailable",
                )
            existing = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.owner_identity == owner,
                    AgentRecord.kind == "super",
                    AgentRecord.status == "active",
                )
            )
            if existing is None:
                existing = AgentRecord(
                    id=_super_id(owner),
                    owner_identity=owner,
                    company_id=company_id,
                    kind="super",
                    name=SUPER_NAME,
                    role_description=SUPER_ROLE,
                    personality=SUPER_PERSONALITY,
                    avatar="✦",
                    model_mode="default",
                    execution_config_ref=None,
                    connector_bindings=[],
                    status="active",
                    agent_revision=1,
                    current_session_id=None,
                    deleted_by=None,
                    deleted_at=None,
                    created_at=now,
                    updated_at=now,
                )
                database.add(existing)
                database.flush()
            if existing.current_session_id is None:
                self._insert_first_session_sync(
                    database,
                    existing,
                    title="SuperAgent",
                    session_owner=owner,
                )
            current_id = existing.current_session_id
        session = self._load_session_for_agent_sync(
            self._super_id_sync(owner), current_id, owner_identity=owner
        )
        self.ensure_session_workspace(session["workspace_ref"])

    def _super_id_sync(self, owner_identity: str | None = None) -> str:
        owner = owner_identity or self.identity
        with self.session_factory() as database:
            record = database.scalar(
                select(AgentRecord.id).where(
                    AgentRecord.owner_identity == owner,
                    AgentRecord.kind == "super",
                    AgentRecord.status == "active",
                )
            )
        if record is None:
            raise AgentServiceError(
                503,
                "SUPER_AGENT_UNAVAILABLE",
                "SuperAgent is unavailable",
            )
        return str(record)

    def _get_for_owner_sync(
        self, agent_id: str, owner_identity: str
    ) -> dict[str, Any]:
        with self.session_factory() as database:
            record = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == agent_id,
                    AgentRecord.owner_identity == owner_identity,
                )
            )
            if record is None:
                raise AgentServiceError(
                    404, "AGENT_NOT_FOUND", "Agent not found"
                )
            return self._payload_from_database(database, record)

    def _list_sync(self) -> list[dict[str, Any]]:
        with self.session_factory() as database:
            company_id = self.company_id
            if not company_id:
                return []
            records = list(
                database.scalars(
                    select(AgentRecord)
                    .where(
                        AgentRecord.company_id == company_id,
                        AgentRecord.status == "active",
                        or_(
                            AgentRecord.owner_identity == self.identity,
                            exists().where(
                                AgentMemberRecord.company_id == company_id,
                                AgentMemberRecord.agent_id == AgentRecord.id,
                                AgentMemberRecord.user_id == self.identity,
                                AgentMemberRecord.active.is_(True),
                            ),
                            exists().where(
                                ProjectItemRecord.company_id == company_id,
                                ProjectItemRecord.kind == "agent",
                                ProjectItemRecord.item_id == AgentRecord.id,
                                ProjectItemRecord.project_id.in_(
                                    select(ProjectMemberRecord.project_id)
                                    .join(
                                        ProjectRecord,
                                        ProjectRecord.id
                                        == ProjectMemberRecord.project_id,
                                    )
                                    .where(
                                        ProjectMemberRecord.company_id
                                        == company_id,
                                        ProjectMemberRecord.user_id
                                        == self.identity,
                                        ProjectMemberRecord.active.is_(True),
                                        ProjectRecord.status == "active",
                                    )
                                ),
                            ),
                        ),
                    )
                )
            )
            records.sort(
                key=lambda item: (
                    0 if item.kind == "super" else 1,
                    -(item.updated_at.timestamp()),
                    item.id,
                )
            )
            return [
                self._payload_from_database(database, record)
                for record in records
            ]

    def _get_sync(self, agent_id: str) -> dict[str, Any]:
        with self.session_factory() as database:
            direct = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == agent_id,
                    AgentRecord.owner_identity == self.identity,
                )
            )
            if direct is not None:
                return self._payload_from_database(database, direct)
            try:
                record, _role = require_agent_access(
                    database,
                    company_id=self.company_id or "",
                    actor_id=self.identity,
                    agent_id=agent_id,
                )
            except CollaborationError as exc:
                raise AgentServiceError(
                    exc.status_code, exc.code, exc.message
                ) from exc
            return self._payload_from_database(database, record)

    def _create_sync(
        self,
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
        with self.session_factory.begin() as database:
            config = self.prepare_new_config_sync(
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
            agent_id, session_id = self.insert_standard_in_transaction(
                database, config=config
            )
        session = self._load_session_for_agent_sync(
            agent_id, session_id
        )
        self.ensure_session_workspace(session["workspace_ref"])
        return self._get_sync(agent_id)

    def _update_sync(
        self,
        agent_id: str,
        *,
        name: str | None,
        role_description: str | None,
        personality: str | None,
        avatar: str | None,
        model_mode: str | None,
        execution_config_ref: str | None,
        skill_ids: list[str] | None,
        connector_bindings: list[dict[str, Any]] | None,
        fields_set: set[str],
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            agent = self.read_active_agent_sync(
                database, agent_id, for_update=True
            )
            if agent.kind == "super" and fields_set & {
                "name",
                "role_description",
                "personality",
                "kind",
                "owner_identity",
            }:
                raise AgentServiceError(
                    403,
                    "SUPER_AGENT_FIELD_FIXED",
                    "SuperAgent name and coordination fields are fixed",
                )
            next_name = (
                name.strip()
                if name is not None
                else agent.name
            )
            next_role = (
                role_description.strip()
                if role_description is not None
                else agent.role_description
            )
            next_personality = (
                personality.strip()
                if personality is not None
                else agent.personality
            )
            next_mode = model_mode or agent.model_mode
            next_ref = (
                execution_config_ref
                if "execution_config_ref" in fields_set
                else agent.execution_config_ref
            )
            if next_mode == "default" and (
                "execution_config_ref" not in fields_set
            ):
                next_ref = None
            next_avatar = (
                avatar.strip()[:32]
                if avatar is not None and avatar.strip()
                else None
                if "avatar" in fields_set
                else agent.avatar
            )
            current_skill_ids = self._skill_ids_sync(database, agent.id)
            next_skill_ids = (
                current_skill_ids
                if skill_ids is None
                else skill_ids
            )
            next_bindings = (
                agent.connector_bindings
                if connector_bindings is None
                else connector_bindings
            )
            config = self.prepare_new_config_sync(
                database,
                name=next_name,
                role_description=next_role,
                personality=next_personality,
                avatar=next_avatar,
                model_mode=next_mode,
                execution_config_ref=next_ref,
                skill_ids=next_skill_ids,
                connector_bindings=next_bindings,
            )
            changed = any(
                (
                    agent.name != config.name,
                    agent.role_description != config.role_description,
                    agent.personality != config.personality,
                    agent.avatar != config.avatar,
                    agent.model_mode != config.model_mode,
                    agent.execution_config_ref
                    != config.execution_config_ref,
                    [item["skill_id"] for item in config.skills]
                    != current_skill_ids,
                    agent.connector_bindings != config.connector_bindings,
                )
            )
            if not changed:
                return self._payload_from_database(database, agent)
            agent.name = config.name
            agent.role_description = config.role_description
            agent.personality = config.personality
            agent.avatar = config.avatar
            agent.model_mode = config.model_mode
            agent.execution_config_ref = config.execution_config_ref
            agent.connector_bindings = config.connector_bindings
            agent.agent_revision += 1
            agent.updated_at = now
            self._replace_skills_sync(
                database,
                agent.id,
                [str(item["skill_id"]) for item in config.skills],
            )
            database.flush()
            return self._payload_from_database(database, agent)

    def _delete_sync(self, agent_id: str) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            agent = self.read_active_agent_sync(
                database, agent_id, for_update=True
            )
            if agent.kind == "super":
                raise AgentServiceError(
                    403,
                    "SUPER_AGENT_DELETE_FORBIDDEN",
                    "SuperAgent cannot be deleted",
                )
            chat_active = database.scalar(
                select(func.count(ChatRunRecord.id))
                .join(
                    ChatSessionRecord,
                    ChatSessionRecord.id == ChatRunRecord.session_id,
                )
                .where(
                    ChatSessionRecord.agent_id == agent.id,
                    ChatRunRecord.status.in_(ACTIVE_CHAT_STATUSES),
                )
            )
            task_active = database.scalar(
                select(func.count(TaskRecord.id)).where(
                    TaskRecord.assignee_agent_id == agent.id,
                    TaskRecord.status.in_(ACTIVE_TASK_STATUSES),
                )
            )
            task_cleanup_unconfirmed = database.scalar(
                select(func.count(TaskRecord.id)).where(
                    TaskRecord.assignee_agent_id == agent.id,
                    TaskRecord.resource_cleanup_confirmed.is_(False),
                )
            )
            if chat_active or task_active or task_cleanup_unconfirmed:
                raise AgentServiceError(
                    409,
                    "AGENT_BUSY",
                    "stop or finish the Agent's active work before deleting",
                )
            cleanup_unconfirmed = database.scalar(
                select(func.count(ChatRunRecord.id))
                .join(
                    ChatSessionRecord,
                    ChatSessionRecord.id == ChatRunRecord.session_id,
                )
                .where(
                    ChatSessionRecord.agent_id == agent.id,
                    ChatRunRecord.cleanup_confirmed.is_(False),
                )
            )
            if cleanup_unconfirmed:
                raise AgentServiceError(
                    409,
                    "AGENT_CLEANUP_UNCONFIRMED",
                    "the Agent has a run with unconfirmed cleanup",
                )
            agent.status = "deleted"
            agent.deleted_by = self.identity
            agent.deleted_at = now
            agent.updated_at = now
            session_id = agent.current_session_id
        return {
            "agent_id": agent_id,
            "deleted": True,
            "deleted_at": _iso_utc(now),
            "current_session_id": session_id,
        }

    def _sessions_sync(self, agent_id: str) -> dict[str, Any]:
        with self.session_factory() as database:
            agent = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == agent_id,
                )
            )
            if agent is not None:
                try:
                    agent, _role = require_agent_access(
                        database,
                        company_id=self.company_id or "",
                        actor_id=self.identity,
                        agent_id=agent_id,
                    )
                except CollaborationError as exc:
                    raise AgentServiceError(
                        exc.status_code, exc.code, exc.message
                    ) from exc
            if agent is None:
                raise AgentServiceError(404, "AGENT_NOT_FOUND", "Agent not found")
            sessions = list(
                database.scalars(
                    select(ChatSessionRecord)
                    .where(
                        ChatSessionRecord.agent_id == agent.id,
                        ChatSessionRecord.owner_identity == self.identity,
                    )
                    .order_by(
                        ChatSessionRecord.updated_at.desc(),
                        ChatSessionRecord.id.desc(),
                    )
                )
            )
            return {
                "agent_id": agent.id,
                "current_session_id": agent.current_session_id,
                "sessions": [
                    self._session_payload(session)
                    for session in sessions
                ],
            }

    def _create_session_sync(
        self, agent_id: str, project_id: str | None = None
    ) -> dict[str, Any]:
        with self.session_factory.begin() as database:
            try:
                agent, _role = require_agent_access(
                    database,
                    company_id=self.company_id or "",
                    actor_id=self.identity,
                    agent_id=agent_id,
                    action="chat",
                    for_update=True,
                )
            except CollaborationError as exc:
                raise AgentServiceError(
                    exc.status_code, exc.code, exc.message
                ) from exc
            session_id = self._insert_first_session_sync(
                database,
                agent,
                title="新对话",
                project_id=project_id,
            )
        session = self._load_session_for_agent_sync(
            agent_id, session_id
        )
        self.ensure_session_workspace(session["workspace_ref"])
        return session

    def _select_session_sync(
        self, agent_id: str, session_id: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            agent = self.read_active_agent_sync(
                database, agent_id, for_update=True
            )
            session = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == session_id,
                    ChatSessionRecord.owner_identity == self.identity,
                    ChatSessionRecord.agent_id == agent.id,
                )
            )
            if session is None:
                raise AgentServiceError(
                    404, "SESSION_NOT_FOUND", "chat session not found"
                )
            agent.current_session_id = session.id
            agent.updated_at = now
            return self._session_payload(session)

    def _insert_first_session_sync(
        self,
        database: Any,
        agent: AgentRecord,
        *,
        title: str,
        session_owner: str | None = None,
        project_id: str | None = None,
    ) -> str:
        execution = self.resolve_execution(
            model_mode=agent.model_mode,
            execution_config_ref=agent.execution_config_ref,
            purpose="chat",
        )
        session_id = str(uuid.uuid4())
        owner = session_owner or self.identity
        now = _utc_naive()
        config = {
            "agent_id": agent.id,
            "agent_revision": agent.agent_revision,
            "agent_kind": agent.kind,
            "adapter": execution.adapter,
            "environment": execution.environment,
            "model_id": execution.model_id,
            "execution_config_ref": execution.ref,
            "execution_config_version": execution.config_version,
        }
        database.add(
            ChatSessionRecord(
                id=session_id,
                company_id=agent.company_id or self.company_id,
                owner_identity=owner,
                created_by=owner,
                project_id=project_id,
                agent_id=agent.id,
                adapter=execution.adapter,
                environment=execution.environment,
                model_id=execution.model_id,
                title=(title.strip()[:200] or "新对话"),
                workspace_ref=f"chat-sessions/{session_id}",
                current_run_id=None,
                status="idle",
                block_reason=None,
                config_snapshot=config,
                created_at=now,
                updated_at=now,
            )
        )
        agent.current_session_id = session_id
        agent.updated_at = now
        database.flush()
        return session_id

    def _load_session_for_agent_sync(
        self,
        agent_id: str,
        session_id: str | None,
        *,
        owner_identity: str | None = None,
    ) -> dict[str, Any]:
        if not session_id:
            raise AgentServiceError(
                409,
                "AGENT_SESSION_REQUIRED",
                "the Agent has no current chat session",
            )
        with self.session_factory() as database:
            session = database.scalar(
                select(ChatSessionRecord).where(
                    ChatSessionRecord.id == session_id,
                    ChatSessionRecord.agent_id == agent_id,
                    ChatSessionRecord.owner_identity
                    == (owner_identity or self.identity),
                )
            )
            if session is None:
                raise AgentServiceError(
                    409,
                    "AGENT_SESSION_REQUIRED",
                    "the Agent current chat session is unavailable",
                )
            return {
                "session_id": session.id,
                "workspace_ref": session.workspace_ref,
            }

    def _check_owner_limit_sync(
        self, database: Any, owner: str
    ) -> None:
        count = database.scalar(
            select(func.count(AgentRecord.id)).where(
                AgentRecord.owner_identity == owner,
                AgentRecord.kind == "standard",
                AgentRecord.status == "active",
            )
        )
        if int(count or 0) >= self.settings.agent_max_per_owner:
            raise AgentServiceError(
                409,
                "AGENT_LIMIT_REACHED",
                "the Agent count has reached the configured limit",
            )

    def _skill_ids_sync(
        self, database: Any, agent_id: str
    ) -> list[str]:
        return [
            str(item)
            for item in database.scalars(
                select(AgentSkillRecord.skill_id)
                .where(AgentSkillRecord.agent_id == agent_id)
                .order_by(
                    AgentSkillRecord.position.asc(),
                    AgentSkillRecord.skill_id.asc(),
                )
            )
        ]

    def _validate_skills_sync(
        self, database: Any, skill_ids: list[str]
    ) -> tuple[dict[str, Any], ...]:
        ordered = list(dict.fromkeys(skill_ids))
        if len(ordered) > self.settings.agent_max_skills:
            raise AgentServiceError(
                422,
                "TOO_MANY_AGENT_SKILLS",
                "the Agent Skill list exceeds the configured limit",
            )
        if not ordered:
            return ()
        rows = list(
            database.scalars(
                select(SkillRecord).where(SkillRecord.id.in_(ordered))
            )
        )
        by_id = {row.id: row for row in rows}
        result: list[dict[str, Any]] = []
        for skill_id in ordered:
            record = by_id.get(skill_id)
            if (
                record is None
                or record.owner_identity != self.identity
                or record.deleted_at is not None
            ):
                raise AgentServiceError(
                    409,
                    "AGENT_SKILL_UNAVAILABLE",
                    "a selected Skill is missing or unavailable",
                )
            result.append(
                {
                    "skill_id": record.id,
                    "name": record.name,
                    "description": record.description,
                    "content": record.content,
                    "updated_at": _iso_utc(record.updated_at),
                    "content_digest": _digest(record.content),
                }
            )
        return tuple(result)

    def _validate_connectors_sync(
        self,
        database: Any,
        bindings: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in bindings:
            if not isinstance(raw, dict):
                raise AgentServiceError(
                    422,
                    "INVALID_CONNECTOR_BINDING",
                    "connector bindings are invalid",
                )
            if set(raw) - {"connector_id", "allowed_tools"}:
                raise AgentServiceError(
                    422,
                    "INVALID_CONNECTOR_BINDING",
                    "connector bindings contain unknown fields",
                )
            connector_id = str(raw.get("connector_id") or "").strip()
            if not connector_id or connector_id in seen:
                raise AgentServiceError(
                    422,
                    "DUPLICATE_CONNECTOR_BINDING",
                    "connector bindings must use unique connector IDs",
                )
            seen.add(connector_id)
            if connector_id == BUILTIN_CONNECTOR_ID:
                raise AgentServiceError(
                    422,
                    "CONNECTOR_RESERVED",
                    "the built-in platform connector cannot be bound as external",
                )
            connector = database.scalar(
                select(ConnectorRecord).where(
                    ConnectorRecord.id == connector_id,
                    ConnectorRecord.deleted_at.is_(None),
                )
            )
            if connector is None:
                raise AgentServiceError(
                    409,
                    "CONNECTOR_NOT_VISIBLE",
                    "a selected Connector is missing or unavailable",
                )
            allowed = [
                str(item)
                for item in (raw.get("allowed_tools") or [])
                if isinstance(item, str) and item.strip()
            ]
            if not allowed:
                allowed = list(connector.allowed_tools or [])
            if not set(allowed).issubset(
                set(connector.allowed_tools or [])
            ):
                raise AgentServiceError(
                    422,
                    "CONNECTOR_TOOL_SCOPE_TOO_BROAD",
                    "an Agent cannot expand a Connector's allowed tools",
                )
            result.append(
                {
                    "connector_id": connector.id,
                    "allowed_tools": list(dict.fromkeys(allowed)),
                }
            )
        return result

    def _connector_snapshots_sync(
        self,
        database: Any,
        bindings: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        snapshots: list[dict[str, Any]] = []
        for binding in bindings:
            if not isinstance(binding, dict):
                continue
            connector_id = str(binding.get("connector_id") or "")
            record = database.scalar(
                select(ConnectorRecord).where(
                    ConnectorRecord.id == connector_id,
                    ConnectorRecord.deleted_at.is_(None),
                )
            )
            if record is None:
                raise AgentServiceError(
                    409,
                    "CONNECTOR_NOT_VISIBLE",
                    "a selected Connector is missing or unavailable",
                )
            snapshots.append(
                {
                    "connector_id": record.id,
                    "name": record.name,
                    "endpoint": record.endpoint,
                    "auth_method": record.auth_method,
                    "config_revision": record.config_revision,
                    "allowed_tools": list(
                        binding.get("allowed_tools") or []
                    ),
                }
            )
        return snapshots

    @staticmethod
    def _replace_skills_sync(
        database: Any, agent_id: str, skill_ids: list[str]
    ) -> None:
        database.execute(
            delete(AgentSkillRecord).where(
                AgentSkillRecord.agent_id == agent_id
            )
        )
        for position, skill_id in enumerate(
            dict.fromkeys(skill_ids), start=1
        ):
            database.add(
                AgentSkillRecord(
                    agent_id=agent_id,
                    skill_id=skill_id,
                    position=position,
                    created_at=_utc_naive(),
                )
            )

    def _payload_from_database(
        self, database: Any, agent: AgentRecord
    ) -> dict[str, Any]:
        bindings = list(
            database.execute(
                select(AgentSkillRecord, SkillRecord)
                .join(
                    SkillRecord,
                    SkillRecord.id == AgentSkillRecord.skill_id,
                )
                .where(AgentSkillRecord.agent_id == agent.id)
                .order_by(
                    AgentSkillRecord.position.asc(),
                    AgentSkillRecord.id.asc(),
                )
            )
        )
        skills = [
            {
                "skill_id": skill.id,
                "name": skill.name,
                "description": skill.description,
                "available": skill.deleted_at is None,
                "updated_at": _iso_utc(skill.updated_at),
            }
            for _link, skill in bindings
        ]
        execution = self.resolve_execution(
            model_mode=agent.model_mode,
            execution_config_ref=agent.execution_config_ref,
            purpose="chat",
        )
        access_role = (
            "owner"
            if agent.owner_identity == self.identity
            else "member"
            if database.scalar(
                select(AgentMemberRecord.id)
                .where(
                    AgentMemberRecord.agent_id == agent.id,
                    AgentMemberRecord.user_id == self.identity,
                    AgentMemberRecord.active.is_(True),
                )
                .limit(1)
            )
            is not None
            else "project"
        )
        return {
            "agent_id": agent.id,
            "owner_id": agent.owner_identity,
            "access_role": access_role,
            "can_manage": access_role == "owner",
            "kind": agent.kind,
            "name": agent.name,
            "role_description": agent.role_description,
            "personality": agent.personality,
            "avatar": agent.avatar,
            "status": agent.status,
            "model_mode": agent.model_mode,
            "execution_config_ref": agent.execution_config_ref,
            "execution": {
                "ref": execution.ref,
                "adapter": execution.adapter,
                "environment": execution.environment,
                "model_id": execution.model_id,
                "config_version": execution.config_version,
            },
            "agent_revision": agent.agent_revision,
            "current_session_id": agent.current_session_id,
            "skills": skills,
            "connector_bindings": list(agent.connector_bindings or []),
            "created_at": _iso_utc(agent.created_at),
            "updated_at": _iso_utc(agent.updated_at),
            "deleted_at": _iso_utc(agent.deleted_at),
        }

    @staticmethod
    def _session_payload(session: ChatSessionRecord) -> dict[str, Any]:
        return {
            "session_id": session.id,
            "agent_id": session.agent_id,
            "title": session.title,
            "status": session.status,
            "updated_at": _iso_utc(session.updated_at),
            "created_at": _iso_utc(session.created_at),
        }
