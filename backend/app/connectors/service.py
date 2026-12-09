from __future__ import annotations

import asyncio
import hashlib
import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.connectors.address_policy import (
    ConnectorAddressPolicy,
    ResolvedTarget,
)
from app.connectors.crypto import ConnectorCredentialCipher
from app.connectors.discovery import (
    ConnectorDiscovery,
    ConnectorDiscoveryClient,
)
from app.connectors.errors import ConnectorServiceError
from app.core.config import Settings
from app.db.models import (
    ConnectorCredentialRecord,
    ConnectorRecord,
    ConnectorTestRecord,
    ConnectorToolInvocationRecord,
)
from app.runtime.models import ExternalMcpServerConfig
from app.security.context import (
    current_actor,
    current_company,
    current_principal,
)

BUILTIN_CONNECTOR_ID = "superagent"
AUTH_METHODS = {"none", "personal_token"}
TOOL_NAME = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
BUILTIN_TEST_STATUSES = {
    "untested",
    "stale",
    "disabled",
    "available",
    "authorization_required",
    "unreachable",
    "protocol_error",
}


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


def _csv(value: str) -> tuple[str, ...]:
    return tuple(
        dict.fromkeys(
            item.strip()
            for item in value.split(",")
            if item.strip()
        )
    )


def _server_name(connector_id: str) -> str:
    digest = hashlib.sha256(connector_id.encode("utf-8")).hexdigest()[:12]
    return f"connector_{digest}"


@dataclass(frozen=True)
class PreparedConnectorRun:
    snapshots: tuple[dict[str, Any], ...]
    servers: tuple[ExternalMcpServerConfig, ...]


@dataclass(frozen=True)
class _PreparedTest:
    connector_id: str
    actor: str
    config_revision: int
    credential_version: int | None
    target: ResolvedTarget
    token: str | None = field(repr=False)


