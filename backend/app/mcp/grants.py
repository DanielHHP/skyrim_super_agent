from __future__ import annotations

import hashlib
import logging
import secrets
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from mcp.server.auth.provider import AccessToken
from sqlalchemy import update

from app.core.config import Settings
from app.db.models import McpGrantRecord
from app.security.context import current_company

DISCUSSION_TOOLS = ("prepare_task", "list_tasks", "get_task")
SUPER_DISCUSSION_TOOLS = (
    "list_agents",
    "prepare_agent",
    *DISCUSSION_TOOLS,
)
TASK_CONTINUATION_TOOLS = ("create_task",)
AGENT_CONTINUATION_TOOLS = ("create_agent",)
CONTINUATION_TOOLS = TASK_CONTINUATION_TOOLS
ALL_TOOLS = (
    *SUPER_DISCUSSION_TOOLS,
    *TASK_CONTINUATION_TOOLS,
    *AGENT_CONTINUATION_TOOLS,
)
mcp_log = logging.getLogger("superagent.mcp")


def _utc_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ActiveGrant:
    grant_id: str
    company_id: str
    owner_identity: str
    agent_id: str
    session_id: str
    chat_run_id: str
    draft_id: str | None
    draft_type: str | None
    allowed_tools: tuple[str, ...]
    expires_at: datetime


@dataclass(frozen=True)
class PreparedGrant:
    grant: ActiveGrant
    token: str
    token_digest: str


