from __future__ import annotations

import asyncio
import hashlib
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError

from app.agents.service import AgentService
from app.collaboration.access import (
    require_agent_access,
    require_project_member,
)
from app.collaboration.errors import CollaborationError
from app.core.config import Settings
from app.db.models import (
    AgentInviteRecord,
    AgentMemberRecord,
    AgentRecord,
    ChatSessionRecord,
    ProjectBriefRecord,
    ProjectFileRecord,
    ProjectInviteRecord,
    ProjectItemRecord,
    ProjectMemberRecord,
    ProjectMemoryRecord,
    ProjectRecord,
    ProjectRepoRecord,
    TaskRecord,
    UserRecord,
)
from app.security.context import current_principal, principal_context
from app.tasks.service import TaskService


def _utc_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    aware = (
        value.replace(tzinfo=timezone.utc)
        if value.tzinfo is None
        else value.astimezone(timezone.utc)
    )
    return aware.isoformat().replace("+00:00", "Z")


def _principal_ids() -> tuple[str, str]:
    principal = current_principal()
    if principal is None:
        raise CollaborationError(
            401, "AUTHENTICATION_REQUIRED", "login is required"
        )
    return principal.company_id, principal.user_id


def _agent_scope(scope: dict[str, Any] | None) -> dict[str, bool]:
    source = scope or {}
    return {
        "share_existing_history": bool(
            source.get("share_existing_history", False)
        ),
        "share_confirmed_materials": bool(
            source.get("share_confirmed_materials", False)
        ),
        "share_skill_copies": bool(
            source.get("share_skill_copies", False)
        ),
    }


def _project_scope(scope: dict[str, Any] | None) -> dict[str, bool]:
    source = scope or {}
    return {
        "share_brief": bool(source.get("share_brief", True)),
        "share_files": bool(source.get("share_files", True)),
        "share_memory": bool(source.get("share_memory", True)),
        "share_tasks": bool(source.get("share_tasks", True)),
    }