class ConnectorService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: Any,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.default_identity = settings.connector_identity.strip()
        self.admin_identity = settings.connector_admin_identity.strip()
        self.chat_allowlist = _csv(settings.connector_chat_allowlist)
        self.chat_required = _csv(settings.connector_chat_required)
        self.task_allowlist = _csv(settings.connector_task_allowlist)
        self.task_required = _csv(settings.connector_task_required)
        positive = {
            "CONNECTOR_CONNECT_TIMEOUT_SECONDS": (
                settings.connector_connect_timeout_seconds
            ),
            "CONNECTOR_READ_TIMEOUT_SECONDS": (
                settings.connector_read_timeout_seconds
            ),
            "CONNECTOR_MAX_RESPONSE_BYTES": (
                settings.connector_max_response_bytes
            ),
            "CONNECTOR_MAX_TOOLS": settings.connector_max_tools,
            "CONNECTOR_MAX_TOOL_DESCRIPTION_CHARS": (
                settings.connector_max_tool_description_chars
            ),
            "CONNECTOR_MAX_SCHEMA_BYTES": settings.connector_max_schema_bytes,
            "CONNECTOR_MAX_TOKEN_BYTES": settings.connector_max_token_bytes,
        }
        invalid = [
            name for name, value in positive.items() if value <= 0
        ]
        if invalid:
            raise ValueError(
                "connector settings must be positive: "
                + ", ".join(invalid)
            )
        if len(settings.connector_credential_key_version.strip()) > 32:
            raise ValueError(
                "CONNECTOR_CREDENTIAL_KEY_VERSION must not exceed 32 chars"
            )
        self.policy = ConnectorAddressPolicy(
            allowed_hosts=settings.connector_allowed_hosts,
            test_allowed_hosts=settings.connector_test_allowed_hosts,
            allow_loopback_http=settings.connector_allow_loopback_http,
        )
        self.cipher = ConnectorCredentialCipher(
            settings.connector_credential_key.get_secret_value(),
            settings.connector_credential_key_version,
        )
        self.discovery = ConnectorDiscoveryClient(
            connect_timeout_seconds=(
                settings.connector_connect_timeout_seconds
            ),
            read_timeout_seconds=settings.connector_read_timeout_seconds,
            max_response_bytes=settings.connector_max_response_bytes,
            max_tools=settings.connector_max_tools,
            max_description_chars=(
                settings.connector_max_tool_description_chars
            ),
            max_schema_bytes=settings.connector_max_schema_bytes,
        )
        if not self.default_identity or not self.admin_identity:
            raise ValueError(
                "connector identity and administrator identity must not be empty"
            )

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    def require_admin(self, actor: str | None = None) -> str:
        current = (actor or self.identity).strip()
        principal = current_principal()
        allowed = (
            principal is not None
            and principal.company_role == "admin"
        ) or (
            principal is None and current == self.admin_identity
        )
        if not allowed:
            raise ConnectorServiceError(
                403,
                "CONNECTOR_ADMIN_REQUIRED",
                "connector management requires the configured administrator",
            )
        return current

    async def list_connectors(self, actor: str | None = None) -> dict[str, Any]:
        current = (actor or self.identity).strip()
        rows = await asyncio.to_thread(self._list_sync, current)
        return {
            "connectors": [
                self._builtin_summary(current),
                *rows,
            ]
        }

    async def detail(
        self, connector_id: str, actor: str | None = None
    ) -> dict[str, Any]:
        current = (actor or self.identity).strip()
        if connector_id == BUILTIN_CONNECTOR_ID:
            return self._builtin_summary(current)
        return await asyncio.to_thread(
            self._detail_sync, connector_id, current
        )

    async def create(
        self,
        *,
        name: str,
        description: str,
        endpoint: str,
        auth_method: str,
        allowed_tools: list[str],
        actor: str | None = None,
    ) -> dict[str, Any]:
        current = self.require_admin(actor)
        normalized = self._validated_config(
            name=name,
            description=description,
            endpoint=endpoint,
            auth_method=auth_method,
            allowed_tools=allowed_tools,
        )
        target = await asyncio.to_thread(
            self.policy.resolve, normalized["endpoint"]
        )
        normalized["endpoint"] = target.url
        record_id = str(uuid.uuid4())
        await asyncio.to_thread(
            self._create_sync, record_id, current, normalized
        )
        return await self.detail(record_id, current)

    async def update(
        self,
        connector_id: str,
        *,
        name: str,
        description: str,
        endpoint: str,
        auth_method: str,
        allowed_tools: list[str],
        actor: str | None = None,
    ) -> dict[str, Any]:
        current = self.require_admin(actor)
        self._reject_reserved(connector_id)
        normalized = self._validated_config(
            name=name,
            description=description,
            endpoint=endpoint,
            auth_method=auth_method,
            allowed_tools=allowed_tools,
        )
        target = await asyncio.to_thread(
            self.policy.resolve, normalized["endpoint"]
        )
        normalized["endpoint"] = target.url
        await asyncio.to_thread(
            self._update_sync,
            connector_id,
            current,
            normalized,
        )
        return await self.detail(connector_id, current)

    async def set_enabled(
        self,
        connector_id: str,
        enabled: bool,
        actor: str | None = None,
    ) -> dict[str, Any]:
        current = self.require_admin(actor)
        self._reject_reserved(connector_id)
        await asyncio.to_thread(
            self._set_enabled_sync, connector_id, enabled
        )
        return await self.detail(connector_id, current)

    async def delete(
        self, connector_id: str, actor: str | None = None
    ) -> dict[str, Any]:
        current = self.require_admin(actor)
        self._reject_reserved(connector_id)
        return await asyncio.to_thread(
            self._delete_sync, connector_id, current
        )

    async def save_credential(
        self,
        connector_id: str,
        token: str,
        actor: str | None = None,
    ) -> dict[str, Any]:
        current = (actor or self.identity).strip()
        normalized = token.strip()
        if not normalized:
            raise ConnectorServiceError(
                422,
                "CONNECTOR_TOKEN_REQUIRED",
                "a personal token is required",
            )
        if len(normalized.encode("utf-8")) > (
            self.settings.connector_max_token_bytes
        ):
            raise ConnectorServiceError(
                422,
                "CONNECTOR_TOKEN_TOO_LONG",
                "the personal token exceeds the configured limit",
            )
        encrypted = self.cipher.encrypt(normalized)
        await asyncio.to_thread(
            self._save_credential_sync,
            connector_id,
            current,
            encrypted,
            self.cipher.key_version,
        )
        return await self.detail(connector_id, current)

    async def revoke_credential(
        self,
        connector_id: str,
        actor: str | None = None,
    ) -> dict[str, Any]:
        current = (actor or self.identity).strip()
        await asyncio.to_thread(
            self._revoke_credential_sync, connector_id, current
        )
        return await self.detail(connector_id, current)

    async def test(
        self,
        connector_id: str,
        actor: str | None = None,
    ) -> dict[str, Any]:
        current = (actor or self.identity).strip()
        self.require_admin(current)
        self._reject_reserved(connector_id)
        prepared = await asyncio.to_thread(
            self._prepare_test_sync, connector_id, current
        )
        result = await self.discovery.discover(
            prepared.target, prepared.token
        )
        await asyncio.to_thread(
            self._complete_test_sync, prepared, result
        )
        return await self.detail(connector_id, current)

    def prepare_chat_sync(
        self,
        database: Any,
        actor: str | None = None,
    ) -> PreparedConnectorRun:
        return self._prepare_runtime_sync(
            database,
            actor=(actor or self.identity).strip(),
            connector_ids=self.chat_allowlist,
            required_ids=self.chat_required,
        )

    def prepare_chat_for_agent_sync(
        self,
        database: Any,
        actor: str,
        bindings: list[dict[str, Any]],
    ) -> PreparedConnectorRun:
        connector_ids = tuple(
            str(item.get("connector_id") or "")
            for item in bindings
            if item.get("connector_id")
        )
        expected = {
            str(item["connector_id"]): {
                "allowed_tools": list(item.get("allowed_tools") or [])
            }
            for item in bindings
            if item.get("connector_id")
        }
        return self._prepare_runtime_sync(
            database,
            actor=actor,
            connector_ids=connector_ids,
            required_ids=connector_ids,
            expected_snapshots=expected,
        )

    def prepare_task_sync(
        self,
        database: Any,
        snapshots: list[dict[str, Any]],
    ) -> PreparedConnectorRun:
        connector_ids = tuple(
            str(item.get("connector_id") or "")
            for item in snapshots
            if item.get("connector_id")
        )
        required_ids = tuple(
            str(item["connector_id"])
            for item in snapshots
            if item.get("connector_id") and item.get("required")
        )
        expected = {
            str(item["connector_id"]): item
            for item in snapshots
            if item.get("connector_id")
        }
        return self._prepare_runtime_sync(
            database,
            actor=self.settings.task_identity.strip(),
            connector_ids=connector_ids,
            required_ids=required_ids,
            expected_snapshots=expected,
        )

    def task_snapshots_sync(
        self, database: Any
    ) -> list[dict[str, Any]]:
        prepared = self._prepare_runtime_sync(
            database,
            actor=self.settings.task_identity.strip(),
            connector_ids=self.task_allowlist,
            required_ids=(),
            allow_unavailable=True,
        )
        existing = {item["connector_id"]: item for item in prepared.snapshots}
        result: list[dict[str, Any]] = []
        for connector_id in self.task_allowlist:
            item = existing.get(connector_id)
            if item is not None:
                result.append(
                    {
                        **item,
                        "required": connector_id in self.task_required,
                    }
                )
                continue
            record = database.scalar(
                select(ConnectorRecord).where(
                    ConnectorRecord.id == connector_id,
                    ConnectorRecord.deleted_at.is_(None),
                )
            )
            result.append(
                {
                    "connector_id": (
                        record.id if record is not None else connector_id
                    ),
                    "name": (
                        record.name if record is not None else "Unavailable"
                    ),
                    "endpoint": (
                        record.endpoint if record is not None else None
                    ),
                    "auth_method": (
                        record.auth_method if record is not None else None
                    ),
                    "config_revision": (
                        record.config_revision if record is not None else 0
                    ),
                    "credential_version": None,
                    "allowed_tools": (
                        list(record.allowed_tools or [])
                        if record is not None
                        else []
                    ),
                    "required": connector_id in self.task_required,
                }
            )
        return result

    def task_snapshots_for_agent_sync(
        self,
        database: Any,
        actor: str,
        bindings: list[dict[str, Any]],
        stored_snapshots: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, Any]]:
        connector_ids = tuple(
            str(item.get("connector_id") or "")
            for item in bindings
            if item.get("connector_id")
        )
        stored = {
            str(item.get("connector_id")): item
            for item in (stored_snapshots or [])
            if isinstance(item, dict) and item.get("connector_id")
        }
        expected: dict[str, dict[str, Any]] = {}
        for item in bindings:
            connector_id = str(item.get("connector_id") or "")
            if not connector_id:
                continue
            expected_item: dict[str, Any] = {
                "connector_id": connector_id,
                "allowed_tools": list(item.get("allowed_tools") or []),
                "required": True,
            }
            if connector_id in stored:
                expected_item.update(
                    {
                        key: stored[connector_id].get(key)
                        for key in (
                            "endpoint",
                            "auth_method",
                            "config_revision",
                        )
                        if stored[connector_id].get(key) is not None
                    }
                )
            expected[connector_id] = expected_item
        if not connector_ids:
            return []
        prepared = self._prepare_runtime_sync(
            database,
            actor=actor,
            connector_ids=connector_ids,
            required_ids=connector_ids,
            expected_snapshots=expected,
        )
        return [
            {**item, "required": True}
            for item in prepared.snapshots
        ]

    def record_tool_event_sync(
        self,
        *,
        actor: str,
        servers: tuple[ExternalMcpServerConfig, ...],
        event: dict[str, Any],
        chat_run_id: str | None,
        task_run_id: str | None,
    ) -> None:
        by_id = {item.connector_id: item for item in servers}
        by_name = {item.server_name: item for item in servers}
        connector_id = str(event.get("connector_id") or "")
        server_name = str(event.get("server_name") or "")
        server = by_id.get(connector_id) or by_name.get(server_name)
        tool_name = str(event.get("tool_name") or "")
        if server is None or tool_name not in server.allowed_tools:
            return
        category = str(event.get("result_category") or "error").lower()
        if category not in {"success", "error", "denied"}:
            category = "error"
        with self.session_factory.begin() as database:
            database.add(
                ConnectorToolInvocationRecord(
                    connector_id=server.connector_id,
                    actor_identity=actor,
                    chat_run_id=chat_run_id,
                    task_run_id=task_run_id,
                    tool_name=tool_name,
                    result_category=category,
                    called_at=_utc_naive(),
                )
            )

    def _validated_config(
        self,
        *,
        name: str,
        description: str,
        endpoint: str,
        auth_method: str,
        allowed_tools: list[str],
    ) -> dict[str, Any]:
        normalized_name = name.strip()
        normalized_description = description.strip()
        if not normalized_name:
            raise ConnectorServiceError(
                422, "CONNECTOR_NAME_REQUIRED", "connector name is required"
            )
        if len(normalized_name) > 200:
            raise ConnectorServiceError(
                422,
                "CONNECTOR_NAME_TOO_LONG",
                "connector name exceeds 200 characters",
            )
        if len(normalized_description) > 1000:
            raise ConnectorServiceError(
                422,
                "CONNECTOR_DESCRIPTION_TOO_LONG",
                "connector description exceeds 1000 characters",
            )
        if "\x00" in normalized_name or "\x00" in normalized_description:
            raise ConnectorServiceError(
                422, "INVALID_CONNECTOR_TEXT", "connector text is invalid"
            )
        if auth_method not in AUTH_METHODS:
            raise ConnectorServiceError(
                422,
                "INVALID_AUTH_METHOD",
                "connector auth_method must be none or personal_token",
            )
        normalized_tools = tuple(dict.fromkeys(allowed_tools))
        if len(normalized_tools) > self.settings.connector_max_tools:
            raise ConnectorServiceError(
                422,
                "TOO_MANY_ALLOWED_TOOLS",
                "connector tool allowlist exceeds the configured limit",
            )
        for tool_name in normalized_tools:
            if not TOOL_NAME.fullmatch(tool_name):
                raise ConnectorServiceError(
                    422,
                    "INVALID_TOOL_NAME",
                    "connector tool names are invalid",
                )
        return {
            "name": normalized_name,
            "description": normalized_description,
            "endpoint": endpoint.strip(),
            "auth_method": auth_method,
            "allowed_tools": list(normalized_tools),
        }

    @staticmethod
    def _reject_reserved(connector_id: str) -> None:
        if connector_id == BUILTIN_CONNECTOR_ID:
            raise ConnectorServiceError(
                403,
                "CONNECTOR_RESERVED",
                "the internal SuperAgent MCP connector cannot be changed",
            )

    def _create_sync(
        self,
        connector_id: str,
        actor: str,
        config: dict[str, Any],
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            database.add(
                ConnectorRecord(
                    id=connector_id,
                    company_id=self.company_id,
                    name=config["name"],
                    description=config["description"],
                    protocol="streamable_http",
                    endpoint=config["endpoint"],
                    auth_method=config["auth_method"],
                    enabled=False,
                    allowed_tools=config["allowed_tools"],
                    config_revision=1,
                    created_by=actor,
                    deleted_by=None,
                    deleted_at=None,
                    created_at=now,
                    updated_at=now,
                )
            )

    def _update_sync(
        self,
        connector_id: str,
        actor: str,
        config: dict[str, Any],
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            record = self._connector_for_update(database, connector_id)
            security_changed = (
                record.endpoint != config["endpoint"]
                or record.auth_method != config["auth_method"]
            )
            record.name = config["name"]
            record.description = config["description"]
            record.endpoint = config["endpoint"]
            record.auth_method = config["auth_method"]
            record.allowed_tools = config["allowed_tools"]
            record.config_revision += 1
            record.updated_at = now
            if security_changed:
                self._revoke_all_credentials(
                    database, connector_id, now
                )

    def _set_enabled_sync(
        self, connector_id: str, enabled: bool
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            record = self._connector_for_update(database, connector_id)
            if record.enabled != enabled:
                record.enabled = enabled
                record.config_revision += 1
                record.updated_at = now

    def _delete_sync(
        self, connector_id: str, actor: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            record = self._connector_for_update(database, connector_id)
            record.enabled = False
            record.deleted_by = actor
            record.deleted_at = now
            record.config_revision += 1
            record.updated_at = now
            self._revoke_all_credentials(
                database, connector_id, now
            )
        return {
            "connector_id": connector_id,
            "deleted": True,
            "deleted_at": _iso_utc(now),
        }

    def _save_credential_sync(
        self,
        connector_id: str,
        actor: str,
        encrypted: str,
        key_version: str,
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            record = self._connector_for_update(database, connector_id)
            if record.auth_method != "personal_token":
                raise ConnectorServiceError(
                    409,
                    "CONNECTOR_TOKEN_NOT_REQUIRED",
                    "this connector does not use a personal token",
                )
            credential = database.scalar(
                select(ConnectorCredentialRecord)
                .where(
                    ConnectorCredentialRecord.connector_id == connector_id,
                    ConnectorCredentialRecord.owner_identity == actor,
                )
                .with_for_update()
            )
            if credential is None:
                credential = ConnectorCredentialRecord(
                    connector_id=connector_id,
                    owner_identity=actor,
                    secret_cipher=encrypted,
                    key_version=key_version,
                    credential_version=1,
                    account_label=None,
                    revoked_at=None,
                    created_at=now,
                    updated_at=now,
                )
                database.add(credential)
            else:
                credential.secret_cipher = encrypted
                credential.key_version = key_version
                credential.credential_version += 1
                credential.revoked_at = None
                credential.updated_at = now

    def _revoke_credential_sync(
        self, connector_id: str, actor: str
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            record = self._connector_for_update(database, connector_id)
            if record.auth_method != "personal_token":
                raise ConnectorServiceError(
                    409,
                    "CONNECTOR_TOKEN_NOT_REQUIRED",
                    "this connector does not use a personal token",
                )
            credential = database.scalar(
                select(ConnectorCredentialRecord)
                .where(
                    ConnectorCredentialRecord.connector_id == connector_id,
                    ConnectorCredentialRecord.owner_identity == actor,
                )
                .with_for_update()
            )
            if credential is None:
                return
            credential.secret_cipher = None
            credential.key_version = None
            credential.credential_version += 1
            credential.revoked_at = now
            credential.updated_at = now

    def _prepare_test_sync(
        self, connector_id: str, actor: str
    ) -> _PreparedTest:
        with self.session_factory() as database:
            record = self._load_connector(database, connector_id)
            if not record.enabled:
                raise ConnectorServiceError(
                    409,
                    "CONNECTOR_DISABLED",
                    "enable the connector before testing it",
                )
            token: str | None = None
            credential_version: int | None = None
            if record.auth_method == "personal_token":
                credential = database.scalar(
                    select(ConnectorCredentialRecord).where(
                        ConnectorCredentialRecord.connector_id
                        == connector_id,
                        ConnectorCredentialRecord.owner_identity == actor,
                    )
                )
                if (
                    credential is None
                    or credential.revoked_at is not None
                    or not credential.secret_cipher
                ):
                    raise ConnectorServiceError(
                        409,
                        "CONNECTOR_AUTHORIZATION_REQUIRED",
                        "save a personal token before testing this connector",
                    )
                credential_version = credential.credential_version
                token = self.cipher.decrypt(
                    credential.secret_cipher,
                    credential.key_version,
                )
            target = self.policy.resolve(record.endpoint)
            return _PreparedTest(
                connector_id=connector_id,
                actor=actor,
                config_revision=record.config_revision,
                credential_version=credential_version,
                target=target,
                token=token,
            )

    def _complete_test_sync(
        self,
        prepared: _PreparedTest,
        result: ConnectorDiscovery,
    ) -> None:
        now = _utc_naive()
        with self.session_factory.begin() as database:
            record = self._load_connector(
                database, prepared.connector_id, for_update=True
            )
            credential = database.scalar(
                select(ConnectorCredentialRecord).where(
                    ConnectorCredentialRecord.connector_id
                    == prepared.connector_id,
                    ConnectorCredentialRecord.owner_identity
                    == prepared.actor,
                )
            )
            current_credential_version = (
                credential.credential_version
                if record.auth_method == "personal_token"
                and credential is not None
                and credential.revoked_at is None
                and credential.secret_cipher
                else None
            )
            if (
                record.config_revision != prepared.config_revision
                or current_credential_version
                != prepared.credential_version
            ):
                return
            test = database.scalar(
                select(ConnectorTestRecord)
                .where(
                    ConnectorTestRecord.connector_id
                    == prepared.connector_id,
                    ConnectorTestRecord.actor_identity == prepared.actor,
                )
                .with_for_update()
            )
            if test is None:
                test = ConnectorTestRecord(
                    connector_id=prepared.connector_id,
                    actor_identity=prepared.actor,
                    config_revision=prepared.config_revision,
                    credential_version=prepared.credential_version,
                    status=result.status,
                    checked_at=now,
                    discovered_tools=list(result.tools),
                    tool_count=len(result.tools),
                    sdk_version=result.sdk_version,
                    protocol_version=result.protocol_version,
                    server_name=result.server_name,
                    server_version=result.server_version,
                    error_category=result.error_category,
                )
                database.add(test)
            else:
                test.config_revision = prepared.config_revision
                test.credential_version = prepared.credential_version
                test.status = result.status
                test.checked_at = now
                test.discovered_tools = list(result.tools)
                test.tool_count = len(result.tools)
                test.sdk_version = result.sdk_version
                test.protocol_version = result.protocol_version
                test.server_name = result.server_name
                test.server_version = result.server_version
                test.error_category = result.error_category

    def _list_sync(self, actor: str) -> list[dict[str, Any]]:
        with self.session_factory() as database:
            records = list(
                database.scalars(
                    select(ConnectorRecord)
                    .where(ConnectorRecord.deleted_at.is_(None))
                    .order_by(
                        ConnectorRecord.updated_at.desc(),
                        ConnectorRecord.id.desc(),
                    )
                )
            )
            return [
                self._summary_from_database(database, record, actor)
                for record in records
            ]

    def _detail_sync(
        self, connector_id: str, actor: str
    ) -> dict[str, Any]:
        with self.session_factory() as database:
            record = self._load_connector(database, connector_id)
            return self._summary_from_database(
                database, record, actor, detail=True
            )

    def _summary_from_database(
        self,
        database: Any,
        record: ConnectorRecord,
        actor: str,
        *,
        detail: bool = False,
    ) -> dict[str, Any]:
        credential = database.scalar(
            select(ConnectorCredentialRecord).where(
                ConnectorCredentialRecord.connector_id == record.id,
                ConnectorCredentialRecord.owner_identity == actor,
            )
        )
        test = database.scalar(
            select(ConnectorTestRecord).where(
                ConnectorTestRecord.connector_id == record.id,
                ConnectorTestRecord.actor_identity == actor,
            )
        )
        credential_version = (
            credential.credential_version
            if record.auth_method == "personal_token"
            and credential is not None
            and credential.revoked_at is None
            and credential.secret_cipher
            else None
        )
        authorized = (
            record.auth_method == "none"
            or credential_version is not None
        )
        if not record.enabled:
            test_status = "disabled"
        elif test is None:
            test_status = "untested"
        elif (
            test.config_revision != record.config_revision
            or test.credential_version != credential_version
        ):
            test_status = "stale"
        elif test.status not in BUILTIN_TEST_STATUSES:
            test_status = "protocol_error"
        else:
            test_status = test.status
        discovered = (
            list(test.discovered_tools or [])
            if test is not None and test_status == "available"
            else []
        )
        allowed = list(record.allowed_tools or [])
        available = [
            item
            for item in discovered
            if item.get("name") in allowed
        ]
        admin = actor == self.admin_identity
        payload: dict[str, Any] = {
            "connector_id": record.id,
            "name": record.name,
            "description": record.description,
            "protocol": record.protocol,
            "endpoint": record.endpoint if admin else None,
            "auth_method": record.auth_method,
            "enabled": record.enabled,
            "authorized": authorized,
            "credential_state": (
                "not_required"
                if record.auth_method == "none"
                else "configured_unverified"
                if credential_version is not None
                else "revoked"
                if credential is not None
                and credential.revoked_at is not None
                else "missing"
            ),
            "credential_version": credential_version if admin else None,
            "config_revision": record.config_revision,
            "test_status": test_status,
            "tested_at": (
                _iso_utc(test.checked_at) if test is not None else None
            ),
            "test_error_category": (
                test.error_category if test is not None else None
            ),
            "allowed_tools": allowed,
            "available_tools": available,
            "usable_tool_count": len(available),
            "discovered_tools": discovered if admin else [],
            "sdk_version": test.sdk_version if test else None,
            "protocol_version": test.protocol_version if test else None,
            "server_name": test.server_name if test else None,
            "server_version": test.server_version if test else None,
            "is_builtin": False,
            "created_at": _iso_utc(record.created_at),
            "updated_at": _iso_utc(record.updated_at),
        }
        if detail:
            invocations = list(
                database.scalars(
                    select(ConnectorToolInvocationRecord)
                    .where(
                        ConnectorToolInvocationRecord.connector_id
                        == record.id,
                        ConnectorToolInvocationRecord.actor_identity
                        == actor,
                    )
                    .order_by(
                        ConnectorToolInvocationRecord.called_at.desc(),
                        ConnectorToolInvocationRecord.id.desc(),
                    )
                    .limit(20)
                )
            )
            payload["recent_invocations"] = [
                {
                    "tool_name": item.tool_name,
                    "result_category": item.result_category,
                    "chat_run_id": item.chat_run_id,
                    "task_run_id": item.task_run_id,
                    "called_at": _iso_utc(item.called_at),
                }
                for item in invocations
            ]
        return payload

    @staticmethod
    def _builtin_summary(actor: str) -> dict[str, Any]:
        return {
            "connector_id": BUILTIN_CONNECTOR_ID,
            "name": "SuperAgent 平台 MCP",
            "description": (
                "平台内部任务草案与任务查询工具；由 Chat Run 的短期授权保护，"
                "不能由外部 Connector 覆盖。"
            ),
            "protocol": "streamable_http",
            "endpoint": None,
            "auth_method": "none",
            "enabled": True,
            "authorized": True,
            "credential_state": "not_required",
            "credential_version": None,
            "config_revision": 1,
            "test_status": "untested",
            "tested_at": None,
            "test_error_category": None,
            "allowed_tools": [
                "prepare_task",
                "create_task",
                "list_tasks",
                "get_task",
            ],
            "available_tools": [],
            "usable_tool_count": 0,
            "discovered_tools": [],
            "sdk_version": None,
            "protocol_version": None,
            "server_name": "superagent-platform",
            "server_version": None,
            "is_builtin": True,
            "created_at": None,
            "updated_at": None,
            "recent_invocations": [],
        }

    def _prepare_runtime_sync(
        self,
        database: Any,
        *,
        actor: str,
        connector_ids: tuple[str, ...],
        required_ids: tuple[str, ...],
        expected_snapshots: dict[str, dict[str, Any]] | None = None,
        allow_unavailable: bool = False,
    ) -> PreparedConnectorRun:
        expected_snapshots = expected_snapshots or {}
        required = set(required_ids)
        snapshots: list[dict[str, Any]] = []
        servers: list[ExternalMcpServerConfig] = []
        for connector_id in connector_ids:
            if connector_id == BUILTIN_CONNECTOR_ID:
                raise ConnectorServiceError(
                    409,
                    "CONNECTOR_RESERVED",
                    "the internal connector cannot be added as an external connector",
                )
            record = database.scalar(
                select(ConnectorRecord).where(
                    ConnectorRecord.id == connector_id,
                    ConnectorRecord.deleted_at.is_(None),
                )
            )
            expected = expected_snapshots.get(connector_id)
            if record is None or not record.enabled:
                self._unavailable(
                    connector_id,
                    connector_id in required,
                    "CONNECTOR_UNAVAILABLE",
                    "a configured connector is missing or disabled",
                )
                continue
            try:
                self.policy.resolve(record.endpoint)
            except ConnectorServiceError:
                if connector_id in required:
                    raise
                continue
            if expected is not None and (
                record.endpoint != expected.get("endpoint")
                or record.auth_method != expected.get("auth_method")
            ):
                raise ConnectorServiceError(
                    409,
                    "CONNECTOR_CONFIG_CHANGED",
                    "the connector endpoint or authentication method changed; "
                    "confirm the task input again",
                )
            credential_version: int | None = None
            token: str | None = None
            if record.auth_method == "personal_token":
                credential = database.scalar(
                    select(ConnectorCredentialRecord).where(
                        ConnectorCredentialRecord.connector_id
                        == connector_id,
                        ConnectorCredentialRecord.owner_identity == actor,
                    )
                )
                if (
                    credential is None
                    or credential.revoked_at is not None
                    or not credential.secret_cipher
                ):
                    self._unavailable(
                        connector_id,
                        connector_id in required,
                        "CONNECTOR_AUTHORIZATION_REQUIRED",
                        "a configured connector requires authorization",
                    )
                    continue
                credential_version = credential.credential_version
                try:
                    token = self.cipher.decrypt(
                        credential.secret_cipher,
                        credential.key_version,
                    )
                except ConnectorServiceError:
                    self._unavailable(
                        connector_id,
                        connector_id in required,
                        "CONNECTOR_CREDENTIAL_UNAVAILABLE",
                        "a configured connector credential cannot be used",
                    )
                    continue
            test = database.scalar(
                select(ConnectorTestRecord).where(
                    ConnectorTestRecord.connector_id == connector_id,
                    ConnectorTestRecord.actor_identity == actor,
                )
            )
            if (
                test is None
                or test.status != "available"
                or test.config_revision != record.config_revision
                or test.credential_version != credential_version
            ):
                self._unavailable(
                    connector_id,
                    connector_id in required,
                    "CONNECTOR_NOT_TESTED",
                    "a configured connector has no current successful discovery",
                )
                continue
            discovered_names = {
                str(item.get("name"))
                for item in (test.discovered_tools or [])
            }
            allowed = set(record.allowed_tools or []) & discovered_names
            if expected is not None:
                allowed &= set(expected.get("allowed_tools") or [])
            ordered_allowed = [
                item
                for item in (record.allowed_tools or [])
                if item in allowed
            ]
            if not ordered_allowed:
                self._unavailable(
                    connector_id,
                    connector_id in required,
                    "CONNECTOR_NO_USABLE_TOOLS",
                    "a configured connector has no allowed discovered tools",
                )
                continue
            snapshots.append(
                {
                    "connector_id": record.id,
                    "name": record.name,
                    "endpoint": record.endpoint,
                    "auth_method": record.auth_method,
                    "config_revision": record.config_revision,
                    "credential_version": credential_version,
                    "allowed_tools": ordered_allowed,
                }
            )
            servers.append(
                ExternalMcpServerConfig(
                    connector_id=record.id,
                    display_name=record.name,
                    server_name=_server_name(record.id),
                    url=record.endpoint,
                    token=token,
                    allowed_tools=tuple(ordered_allowed),
                )
            )
        if allow_unavailable:
            return PreparedConnectorRun((), ())
        return PreparedConnectorRun(
            snapshots=tuple(snapshots),
            servers=tuple(servers),
        )

    @staticmethod
    def _unavailable(
        connector_id: str,
        required: bool,
        code: str,
        message: str,
    ) -> None:
        if required:
            raise ConnectorServiceError(409, code, message)

    @staticmethod
    def _connector_for_update(
        database: Any, connector_id: str
    ) -> ConnectorRecord:
        record = database.scalar(
            select(ConnectorRecord)
            .where(
                ConnectorRecord.id == connector_id,
                ConnectorRecord.deleted_at.is_(None),
            )
            .with_for_update()
        )
        if record is None:
            raise ConnectorServiceError(
                404,
                "CONNECTOR_NOT_FOUND",
                "connector not found",
            )
        return record

    @staticmethod
    def _load_connector(
        database: Any,
        connector_id: str,
        *,
        for_update: bool = False,
    ) -> ConnectorRecord:
        query = select(ConnectorRecord).where(
            ConnectorRecord.id == connector_id,
            ConnectorRecord.deleted_at.is_(None),
        )
        if for_update:
            query = query.with_for_update()
        record = database.scalar(query)
        if record is None:
            raise ConnectorServiceError(
                404,
                "CONNECTOR_NOT_FOUND",
                "connector not found",
            )
        return record

    @staticmethod
    def _revoke_all_credentials(
        database: Any,
        connector_id: str,
        now: datetime,
    ) -> None:
        credentials = list(
            database.scalars(
                select(ConnectorCredentialRecord)
                .where(
                    ConnectorCredentialRecord.connector_id
                    == connector_id
                )
                .with_for_update()
            )
        )
        for credential in credentials:
            credential.secret_cipher = None
            credential.key_version = None
            credential.credential_version += 1
            credential.revoked_at = now
            credential.updated_at = now