class McpGrantService:
    def __init__(self, *, settings: Settings, session_factory: Any) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.server_url = settings.mcp_server_url.rstrip("/")
        self._active_by_digest: dict[str, ActiveGrant] = {}
        self._active_by_id: dict[str, ActiveGrant] = {}
        self._lock = threading.Lock()
        if settings.mcp_grant_ttl_seconds <= 0:
            raise ValueError("MCP_GRANT_TTL_SECONDS must be positive")

    def prepare(
        self,
        database: Any,
        *,
        owner_identity: str,
        company_id: str | None = None,
        agent_id: str,
        session_id: str,
        chat_run_id: str,
        draft_id: str | None,
        allowed_tools: tuple[str, ...],
        draft_type: str | None = None,
    ) -> PreparedGrant:
        unknown = set(allowed_tools) - set(ALL_TOOLS)
        if unknown:
            raise ValueError("unknown MCP tools requested")
        if draft_type not in {None, "task", "agent"}:
            raise ValueError("unknown MCP draft type")
        if bool(draft_id) != bool(draft_type):
            raise ValueError("draft ID and type must be provided together")
        now = _utc_naive()
        resolved_company = company_id or current_company()
        if not resolved_company:
            raise ValueError("MCP grants require a trusted company")
        grant = ActiveGrant(
            grant_id=str(uuid.uuid4()),
            company_id=resolved_company,
            owner_identity=owner_identity,
            agent_id=agent_id,
            session_id=session_id,
            chat_run_id=chat_run_id,
            draft_id=draft_id,
            draft_type=draft_type,
            allowed_tools=tuple(allowed_tools),
            expires_at=now
            + timedelta(seconds=self.settings.mcp_grant_ttl_seconds),
        )
        token = secrets.token_urlsafe(48)
        digest = _digest(token)
        database.add(
            McpGrantRecord(
                id=grant.grant_id,
                company_id=grant.company_id,
                token_digest=digest,
                owner_identity=grant.owner_identity,
                agent_id=grant.agent_id,
                session_id=grant.session_id,
                chat_run_id=grant.chat_run_id,
                draft_id=grant.draft_id,
                draft_type=grant.draft_type,
                allowed_tools=list(grant.allowed_tools),
                expires_at=grant.expires_at,
                revoked_at=None,
                created_at=now,
            )
        )
        return PreparedGrant(
            grant=grant, token=token, token_digest=digest
        )

    def activate(self, prepared: PreparedGrant) -> None:
        with self._lock:
            self._active_by_digest[prepared.token_digest] = prepared.grant
            self._active_by_id[prepared.grant.grant_id] = prepared.grant

    def grant_for_access_token(
        self, access_token: AccessToken | None
    ) -> ActiveGrant | None:
        claims = access_token.claims if access_token else None
        grant_id = claims.get("grant_id") if isinstance(claims, dict) else None
        if not isinstance(grant_id, str):
            return None
        return self.grant_by_id(grant_id)

    def grant_by_id(self, grant_id: str) -> ActiveGrant | None:
        with self._lock:
            grant = self._active_by_id.get(grant_id)
            if grant is None:
                return None
            if grant.expires_at <= _utc_naive():
                self._active_by_id.pop(grant_id, None)
                self._active_by_digest.pop(
                    _digest_for_active(self._active_by_digest, grant_id),
                    None,
                )
                return None
            return grant

    async def verify_token(self, token: str) -> AccessToken | None:
        digest = _digest(token)
        with self._lock:
            grant = self._active_by_digest.get(digest)
        if grant is None or grant.expires_at <= _utc_naive():
            return None
        return AccessToken(
            token=token,
            client_id="superagent-chat-cli",
            scopes=list(grant.allowed_tools),
            expires_at=int(
                grant.expires_at.replace(tzinfo=timezone.utc).timestamp()
            ),
            resource=self.server_url,
            subject=grant.owner_identity,
            claims={
                "grant_id": grant.grant_id,
                "company_id": grant.company_id,
                "agent_id": grant.agent_id,
                "session_id": grant.session_id,
                "chat_run_id": grant.chat_run_id,
                "draft_id": grant.draft_id,
                "draft_type": grant.draft_type,
            },
        )

    def revoke_run(self, chat_run_id: str) -> None:
        with self._lock:
            grant_ids = [
                grant.grant_id
                for grant in self._active_by_id.values()
                if grant.chat_run_id == chat_run_id
            ]
            for grant_id in grant_ids:
                self._active_by_id.pop(grant_id, None)
            if grant_ids:
                self._active_by_digest = {
                    digest: grant
                    for digest, grant in self._active_by_digest.items()
                    if grant.chat_run_id != chat_run_id
                }
        with self.session_factory.begin() as database:
            now = _utc_naive()
            database.execute(
                update(McpGrantRecord)
                .where(
                    McpGrantRecord.chat_run_id == chat_run_id,
                    McpGrantRecord.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )

    def revoke_agent_member(
        self, agent_id: str, owner_identity: str
    ) -> None:
        with self._lock:
            revoked_ids = {
                grant.grant_id
                for grant in self._active_by_id.values()
                if grant.agent_id == agent_id
                and grant.owner_identity == owner_identity
            }
            for grant_id in revoked_ids:
                self._active_by_id.pop(grant_id, None)
            self._active_by_digest = {
                digest: grant
                for digest, grant in self._active_by_digest.items()
                if grant.grant_id not in revoked_ids
            }
        with self.session_factory.begin() as database:
            database.execute(
                update(McpGrantRecord)
                .where(
                    McpGrantRecord.agent_id == agent_id,
                    McpGrantRecord.owner_identity == owner_identity,
                    McpGrantRecord.revoked_at.is_(None),
                )
                .values(revoked_at=_utc_naive())
            )

    def revoke_sessions(self, session_ids: set[str]) -> None:
        if not session_ids:
            return
        with self._lock:
            revoked_ids = {
                grant.grant_id
                for grant in self._active_by_id.values()
                if grant.session_id in session_ids
            }
            for grant_id in revoked_ids:
                self._active_by_id.pop(grant_id, None)
            self._active_by_digest = {
                digest: grant
                for digest, grant in self._active_by_digest.items()
                if grant.grant_id not in revoked_ids
            }
        with self.session_factory.begin() as database:
            database.execute(
                update(McpGrantRecord)
                .where(
                    McpGrantRecord.session_id.in_(session_ids),
                    McpGrantRecord.revoked_at.is_(None),
                )
                .values(revoked_at=_utc_naive())
            )

    def revoke_all(self) -> None:
        with self._lock:
            self._active_by_digest.clear()
            self._active_by_id.clear()
        with self.session_factory.begin() as database:
            now = _utc_naive()
            database.execute(
                update(McpGrantRecord)
                .where(McpGrantRecord.revoked_at.is_(None))
                .values(revoked_at=now)
            )

    def active_grant_ids(self) -> set[str]:
        with self._lock:
            return set(self._active_by_id)

    def audit(
        self,
        grant: ActiveGrant,
        *,
        tool_name: str,
        result_category: str,
        draft_id: str | None = None,
        task_id: str | None = None,
    ) -> None:
        from app.db.models import McpAuditRecord

        try:
            with self.session_factory.begin() as database:
                database.add(
                    McpAuditRecord(
                        company_id=grant.company_id,
                        grant_id=grant.grant_id,
                        owner_identity=grant.owner_identity,
                        agent_id=grant.agent_id,
                        session_id=grant.session_id,
                        chat_run_id=grant.chat_run_id,
                        tool_name=tool_name,
                        result_category=result_category,
                        draft_id=draft_id,
                        task_id=task_id,
                        called_at=_utc_naive(),
                    )
                )
        except Exception as exc:
            mcp_log.warning(
                "MCP audit write failed",
                extra={
                    "mcp_tool": tool_name,
                    "error_type": type(exc).__name__,
                },
            )


def _digest_for_active(
    active: dict[str, ActiveGrant], grant_id: str
) -> str:
    for digest, grant in active.items():
        if grant.grant_id == grant_id:
            return digest
    return ""