class CollaborationService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: Any,
        agents: AgentService,
        tasks: TaskService,
        workspace_root: Path,
        mcp_grants: Any | None = None,
        chat_service: Any | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.agents = agents
        self.tasks = tasks
        self.mcp_grants = mcp_grants
        self.chat_service = chat_service
        self.workspace_root = workspace_root.resolve()
        self.project_files_root = (
            self.workspace_root / "project-files"
        ).resolve()
        self.project_files_root.mkdir(parents=True, exist_ok=True)

    async def create_agent_invite(
        self,
        agent_id: str,
        *,
        invitee_id: str,
        scope: dict[str, Any],
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._create_agent_invite_sync,
            agent_id,
            invitee_id,
            _agent_scope(scope),
        )

    async def list_agent_invites(
        self, agent_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._list_agent_invites_sync, agent_id
        )

    async def my_agent_invites(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._my_agent_invites_sync)

    async def confirm_agent_invite(
        self, invite_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._agent_invite_action_sync, invite_id, "confirm"
        )

    async def accept_agent_invite(
        self, invite_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._agent_invite_action_sync, invite_id, "accept"
        )

    async def decline_agent_invite(
        self, invite_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._agent_invite_action_sync, invite_id, "decline"
        )

    async def cancel_agent_invite(
        self, invite_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._agent_invite_action_sync, invite_id, "cancel"
        )

    async def agent_members(self, agent_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._agent_members_sync, agent_id
        )

    async def remove_agent_member(
        self, agent_id: str, user_id: str
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self._remove_agent_member_sync, agent_id, user_id
        )
        session_ids = await asyncio.to_thread(
            self._agent_actor_session_ids_sync, agent_id, user_id
        )
        if self.mcp_grants is not None:
            await asyncio.to_thread(
                self.mcp_grants.revoke_agent_member, agent_id, user_id
            )
            await asyncio.to_thread(
                self.mcp_grants.revoke_sessions, session_ids
            )
        await self._stop_sessions_for_actor(user_id, session_ids)
        return result

    def _create_agent_invite_sync(
        self,
        agent_id: str,
        invitee_id: str,
        scope: dict[str, bool],
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            try:
                agent, role = require_agent_access(
                    database,
                    company_id=company_id,
                    actor_id=actor_id,
                    agent_id=agent_id,
                    action="manage",
                    for_update=True,
                )
            except CollaborationError:
                raise
            if role != "owner" or agent.kind != "standard":
                raise CollaborationError(
                    403,
                    "AGENT_SHARE_FORBIDDEN",
                    "personal SuperAgent and non-owner sharing are forbidden",
                )
            invitee = database.scalar(
                select(UserRecord).where(
                    UserRecord.id == invitee_id,
                    UserRecord.company_id == company_id,
                    UserRecord.status == "active",
                )
            )
            if invitee is None or invitee.id == actor_id:
                raise CollaborationError(
                    404, "USER_NOT_FOUND", "directory user not found"
                )
            existing = database.scalar(
                select(AgentInviteRecord).where(
                    AgentInviteRecord.company_id == company_id,
                    AgentInviteRecord.agent_id == agent.id,
                    AgentInviteRecord.invitee_id == invitee.id,
                    AgentInviteRecord.status.in_(
                        {
                            "pending_owner_confirmation",
                            "pending_invitee",
                        }
                    ),
                )
            )
            if existing is not None:
                raise CollaborationError(
                    409,
                    "INVITE_ALREADY_PENDING",
                    "an unfinished invitation already exists",
                )
            invite = AgentInviteRecord(
                id=str(uuid.uuid4()),
                company_id=company_id,
                agent_id=agent.id,
                owner_id=actor_id,
                invitee_id=invitee.id,
                scope=scope,
                scope_revision=agent.agent_revision,
                status="pending_owner_confirmation",
                expires_at=now
                + timedelta(
                    seconds=self.settings.collaboration_invite_ttl_seconds
                ),
                owner_confirmed_at=None,
                accepted_at=None,
                declined_at=None,
                cancelled_at=None,
                version=1,
                open_key=f"{agent.id}:{invitee.id}",
                created_at=now,
                updated_at=now,
            )
            database.add(invite)
            database.flush()
            return self._agent_invite_payload(invite, invitee)

    def _list_agent_invites_sync(
        self, agent_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            require_agent_access(
                database,
                company_id=company_id,
                actor_id=actor_id,
                agent_id=agent_id,
            )
            rows = list(
                database.execute(
                    select(AgentInviteRecord, UserRecord)
                    .join(
                        UserRecord,
                        UserRecord.id == AgentInviteRecord.invitee_id,
                    )
                    .where(
                        AgentInviteRecord.company_id == company_id,
                        AgentInviteRecord.agent_id == agent_id,
                    )
                    .order_by(
                        AgentInviteRecord.created_at.desc(),
                        AgentInviteRecord.id.desc(),
                    )
                )
            )
            result = []
            for invite, user in rows:
                self._expire_agent_invite(invite, now)
                result.append(self._agent_invite_payload(invite, user))
            return {"invites": result}

    def _my_agent_invites_sync(self) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            rows = list(
                database.execute(
                    select(AgentInviteRecord, UserRecord, AgentRecord)
                    .join(
                        UserRecord,
                        UserRecord.id == AgentInviteRecord.owner_id,
                    )
                    .join(
                        AgentRecord,
                        AgentRecord.id == AgentInviteRecord.agent_id,
                    )
                    .where(
                        AgentInviteRecord.company_id == company_id,
                        AgentInviteRecord.invitee_id == actor_id,
                        AgentInviteRecord.status.in_(
                            {
                                "pending_owner_confirmation",
                                "pending_invitee",
                                "accepted",
                                "declined",
                                "cancelled",
                                "expired",
                            }
                        ),
                    )
                    .order_by(
                        AgentInviteRecord.created_at.desc(),
                        AgentInviteRecord.id.desc(),
                    )
                )
            )
            result = []
            for invite, owner, agent in rows:
                self._expire_agent_invite(invite, now)
                item = self._agent_invite_payload(invite, owner)
                item["agent_name"] = agent.name
                item["owner_name"] = owner.display_name
                result.append(item)
            return {"invites": result}

    def _agent_invite_action_sync(
        self, invite_id: str, action: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            invite = database.scalar(
                select(AgentInviteRecord)
                .where(
                    AgentInviteRecord.id == invite_id,
                    AgentInviteRecord.company_id == company_id,
                )
                .with_for_update()
            )
            if invite is None:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            user = database.get(UserRecord, invite.invitee_id)
            if user is None:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            self._expire_agent_invite(invite, now)
            if action in {"confirm", "cancel"} and actor_id != invite.owner_id:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            if action in {"accept", "decline"} and actor_id != invite.invitee_id:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            if action == "confirm":
                if invite.status == "pending_owner_confirmation":
                    agent = database.scalar(
                        select(AgentRecord).where(
                            AgentRecord.id == invite.agent_id,
                            AgentRecord.company_id == company_id,
                            AgentRecord.owner_identity == actor_id,
                            AgentRecord.status == "active",
                        )
                    )
                    if agent is None or agent.kind != "standard":
                        raise CollaborationError(
                            404, "AGENT_NOT_FOUND", "Agent not found"
                        )
                    invite.status = "pending_invitee"
                    invite.owner_confirmed_at = now
                    invite.version += 1
                    invite.updated_at = now
                elif invite.status == "pending_invitee":
                    pass
                else:
                    raise CollaborationError(
                        409,
                        "INVITE_STATE_CONFLICT",
                        "invitation can no longer be confirmed",
                    )
            elif action == "accept":
                if invite.status == "accepted":
                    member = database.scalar(
                        select(AgentMemberRecord).where(
                            AgentMemberRecord.company_id == company_id,
                            AgentMemberRecord.agent_id == invite.agent_id,
                            AgentMemberRecord.user_id == invite.invitee_id,
                        )
                    )
                    return self._accepted_invite_payload(
                        invite, user, member
                    )
                if invite.status != "pending_invitee":
                    raise CollaborationError(
                        409,
                        "INVITE_STATE_CONFLICT",
                        "invitation is not ready to accept",
                    )
                if not user or user.status != "active":
                    raise CollaborationError(
                        404, "INVITE_NOT_FOUND", "invitation not found"
                    )
                agent = database.scalar(
                    select(AgentRecord).where(
                        AgentRecord.id == invite.agent_id,
                        AgentRecord.company_id == company_id,
                        AgentRecord.owner_identity == invite.owner_id,
                        AgentRecord.kind == "standard",
                        AgentRecord.status == "active",
                    )
                )
                if agent is None:
                    raise CollaborationError(
                        409,
                        "INVITE_STALE",
                        "the Agent owner or scope is no longer valid",
                    )
                member = database.scalar(
                    select(AgentMemberRecord).where(
                        AgentMemberRecord.company_id == company_id,
                        AgentMemberRecord.agent_id == agent.id,
                        AgentMemberRecord.user_id == invite.invitee_id,
                    )
                )
                if member is None:
                    member = AgentMemberRecord(
                        id=str(uuid.uuid4()),
                        company_id=company_id,
                        agent_id=agent.id,
                        user_id=invite.invitee_id,
                        added_by=invite.owner_id,
                        active=True,
                        scope=dict(invite.scope),
                        version=1,
                        created_at=now,
                        updated_at=now,
                    )
                    database.add(member)
                else:
                    member.active = True
                    member.scope = dict(invite.scope)
                    member.version += 1
                    member.updated_at = now
                invite.status = "accepted"
                invite.accepted_at = now
                invite.open_key = None
                invite.version += 1
                invite.updated_at = now
                database.flush()
                return self._accepted_invite_payload(invite, user, member)
            elif action == "decline":
                if invite.status != "pending_invitee":
                    raise CollaborationError(
                        409,
                        "INVITE_STATE_CONFLICT",
                        "invitation cannot be declined",
                    )
                invite.status = "declined"
                invite.declined_at = now
                invite.open_key = None
                invite.version += 1
                invite.updated_at = now
            elif action == "cancel":
                if invite.status not in {
                    "pending_owner_confirmation",
                    "pending_invitee",
                }:
                    raise CollaborationError(
                        409,
                        "INVITE_STATE_CONFLICT",
                        "invitation cannot be cancelled",
                    )
                invite.status = "cancelled"
                invite.cancelled_at = now
                invite.open_key = None
                invite.version += 1
                invite.updated_at = now
            else:
                raise CollaborationError(
                    422, "INVALID_INVITE_ACTION", "invalid action"
                )
            database.flush()
            return self._agent_invite_payload(invite, user)

    def _agent_members_sync(self, agent_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            require_agent_access(
                database,
                company_id=company_id,
                actor_id=actor_id,
                agent_id=agent_id,
            )
            rows = list(
                database.execute(
                    select(AgentMemberRecord, UserRecord)
                    .join(UserRecord, UserRecord.id == AgentMemberRecord.user_id)
                    .where(
                        AgentMemberRecord.company_id == company_id,
                        AgentMemberRecord.agent_id == agent_id,
                        AgentMemberRecord.active.is_(True),
                    )
                    .order_by(AgentMemberRecord.created_at.asc())
                )
            )
            return {
                "members": [
                    {
                        "user_id": user.id,
                        "display_name": user.display_name,
                        "username": user.username_normalized,
                        "added_by": member.added_by,
                        "scope": member.scope,
                        "version": member.version,
                        "created_at": _iso(member.created_at),
                    }
                    for member, user in rows
                ]
            }

    def _remove_agent_member_sync(
        self, agent_id: str, user_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            agent = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == agent_id,
                    AgentRecord.company_id == company_id,
                )
            )
            if agent is None:
                raise CollaborationError(
                    404, "AGENT_NOT_FOUND", "Agent not found"
                )
            if actor_id not in {agent.owner_identity, user_id}:
                raise CollaborationError(
                    404, "AGENT_NOT_FOUND", "Agent not found"
                )
            member = database.scalar(
                select(AgentMemberRecord)
                .where(
                    AgentMemberRecord.company_id == company_id,
                    AgentMemberRecord.agent_id == agent_id,
                    AgentMemberRecord.user_id == user_id,
                )
                .with_for_update()
            )
            if member is None:
                raise CollaborationError(
                    404, "MEMBER_NOT_FOUND", "Agent member not found"
                )
            if member.active:
                member.active = False
                member.version += 1
                member.updated_at = now
            return {
                "agent_id": agent_id,
                "user_id": user_id,
                "removed": True,
                "version": member.version,
            }

    async def create_project(
        self,
        *,
        name: str,
        description: str,
        lead_agent_id: str,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._create_project_sync,
            name,
            description,
            lead_agent_id,
        )

    async def list_projects(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._list_projects_sync)

    async def project_detail(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._project_detail_sync, project_id
        )

    async def update_project(
        self,
        project_id: str,
        *,
        expected_version: int,
        name: str | None,
        description: str | None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._update_project_sync,
            project_id,
            expected_version,
            name,
            description,
        )

    async def invite_project_member(
        self,
        project_id: str,
        *,
        invitee_id: str,
        scope: dict[str, Any],
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._invite_project_member_sync,
            project_id,
            invitee_id,
            _project_scope(scope),
        )

    async def my_project_invites(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._my_project_invites_sync)

    async def project_invite_action(
        self, invite_id: str, action: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._project_invite_action_sync, invite_id, action
        )

    async def project_members(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._project_members_sync, project_id
        )

    async def remove_project_member(
        self, project_id: str, user_id: str
    ) -> dict[str, Any]:
        result = await asyncio.to_thread(
            self._remove_project_member_sync, project_id, user_id
        )
        session_ids = await asyncio.to_thread(
            self._project_actor_session_ids_sync, project_id, user_id
        )
        if self.mcp_grants is not None:
            await asyncio.to_thread(
                self.mcp_grants.revoke_sessions, session_ids
            )
        result["stopped_runs"] = await self.tasks.revoke_project_actor(
            project_id, user_id
        )
        await self._stop_sessions_for_actor(user_id, session_ids)
        return result

    async def _stop_sessions_for_actor(
        self, actor_id: str, session_ids: set[str]
    ) -> None:
        if self.chat_service is None or not session_ids:
            return
        company_id, _owner = _principal_ids()
        with principal_context(
            user_id=actor_id,
            company_id=company_id,
        ):
            for session_id in session_ids:
                try:
                    await self.chat_service.stop(session_id)
                except Exception:
                    continue

    def _agent_actor_session_ids_sync(
        self, agent_id: str, user_id: str
    ) -> set[str]:
        with self.session_factory() as database:
            return set(
                database.scalars(
                    select(ChatSessionRecord.id).where(
                        ChatSessionRecord.agent_id == agent_id,
                        ChatSessionRecord.owner_identity == user_id,
                    )
                )
            )

    def _project_actor_session_ids_sync(
        self, project_id: str, user_id: str
    ) -> set[str]:
        company_id, _owner = _principal_ids()
        with self.session_factory() as database:
            return set(
                database.scalars(
                    select(ChatSessionRecord.id).where(
                        ChatSessionRecord.company_id == company_id,
                        ChatSessionRecord.project_id == project_id,
                        ChatSessionRecord.owner_identity == user_id,
                    )
                )
            )

    async def add_project_agent(
        self, project_id: str, agent_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._add_project_agent_sync, project_id, agent_id
        )

    async def remove_project_agent(
        self, project_id: str, agent_id: str
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._remove_project_agent_sync, project_id, agent_id
        )

    async def brief(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._brief_sync, project_id
        )

    async def update_brief(
        self,
        project_id: str,
        *,
        goal: str,
        background: str,
        conventions: str,
        terminology: str,
        expected_version: int | None,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._update_brief_sync,
            project_id,
            goal,
            background,
            conventions,
            terminology,
            expected_version,
        )

    async def memories(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._memories_sync, project_id
        )

    async def add_memory(
        self,
        project_id: str,
        *,
        content: str,
        source: str,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._add_memory_sync, project_id, content, source
        )

    async def repos(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._repos_sync, project_id
        )

    async def add_repo(
        self,
        project_id: str,
        *,
        reference: str,
        default_branch: str,
        purpose: str,
        delivery_mode: str,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._add_repo_sync,
            project_id,
            reference,
            default_branch,
            purpose,
            delivery_mode,
        )

    async def files(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._files_sync, project_id
        )

    async def add_file(
        self,
        project_id: str,
        *,
        name: str,
        content: str,
        media_type: str,
    ) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._add_file_sync,
            project_id,
            name,
            content,
            media_type,
        )

    async def file_content(
        self, project_id: str, file_id: str
    ) -> tuple[bytes, str, str]:
        return await asyncio.to_thread(
            self._file_content_sync, project_id, file_id
        )

    async def create_project_task(
        self,
        project_id: str,
        *,
        title: str | None,
        goal: str,
        acceptance_criteria: str | None,
        input_template_id: str | None,
        assignee_agent_id: str | None,
    ) -> dict[str, Any]:
        if self.settings.collaboration_require_docker:
            environment = self.tasks.runtime.environments.get("docker")
            if environment is None:
                raise CollaborationError(
                    503,
                    "COLLABORATION_SANDBOX_UNAVAILABLE",
                    "project execution requires a configured Docker sandbox",
                )
            check = await environment.self_check()
            if not check.dependency_available:
                raise CollaborationError(
                    503,
                    "COLLABORATION_SANDBOX_UNAVAILABLE",
                    "Docker sandbox is unavailable; Local fallback is refused",
                )
        return await asyncio.to_thread(
            self._create_project_task_sync,
            project_id,
            title,
            goal,
            acceptance_criteria,
            input_template_id,
            assignee_agent_id,
        )

    async def project_tasks(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._project_tasks_sync, project_id
        )

    async def archive_project(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._set_project_status_sync, project_id, "archived"
        )

    async def reopen_project(self, project_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(
            self._set_project_status_sync, project_id, "active"
        )

    async def create_project_session(
        self, project_id: str, *, agent_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = await asyncio.to_thread(_principal_ids)
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            item = database.scalar(
                select(ProjectItemRecord.id).where(
                    ProjectItemRecord.company_id == company_id,
                    ProjectItemRecord.project_id == project.id,
                    ProjectItemRecord.kind == "agent",
                    ProjectItemRecord.item_id == agent_id,
                )
            )
            if item is None:
                raise CollaborationError(
                    409,
                    "AGENT_NOT_IN_PROJECT",
                    "the Agent is not available in this project",
                )
        return await self.agents.create_session(
            agent_id, project_id=project_id
        )

    def _create_project_sync(
        self, name: str, description: str, lead_agent_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        normalized_name = name.strip()
        if not normalized_name or len(normalized_name) > 200:
            raise CollaborationError(
                422,
                "INVALID_PROJECT_NAME",
                "project name must contain 1 to 200 characters",
            )
        now = _utc_naive()
        with self.session_factory.begin() as database:
            agent = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == lead_agent_id,
                    AgentRecord.company_id == company_id,
                    AgentRecord.owner_identity == actor_id,
                    AgentRecord.kind == "standard",
                    AgentRecord.status == "active",
                )
            )
            if agent is None:
                raise CollaborationError(
                    422,
                    "PROJECT_LEAD_INVALID",
                    "project lead must be an active standard Agent owned by you",
                )
            already_project = database.scalar(
                select(ProjectItemRecord.project_id).where(
                    ProjectItemRecord.company_id == company_id,
                    ProjectItemRecord.kind == "agent",
                    ProjectItemRecord.item_id == agent.id,
                )
            )
            if already_project is not None:
                raise CollaborationError(
                    409,
                    "AGENT_ALREADY_IN_PROJECT",
                    "an Agent can belong to at most one project",
                )
            current_count = database.scalar(
                select(func.count(ProjectRecord.id)).where(
                    ProjectRecord.company_id == company_id,
                    ProjectRecord.owner_id == actor_id,
                    ProjectRecord.status.in_({"active", "creating"}),
                )
            )
            if int(current_count or 0) >= (
                self.settings.collaboration_max_projects_per_user
            ):
                raise CollaborationError(
                    409,
                    "PROJECT_LIMIT_REACHED",
                    "project limit reached",
                )
            project_id = str(uuid.uuid4())
            project = ProjectRecord(
                id=project_id,
                company_id=company_id,
                owner_id=actor_id,
                name=normalized_name,
                description=description.strip(),
                status="active",
                lead_agent_id=agent.id,
                version=1,
                created_at=now,
                updated_at=now,
            )
            database.add(project)
            database.flush()
            database.add(
                ProjectMemberRecord(
                    id=str(uuid.uuid4()),
                    company_id=company_id,
                    project_id=project.id,
                    user_id=actor_id,
                    added_by=actor_id,
                    active=True,
                    scope_revision=1,
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._insert_project_agent(
                database, project, agent, actor=actor_id, now=now
            )
            database.flush()
            return self._project_payload(database, project, "owner")

    def _list_projects_sync(self) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            projects = list(
                database.scalars(
                    select(ProjectRecord)
                    .where(
                        ProjectRecord.company_id == company_id,
                        or_(
                            ProjectRecord.owner_id == actor_id,
                            ProjectRecord.id.in_(
                                select(ProjectMemberRecord.project_id).where(
                                    ProjectMemberRecord.company_id
                                    == company_id,
                                    ProjectMemberRecord.user_id == actor_id,
                                    ProjectMemberRecord.active.is_(True),
                                )
                            ),
                        ),
                    )
                    .order_by(
                        ProjectRecord.updated_at.desc(),
                        ProjectRecord.id.desc(),
                    )
                )
            )
            return {
                "projects": [
                    self._project_payload(database, item, None)
                    for item in projects
                ]
            }

    def _project_detail_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            return self._project_payload(database, project, role)

    def _update_project_sync(
        self,
        project_id: str,
        expected_version: int,
        name: str | None,
        description: str | None,
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory.begin() as database:
            project, role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
                action="manage",
                for_update=True,
            )
            if project.status == "archived":
                raise CollaborationError(
                    409,
                    "PROJECT_ARCHIVED",
                    "archived projects cannot be edited",
                )
            if project.version != expected_version:
                raise CollaborationError(
                    409,
                    "VERSION_CONFLICT",
                    "project was changed by another request",
                )
            if name is not None:
                normalized = name.strip()
                if not normalized or len(normalized) > 200:
                    raise CollaborationError(
                        422,
                        "INVALID_PROJECT_NAME",
                        "project name must contain 1 to 200 characters",
                    )
                project.name = normalized
            if description is not None:
                project.description = description.strip()
            project.version += 1
            project.updated_at = _utc_naive()
            database.flush()
            return self._project_payload(database, project, role)

    def _invite_project_member_sync(
        self,
        project_id: str,
        invitee_id: str,
        scope: dict[str, bool],
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
                action="manage",
                for_update=True,
            )
            if project.status != "active":
                raise CollaborationError(
                    409,
                    "PROJECT_NOT_ACTIVE",
                    "project is not active",
                )
            invitee = database.scalar(
                select(UserRecord).where(
                    UserRecord.id == invitee_id,
                    UserRecord.company_id == company_id,
                    UserRecord.status == "active",
                )
            )
            if invitee is None or invitee.id == actor_id:
                raise CollaborationError(
                    404, "USER_NOT_FOUND", "directory user not found"
                )
            existing = database.scalar(
                select(ProjectInviteRecord.id).where(
                    ProjectInviteRecord.company_id == company_id,
                    ProjectInviteRecord.project_id == project.id,
                    ProjectInviteRecord.invitee_id == invitee.id,
                    ProjectInviteRecord.status == "pending",
                )
            )
            if existing is not None:
                raise CollaborationError(
                    409,
                    "INVITE_ALREADY_PENDING",
                    "an unfinished invitation already exists",
                )
            invite = ProjectInviteRecord(
                id=str(uuid.uuid4()),
                company_id=company_id,
                project_id=project.id,
                inviter_id=actor_id,
                invitee_id=invitee.id,
                scope=scope,
                scope_revision=project.version,
                status="pending",
                expires_at=now
                + timedelta(
                    seconds=self.settings.collaboration_invite_ttl_seconds
                ),
                accepted_at=None,
                declined_at=None,
                cancelled_at=None,
                version=1,
                open_key=f"{project.id}:{invitee.id}",
                created_at=now,
                updated_at=now,
            )
            database.add(invite)
            database.flush()
            return self._project_invite_payload(invite, invitee, project)

    def _my_project_invites_sync(self) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            rows = list(
                database.execute(
                    select(ProjectInviteRecord, ProjectRecord, UserRecord)
                    .join(
                        ProjectRecord,
                        ProjectRecord.id == ProjectInviteRecord.project_id,
                    )
                    .join(
                        UserRecord,
                        UserRecord.id == ProjectInviteRecord.inviter_id,
                    )
                    .where(
                        ProjectInviteRecord.company_id == company_id,
                        ProjectInviteRecord.invitee_id == actor_id,
                    )
                    .order_by(
                        ProjectInviteRecord.created_at.desc(),
                        ProjectInviteRecord.id.desc(),
                    )
                )
            )
            result = []
            for invite, project, inviter in rows:
                self._expire_project_invite(invite, now)
                item = self._project_invite_payload(
                    invite, inviter, project
                )
                item["inviter_name"] = inviter.display_name
                result.append(item)
            return {"invites": result}

    def _project_invite_action_sync(
        self, invite_id: str, action: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            invite = database.scalar(
                select(ProjectInviteRecord)
                .where(
                    ProjectInviteRecord.id == invite_id,
                    ProjectInviteRecord.company_id == company_id,
                )
                .with_for_update()
            )
            if invite is None:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            project = database.get(ProjectRecord, invite.project_id)
            inviter = database.get(UserRecord, invite.inviter_id)
            invitee = database.get(UserRecord, invite.invitee_id)
            if project is None or inviter is None or invitee is None:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            self._expire_project_invite(invite, now)
            if action in {"accept", "decline"} and actor_id != invite.invitee_id:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            if action == "cancel" and actor_id != project.owner_id:
                raise CollaborationError(
                    404, "INVITE_NOT_FOUND", "invitation not found"
                )
            if action == "accept":
                if invite.status == "accepted":
                    member = database.scalar(
                        select(ProjectMemberRecord).where(
                            ProjectMemberRecord.project_id == project.id,
                            ProjectMemberRecord.user_id == invite.invitee_id,
                        )
                    )
                    return self._accepted_project_invite_payload(
                        invite, invitee, project, member
                    )
                if invite.status != "pending" or project.status != "active":
                    raise CollaborationError(
                        409,
                        "INVITE_STALE",
                        "invitation or project is no longer active",
                    )
                if invite.scope_revision > project.version:
                    raise CollaborationError(
                        409,
                        "INVITE_STALE",
                        "project scope changed; ask for a new invitation",
                    )
                member = database.scalar(
                    select(ProjectMemberRecord).where(
                        ProjectMemberRecord.company_id == company_id,
                        ProjectMemberRecord.project_id == project.id,
                        ProjectMemberRecord.user_id == invite.invitee_id,
                    )
                )
                if member is None:
                    member = ProjectMemberRecord(
                        id=str(uuid.uuid4()),
                        company_id=company_id,
                        project_id=project.id,
                        user_id=invite.invitee_id,
                        added_by=project.owner_id,
                        active=True,
                        scope_revision=invite.scope_revision,
                        version=1,
                        created_at=now,
                        updated_at=now,
                    )
                    database.add(member)
                else:
                    member.active = True
                    member.scope_revision = invite.scope_revision
                    member.version += 1
                    member.updated_at = now
                invite.status = "accepted"
                invite.accepted_at = now
                invite.open_key = None
                invite.version += 1
                invite.updated_at = now
                database.flush()
                return self._accepted_project_invite_payload(
                    invite, invitee, project, member
                )
            if action == "decline":
                if invite.status != "pending":
                    raise CollaborationError(
                        409,
                        "INVITE_STATE_CONFLICT",
                        "invitation cannot be declined",
                    )
                invite.status = "declined"
                invite.declined_at = now
            elif action == "cancel":
                if invite.status != "pending":
                    raise CollaborationError(
                        409,
                        "INVITE_STATE_CONFLICT",
                        "invitation cannot be cancelled",
                    )
                invite.status = "cancelled"
                invite.cancelled_at = now
            else:
                raise CollaborationError(
                    422, "INVALID_INVITE_ACTION", "invalid action"
                )
            invite.open_key = None
            invite.version += 1
            invite.updated_at = now
            database.flush()
            return self._project_invite_payload(invite, inviter, project)

    def _project_members_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            rows = list(
                database.execute(
                    select(ProjectMemberRecord, UserRecord)
                    .join(
                        UserRecord,
                        UserRecord.id == ProjectMemberRecord.user_id,
                    )
                    .where(
                        ProjectMemberRecord.company_id == company_id,
                        ProjectMemberRecord.project_id == project.id,
                        ProjectMemberRecord.active.is_(True),
                    )
                    .order_by(ProjectMemberRecord.created_at.asc())
                )
            )
            return {
                "members": [
                    {
                        "user_id": user.id,
                        "display_name": user.display_name,
                        "username": user.username_normalized,
                        "role": (
                            "owner"
                            if user.id == project.owner_id
                            else "member"
                        ),
                        "version": member.version,
                        "created_at": _iso(member.created_at),
                    }
                    for member, user in rows
                ]
            }

    def _remove_project_member_sync(
        self, project_id: str, user_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            project = database.scalar(
                select(ProjectRecord)
                .where(
                    ProjectRecord.id == project_id,
                    ProjectRecord.company_id == company_id,
                )
                .with_for_update()
            )
            if project is None:
                raise CollaborationError(
                    404, "PROJECT_NOT_FOUND", "project not found"
                )
            if actor_id not in {project.owner_id, user_id}:
                raise CollaborationError(
                    404, "PROJECT_NOT_FOUND", "project not found"
                )
            if user_id == project.owner_id:
                raise CollaborationError(
                    409,
                    "PROJECT_OWNER_CANNOT_LEAVE",
                    "the project owner cannot be removed",
                )
            member = database.scalar(
                select(ProjectMemberRecord)
                .where(
                    ProjectMemberRecord.company_id == company_id,
                    ProjectMemberRecord.project_id == project.id,
                    ProjectMemberRecord.user_id == user_id,
                )
                .with_for_update()
            )
            if member is None:
                raise CollaborationError(
                    404, "MEMBER_NOT_FOUND", "project member not found"
                )
            if member.active:
                member.active = False
                member.version += 1
                member.updated_at = now
                database.execute(
                    update(TaskRecord)
                    .where(
                        TaskRecord.company_id == company_id,
                        TaskRecord.project_id == project.id,
                        TaskRecord.actor_identity == user_id,
                        TaskRecord.status == "queued",
                    )
                    .values(
                        status="interrupted",
                        block_reason=(
                            "project membership was revoked before the "
                            "queued task could start"
                        ),
                        version=TaskRecord.version + 1,
                        updated_at=now,
                    )
                )
            return {
                "project_id": project.id,
                "user_id": user_id,
                "removed": True,
                "version": member.version,
            }

    def _add_project_agent_sync(
        self, project_id: str, agent_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
                action="manage",
                for_update=True,
            )
            if project.status != "active":
                raise CollaborationError(
                    409,
                    "PROJECT_NOT_ACTIVE",
                    "only an active project accepts Agents",
                )
            agent = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == agent_id,
                    AgentRecord.company_id == company_id,
                    AgentRecord.owner_identity == actor_id,
                    AgentRecord.kind == "standard",
                    AgentRecord.status == "active",
                )
            )
            if agent is None:
                raise CollaborationError(
                    422,
                    "PROJECT_AGENT_INVALID",
                    "Agent must be active, standard and owned by the manager",
                )
            existing = database.scalar(
                select(ProjectItemRecord).where(
                    ProjectItemRecord.company_id == company_id,
                    ProjectItemRecord.kind == "agent",
                    ProjectItemRecord.item_id == agent.id,
                )
            )
            if existing is not None:
                if existing.project_id == project.id:
                    return {
                        "project_id": project.id,
                        "agent_id": agent.id,
                        "added": False,
                    }
                raise CollaborationError(
                    409,
                    "AGENT_ALREADY_IN_PROJECT",
                    "an Agent can belong to at most one project",
                )
            self._insert_project_agent(
                database, project, agent, actor=actor_id, now=now
            )
            project.version += 1
            project.updated_at = now
            database.flush()
            return {
                "project_id": project.id,
                "agent_id": agent.id,
                "added": True,
            }

    def _remove_project_agent_sync(
        self, project_id: str, agent_id: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
                action="manage",
                for_update=True,
            )
            if agent_id == project.lead_agent_id:
                raise CollaborationError(
                    409,
                    "PROJECT_LEAD_REQUIRED",
                    "the project lead cannot be removed",
                )
            item = database.scalar(
                select(ProjectItemRecord).where(
                    ProjectItemRecord.company_id == company_id,
                    ProjectItemRecord.project_id == project.id,
                    ProjectItemRecord.kind == "agent",
                    ProjectItemRecord.item_id == agent_id,
                )
            )
            if item is None:
                raise CollaborationError(
                    404, "PROJECT_AGENT_NOT_FOUND", "project Agent not found"
                )
            database.delete(item)
            project.version += 1
            project.updated_at = _utc_naive()
            return {
                "project_id": project.id,
                "agent_id": agent_id,
                "removed": True,
            }

    def _brief_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            brief = database.scalar(
                select(ProjectBriefRecord).where(
                    ProjectBriefRecord.project_id == project.id
                )
            )
            return self._brief_payload(project, brief)

    def _update_brief_sync(
        self,
        project_id: str,
        goal: str,
        background: str,
        conventions: str,
        terminology: str,
        expected_version: int | None,
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        now = _utc_naive()
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            if project.status != "active":
                raise CollaborationError(
                    409,
                    "PROJECT_NOT_ACTIVE",
                    "archived projects cannot accept new brief content",
                )
            brief = database.scalar(
                select(ProjectBriefRecord)
                .where(ProjectBriefRecord.project_id == project.id)
                .with_for_update()
            )
            if brief is None:
                brief = ProjectBriefRecord(
                    id=str(uuid.uuid4()),
                    company_id=company_id,
                    project_id=project.id,
                    goal=goal.strip(),
                    background=background.strip(),
                    conventions=conventions.strip(),
                    terminology=terminology.strip(),
                    version=1,
                    updated_by=actor_id,
                    created_at=now,
                    updated_at=now,
                )
                database.add(brief)
            else:
                if (
                    expected_version is not None
                    and brief.version != expected_version
                ):
                    raise CollaborationError(
                        409,
                        "VERSION_CONFLICT",
                        "brief was changed by another request",
                    )
                brief.goal = goal.strip()
                brief.background = background.strip()
                brief.conventions = conventions.strip()
                brief.terminology = terminology.strip()
                brief.version += 1
                brief.updated_by = actor_id
                brief.updated_at = now
            project.version += 1
            project.updated_at = now
            database.flush()
            return self._brief_payload(project, brief)

    def _memories_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            rows = list(
                database.scalars(
                    select(ProjectMemoryRecord)
                    .where(
                        ProjectMemoryRecord.company_id == company_id,
                        ProjectMemoryRecord.project_id == project.id,
                    )
                    .order_by(
                        ProjectMemoryRecord.created_at.desc(),
                        ProjectMemoryRecord.id.desc(),
                    )
                )
            )
            return {
                "memories": [
                    self._memory_payload(item) for item in rows
                ]
            }

    def _add_memory_sync(
        self, project_id: str, content: str, source: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        normalized = content.strip()
        if not normalized:
            raise CollaborationError(
                422, "MEMORY_CONTENT_REQUIRED", "memory content is required"
            )
        if len(normalized.encode("utf-8")) > 16 * 1024:
            raise CollaborationError(
                422, "MEMORY_TOO_LONG", "memory content is too large"
            )
        now = _utc_naive()
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            if project.status != "active":
                raise CollaborationError(
                    409, "PROJECT_NOT_ACTIVE", "project is not active"
                )
            record = ProjectMemoryRecord(
                id=str(uuid.uuid4()),
                company_id=company_id,
                project_id=project.id,
                content=normalized,
                source=(source.strip() or "member")[:500],
                actor_id=actor_id,
                version=1,
                created_at=now,
                updated_at=now,
            )
            database.add(record)
            database.flush()
            return self._memory_payload(record)

    def _repos_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            rows = list(
                database.scalars(
                    select(ProjectRepoRecord)
                    .where(ProjectRepoRecord.project_id == project.id)
                    .order_by(ProjectRepoRecord.created_at.asc())
                )
            )
            return {"repos": [self._repo_payload(item) for item in rows]}

    def _add_repo_sync(
        self,
        project_id: str,
        reference: str,
        default_branch: str,
        purpose: str,
        delivery_mode: str,
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        normalized = reference.strip()
        parsed = urlparse(normalized)
        is_git_ssh = bool(
            re.match(r"^[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:.+$", normalized)
        )
        if (
            not normalized
            or ".." in normalized
            or (
                not is_git_ssh
                and parsed.scheme not in {"https", "ssh", "git"}
            )
        ):
            raise CollaborationError(
                422,
                "INVALID_REPO_REFERENCE",
                "repo reference must be a controlled remote URL",
            )
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
                action="manage",
            )
            if project.status != "active":
                raise CollaborationError(
                    409, "PROJECT_NOT_ACTIVE", "project is not active"
                )
            record = ProjectRepoRecord(
                id=str(uuid.uuid4()),
                company_id=company_id,
                project_id=project.id,
                reference=normalized[:1000],
                default_branch=default_branch.strip()[:200] or "main",
                purpose=purpose.strip()[:1000],
                delivery_mode=delivery_mode.strip()[:200],
                created_by=actor_id,
                created_at=_utc_naive(),
            )
            database.add(record)
            database.flush()
            return self._repo_payload(record)

    def _files_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            rows = list(
                database.scalars(
                    select(ProjectFileRecord)
                    .where(ProjectFileRecord.project_id == project.id)
                    .order_by(ProjectFileRecord.mounted_at.desc())
                )
            )
            return {
                "files": [self._file_payload(item) for item in rows]
            }

    def _add_file_sync(
        self,
        project_id: str,
        name: str,
        content: str,
        media_type: str,
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        safe_name = name.strip()
        if (
            not safe_name
            or len(safe_name) > 255
            or Path(safe_name).name != safe_name
            or safe_name in {".", ".."}
        ):
            raise CollaborationError(
                422, "INVALID_FILE_NAME", "file name must be a plain name"
            )
        data = content.encode("utf-8")
        if len(data) > self.settings.collaboration_project_file_max_bytes:
            raise CollaborationError(
                422, "FILE_TOO_LARGE", "project file exceeds the size limit"
            )
        with self.session_factory.begin() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            if project.status != "active":
                raise CollaborationError(
                    409, "PROJECT_NOT_ACTIVE", "project is not active"
                )
            file_id = str(uuid.uuid4())
            relative = Path(company_id) / project.id / f"{file_id}.bin"
            target = (self.project_files_root / relative).resolve()
            if self.project_files_root not in target.parents:
                raise CollaborationError(
                    422, "INVALID_FILE_PATH", "project file path is invalid"
                )
            target.parent.mkdir(parents=True, exist_ok=True)
            flags = (
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_NOFOLLOW", 0)
            )
            descriptor = os.open(target, flags, 0o600)
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(data)
            except Exception:
                target.unlink(missing_ok=True)
                raise
            now = _utc_naive()
            record = ProjectFileRecord(
                id=file_id,
                company_id=company_id,
                project_id=project.id,
                name=safe_name,
                media_type=(media_type.strip() or "text/plain")[:128],
                storage_ref=str(relative),
                size_bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
                created_by=actor_id,
                mounted_at=now,
            )
            database.add(record)
            database.flush()
            return self._file_payload(record)

    def _file_content_sync(
        self, project_id: str, file_id: str
    ) -> tuple[bytes, str, str]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            record = database.scalar(
                select(ProjectFileRecord).where(
                    ProjectFileRecord.id == file_id,
                    ProjectFileRecord.company_id == company_id,
                    ProjectFileRecord.project_id == project.id,
                )
            )
            if record is None:
                raise CollaborationError(
                    404, "FILE_NOT_FOUND", "project file not found"
                )
        target = (self.project_files_root / record.storage_ref).resolve()
        if self.project_files_root not in target.parents or not target.is_file():
            raise CollaborationError(
                404, "FILE_NOT_FOUND", "project file not found"
            )
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(target, flags)
        with os.fdopen(descriptor, "rb") as stream:
            data = stream.read(
                self.settings.collaboration_project_file_max_bytes + 1
            )
        if len(data) > self.settings.collaboration_project_file_max_bytes:
            raise CollaborationError(
                409, "FILE_CHANGED", "project file exceeds the safe limit"
            )
        return data, record.media_type, record.name

    def _create_project_task_sync(
        self,
        project_id: str,
        title: str | None,
        goal: str,
        acceptance_criteria: str | None,
        input_template_id: str | None,
        assignee_agent_id: str | None,
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            if project.status != "active":
                raise CollaborationError(
                    409, "PROJECT_NOT_ACTIVE", "project is not active"
                )
            selected_agent_id = assignee_agent_id or project.lead_agent_id
            item = database.scalar(
                select(ProjectItemRecord.id).where(
                    ProjectItemRecord.company_id == company_id,
                    ProjectItemRecord.project_id == project.id,
                    ProjectItemRecord.kind == "agent",
                    ProjectItemRecord.item_id == selected_agent_id,
                )
            )
            if item is None:
                raise CollaborationError(
                    409,
                    "AGENT_NOT_IN_PROJECT",
                    "execution Agent is not available in this project",
                )
            agent = database.scalar(
                select(AgentRecord).where(
                    AgentRecord.id == selected_agent_id,
                    AgentRecord.status == "active",
                )
            )
            if agent is None:
                raise CollaborationError(
                    409, "AGENT_NOT_AVAILABLE", "execution Agent is unavailable"
                )
            execution = self.agents.resolve_execution(
                model_mode=agent.model_mode,
                execution_config_ref=agent.execution_config_ref,
                purpose="task",
            )
            if self.settings.collaboration_require_docker:
                if (
                    execution.environment != "docker"
                    or "docker" not in self.tasks.runtime.environments
                ):
                    raise CollaborationError(
                        503,
                        "COLLABORATION_SANDBOX_UNAVAILABLE",
                        "project execution requires a configured Docker sandbox; "
                        "Local fallback is refused",
                    )
            context_text, context_snapshot = self._project_context_sync(
                database, project
            )
        task = self.tasks.create_project_task(
            project_id=project_id,
            company_id=company_id,
            actor_identity=actor_id,
            title=title,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            input_template_id=input_template_id,
            assignee_agent_id=selected_agent_id,
            project_context_text=context_text,
            project_context_snapshot=context_snapshot,
        )
        return task

    def _project_tasks_sync(self, project_id: str) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory() as database:
            project, _role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
            )
            tasks = list(
                database.scalars(
                    select(TaskRecord)
                    .where(
                        TaskRecord.company_id == company_id,
                        TaskRecord.project_id == project.id,
                    )
                    .order_by(
                        TaskRecord.created_at.desc(),
                        TaskRecord.id.desc(),
                    )
                )
            )
        return {
            "tasks": [
                self.tasks._task_summary(task) for task in tasks
            ]
        }

    def _set_project_status_sync(
        self, project_id: str, status: str
    ) -> dict[str, Any]:
        company_id, actor_id = _principal_ids()
        with self.session_factory.begin() as database:
            project, role = require_project_member(
                database,
                company_id=company_id,
                actor_id=actor_id,
                project_id=project_id,
                action="manage",
                for_update=True,
            )
            if project.status != status:
                project.status = status
                project.version += 1
                project.updated_at = _utc_naive()
            return self._project_payload(database, project, role)

    def _project_context_sync(
        self, database: Any, project: ProjectRecord
    ) -> tuple[str, dict[str, Any]]:
        brief = database.scalar(
            select(ProjectBriefRecord).where(
                ProjectBriefRecord.project_id == project.id
            )
        )
        memories = list(
            database.scalars(
                select(ProjectMemoryRecord)
                .where(ProjectMemoryRecord.project_id == project.id)
                .order_by(ProjectMemoryRecord.created_at.desc())
                .limit(20)
            )
        )
        files = list(
            database.scalars(
                select(ProjectFileRecord)
                .where(ProjectFileRecord.project_id == project.id)
                .order_by(ProjectFileRecord.mounted_at.desc())
                .limit(50)
            )
        )
        repos = list(
            database.scalars(
                select(ProjectRepoRecord).where(
                    ProjectRepoRecord.project_id == project.id
                )
            )
        )
        snapshot = {
            "project_id": project.id,
            "project_version": project.version,
            "brief_version": brief.version if brief else None,
            "memory_ids": [item.id for item in memories],
            "file_ids": [item.id for item in files],
            "repo_ids": [item.id for item in repos],
            "budget_chars": self.settings.collaboration_project_context_chars,
            "truncated": False,
        }
        sections = [
            f"PROJECT\nname: {project.name}\ndescription: {project.description}",
        ]
        if brief is not None:
            sections.append(
                "BRIEF\n"
                f"goal: {brief.goal}\n"
                f"background: {brief.background}\n"
                f"conventions: {brief.conventions}\n"
                f"terminology: {brief.terminology}"
            )
        if files:
            sections.append(
                "FILES\n"
                + "\n".join(
                    f"- {item.id}: {item.name} ({item.media_type}, "
                    f"{item.size_bytes} bytes)"
                    for item in files
                )
            )
        if repos:
            sections.append(
                "REPOS\n"
                + "\n".join(
                    f"- {item.id}: {item.reference} "
                    f"[{item.default_branch}] {item.purpose}"
                    for item in repos
                )
            )
        if memories:
            sections.append(
                "MEMORY\n"
                + "\n".join(
                    f"- {item.id} [{item.source}]: {item.content}"
                    for item in memories
                )
            )
        text = "\n\n".join(sections)
        limit = self.settings.collaboration_project_context_chars
        if len(text) > limit:
            text = text[:limit].rstrip()
            snapshot["truncated"] = True
        snapshot["context_sha256"] = hashlib.sha256(
            text.encode("utf-8")
        ).hexdigest()
        return text, snapshot

    def _insert_project_agent(
        self,
        database: Any,
        project: ProjectRecord,
        agent: AgentRecord,
        *,
        actor: str,
        now: datetime,
    ) -> None:
        database.add(
            ProjectItemRecord(
                id=str(uuid.uuid4()),
                company_id=project.company_id,
                project_id=project.id,
                kind="agent",
                item_id=agent.id,
                agent_slot=agent.id,
                created_by=actor,
                created_at=now,
            )
        )

    def _project_payload(
        self,
        database: Any,
        project: ProjectRecord,
        role: str | None,
    ) -> dict[str, Any]:
        agents = list(
            database.scalars(
                select(ProjectItemRecord.item_id)
                .where(
                    ProjectItemRecord.project_id == project.id,
                    ProjectItemRecord.kind == "agent",
                )
                .order_by(ProjectItemRecord.created_at.asc())
            )
        )
        member_count = database.scalar(
            select(func.count(ProjectMemberRecord.id)).where(
                ProjectMemberRecord.project_id == project.id,
                ProjectMemberRecord.active.is_(True),
            )
        )
        task_count = database.scalar(
            select(func.count(TaskRecord.id)).where(
                TaskRecord.project_id == project.id
            )
        )
        return {
            "project_id": project.id,
            "company_id": project.company_id,
            "owner_id": project.owner_id,
            "name": project.name,
            "description": project.description,
            "status": project.status,
            "lead_agent_id": project.lead_agent_id,
            "agent_ids": list(dict.fromkeys(agents)),
            "member_count": int(member_count or 0),
            "task_count": int(task_count or 0),
            "version": project.version,
            "access_role": role,
            "can_manage": project.owner_id == _principal_ids()[1],
            "created_at": _iso(project.created_at),
            "updated_at": _iso(project.updated_at),
        }

    @staticmethod
    def _agent_invite_payload(
        invite: AgentInviteRecord, invitee: UserRecord
    ) -> dict[str, Any]:
        return {
            "invite_id": invite.id,
            "agent_id": invite.agent_id,
            "owner_id": invite.owner_id,
            "invitee_id": invite.invitee_id,
            "invitee_name": invitee.display_name,
            "scope": invite.scope,
            "scope_revision": invite.scope_revision,
            "status": invite.status,
            "expires_at": _iso(invite.expires_at),
            "owner_confirmed_at": _iso(invite.owner_confirmed_at),
            "accepted_at": _iso(invite.accepted_at),
            "version": invite.version,
            "created_at": _iso(invite.created_at),
        }

    @staticmethod
    def _accepted_invite_payload(
        invite: AgentInviteRecord,
        invitee: UserRecord,
        member: AgentMemberRecord | None,
    ) -> dict[str, Any]:
        payload = CollaborationService._agent_invite_payload(
            invite, invitee
        )
        payload["member_active"] = bool(member and member.active)
        payload["member_version"] = member.version if member else None
        return payload

    @staticmethod
    def _project_invite_payload(
        invite: ProjectInviteRecord,
        invitee: UserRecord,
        project: ProjectRecord,
    ) -> dict[str, Any]:
        return {
            "invite_id": invite.id,
            "project_id": invite.project_id,
            "project_name": project.name,
            "inviter_id": invite.inviter_id,
            "invitee_id": invite.invitee_id,
            "invitee_name": invitee.display_name,
            "scope": invite.scope,
            "scope_revision": invite.scope_revision,
            "status": invite.status,
            "expires_at": _iso(invite.expires_at),
            "accepted_at": _iso(invite.accepted_at),
            "version": invite.version,
            "created_at": _iso(invite.created_at),
        }

    @staticmethod
    def _accepted_project_invite_payload(
        invite: ProjectInviteRecord,
        invitee: UserRecord,
        project: ProjectRecord,
        member: ProjectMemberRecord | None,
    ) -> dict[str, Any]:
        payload = CollaborationService._project_invite_payload(
            invite, invitee, project
        )
        payload.update(
            {
                "project_status": project.status,
                "member_active": bool(member and member.active),
                "member_version": member.version if member else None,
            }
        )
        return payload

    @staticmethod
    def _brief_payload(
        project: ProjectRecord, brief: ProjectBriefRecord | None
    ) -> dict[str, Any]:
        return {
            "project_id": project.id,
            "goal": brief.goal if brief else "",
            "background": brief.background if brief else "",
            "conventions": brief.conventions if brief else "",
            "terminology": brief.terminology if brief else "",
            "version": brief.version if brief else 0,
            "updated_by": brief.updated_by if brief else None,
            "updated_at": _iso(brief.updated_at) if brief else None,
        }

    @staticmethod
    def _memory_payload(record: ProjectMemoryRecord) -> dict[str, Any]:
        return {
            "memory_id": record.id,
            "content": record.content,
            "source": record.source,
            "actor_id": record.actor_id,
            "version": record.version,
            "created_at": _iso(record.created_at),
        }

    @staticmethod
    def _repo_payload(record: ProjectRepoRecord) -> dict[str, Any]:
        return {
            "repo_id": record.id,
            "reference": record.reference,
            "default_branch": record.default_branch,
            "purpose": record.purpose,
            "delivery_mode": record.delivery_mode,
            "created_at": _iso(record.created_at),
        }

    @staticmethod
    def _file_payload(record: ProjectFileRecord) -> dict[str, Any]:
        return {
            "file_id": record.id,
            "name": record.name,
            "media_type": record.media_type,
            "size_bytes": record.size_bytes,
            "sha256": record.sha256,
            "mounted_at": _iso(record.mounted_at),
        }

    @staticmethod
    def _expire_agent_invite(
        invite: AgentInviteRecord, now: datetime
    ) -> None:
        if (
            invite.status
            in {"pending_owner_confirmation", "pending_invitee"}
            and invite.expires_at <= now
        ):
            invite.status = "expired"
            invite.open_key = None
            invite.version += 1
            invite.updated_at = now

    @staticmethod
    def _expire_project_invite(
        invite: ProjectInviteRecord, now: datetime
    ) -> None:
        if invite.status == "pending" and invite.expires_at <= now:
            invite.status = "expired"
            invite.open_key = None
            invite.version += 1
            invite.updated_at = now
