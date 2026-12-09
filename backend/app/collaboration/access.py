from __future__ import annotations

from typing import Any

from sqlalchemy import exists, select

from app.collaboration.errors import CollaborationError
from app.db.models import (
    AgentMemberRecord,
    AgentRecord,
    ProjectItemRecord,
    ProjectMemberRecord,
    ProjectRecord,
)


def require_agent_access(
    database: Any,
    *,
    company_id: str,
    actor_id: str,
    agent_id: str,
    action: str = "read",
    for_update: bool = False,
) -> tuple[AgentRecord, str]:
    query = select(AgentRecord).where(
        AgentRecord.id == agent_id,
        AgentRecord.company_id == company_id,
        AgentRecord.status == "active",
    )
    if for_update:
        query = query.with_for_update()
    agent = database.scalar(query)
    if agent is None:
        raise CollaborationError(
            404, "AGENT_NOT_FOUND", "Agent not found"
        )
    if agent.owner_identity == actor_id:
        return agent, "owner"
    if agent.kind == "super":
        raise CollaborationError(
            404, "AGENT_NOT_FOUND", "Agent not found"
        )
    member = database.scalar(
        select(AgentMemberRecord.id).where(
            AgentMemberRecord.company_id == company_id,
            AgentMemberRecord.agent_id == agent.id,
            AgentMemberRecord.user_id == actor_id,
            AgentMemberRecord.active.is_(True),
        )
    )
    if member is not None:
        if action == "manage":
            raise CollaborationError(
                403,
                "AGENT_OWNER_REQUIRED",
                "only the Agent owner can change this resource",
            )
        return agent, "member"
    project_access = database.scalar(
        select(ProjectMemberRecord.id)
        .join(
            ProjectItemRecord,
            ProjectItemRecord.project_id == ProjectMemberRecord.project_id,
        )
        .join(
            ProjectRecord,
            ProjectRecord.id == ProjectMemberRecord.project_id,
        )
        .where(
            ProjectMemberRecord.company_id == company_id,
            ProjectMemberRecord.user_id == actor_id,
            ProjectMemberRecord.active.is_(True),
            ProjectRecord.status == "active",
            ProjectItemRecord.company_id == company_id,
            ProjectItemRecord.kind == "agent",
            ProjectItemRecord.item_id == agent.id,
        )
        .limit(1)
    )
    if project_access is not None:
        if action == "manage":
            raise CollaborationError(
                403,
                "AGENT_OWNER_REQUIRED",
                "only the Agent owner can change this resource",
            )
        return agent, "project"
    raise CollaborationError(404, "AGENT_NOT_FOUND", "Agent not found")


def require_project_member(
    database: Any,
    *,
    company_id: str,
    actor_id: str,
    project_id: str,
    action: str = "read",
    for_update: bool = False,
) -> tuple[ProjectRecord, str]:
    query = select(ProjectRecord).where(
        ProjectRecord.id == project_id,
        ProjectRecord.company_id == company_id,
    )
    if for_update:
        query = query.with_for_update()
    project = database.scalar(query)
    if project is None:
        raise CollaborationError(
            404, "PROJECT_NOT_FOUND", "project not found"
        )
    if project.owner_id == actor_id:
        return project, "owner"
    member = database.scalar(
        select(ProjectMemberRecord).where(
            ProjectMemberRecord.company_id == company_id,
            ProjectMemberRecord.project_id == project.id,
            ProjectMemberRecord.user_id == actor_id,
            ProjectMemberRecord.active.is_(True),
        )
    )
    if member is None:
        raise CollaborationError(
            404, "PROJECT_NOT_FOUND", "project not found"
        )
    if action == "manage" and project.owner_id != actor_id:
        raise CollaborationError(
            403,
            "PROJECT_OWNER_REQUIRED",
            "only the project owner can perform this action",
        )
    return project, "member"


def agent_is_projected(database: Any, agent_id: str, company_id: str) -> bool:
    return bool(
        database.scalar(
            select(
                exists().where(
                    ProjectItemRecord.company_id == company_id,
                    ProjectItemRecord.kind == "agent",
                    ProjectItemRecord.item_id == agent_id,
                )
            )
        )
    )
