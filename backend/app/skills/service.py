from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.core.config import Settings
from app.db.models import SkillRecord
from app.security.context import current_actor, current_company
from app.skills.errors import SkillServiceError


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


class SkillService:
    def __init__(self, *, settings: Settings, session_factory: Any) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self.default_identity = settings.chat_identity.strip()
        if not self.default_identity:
            raise ValueError("skill identity must not be empty")

    @property
    def identity(self) -> str:
        return current_actor(self.default_identity)

    @property
    def company_id(self) -> str | None:
        return current_company()

    async def create(
        self, *, name: str, description: str, content: str
    ) -> dict[str, Any]:
        normalized = self._validate(name, description, content)
        return await asyncio.to_thread(self._create_sync, *normalized)

    async def list(self) -> dict[str, Any]:
        rows = await asyncio.to_thread(self._list_sync)
        return {"skills": rows}

    async def get(self, skill_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._get_sync, skill_id)

    async def update(
        self,
        skill_id: str,
        *,
        name: str,
        description: str,
        content: str,
    ) -> dict[str, Any]:
        normalized = self._validate(name, description, content)
        return await asyncio.to_thread(
            self._update_sync, skill_id, *normalized
        )

    async def delete(self, skill_id: str) -> dict[str, Any]:
        return await asyncio.to_thread(self._delete_sync, skill_id)

    def _validate(
        self, name: str, description: str, content: str
    ) -> tuple[str, str, str]:
        normalized_name = name.strip()
        normalized_description = description.strip()
        if not normalized_name:
            raise SkillServiceError(
                422, "SKILL_NAME_REQUIRED", "skill name is required"
            )
        if len(normalized_name) > self.settings.skill_max_name_chars:
            raise SkillServiceError(
                422,
                "SKILL_NAME_TOO_LONG",
                "skill name exceeds the configured limit",
            )
        if (
            len(normalized_description)
            > self.settings.skill_max_description_chars
        ):
            raise SkillServiceError(
                422,
                "SKILL_DESCRIPTION_TOO_LONG",
                "skill description exceeds the configured limit",
            )
        if not content.strip():
            raise SkillServiceError(
                422, "SKILL_CONTENT_REQUIRED", "skill content is required"
            )
        if (
            len(content.encode("utf-8"))
            > self.settings.skill_max_content_bytes
        ):
            raise SkillServiceError(
                422,
                "SKILL_CONTENT_TOO_LONG",
                "skill content exceeds the configured limit",
            )
        return normalized_name, normalized_description, content

    def _create_sync(
        self, name: str, description: str, content: str
    ) -> dict[str, Any]:
        now = _utc_naive()
        record = SkillRecord(
            id=str(uuid.uuid4()),
            company_id=self.company_id,
            owner_identity=self.identity,
            name=name,
            description=description,
            content=content,
            created_by=self.identity,
            updated_by=self.identity,
            deleted_by=None,
            deleted_at=None,
            created_at=now,
            updated_at=now,
        )
        with self.session_factory.begin() as database:
            database.add(record)
        return self._detail_payload(record)

    def _list_sync(self) -> list[dict[str, Any]]:
        with self.session_factory() as database:
            records = list(
                database.scalars(
                    select(SkillRecord)
                    .where(
                        SkillRecord.owner_identity == self.identity,
                        SkillRecord.deleted_at.is_(None),
                    )
                    .order_by(
                        SkillRecord.updated_at.desc(),
                        SkillRecord.id.desc(),
                    )
                )
            )
        return [self._summary_payload(record) for record in records]

    def _find_sync(self, database: Any, skill_id: str) -> SkillRecord:
        record = database.scalar(
            select(SkillRecord).where(
                SkillRecord.id == skill_id,
                SkillRecord.owner_identity == self.identity,
                SkillRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            raise SkillServiceError(
                404, "SKILL_NOT_FOUND", "skill not found"
            )
        return record

    def _get_sync(self, skill_id: str) -> dict[str, Any]:
        with self.session_factory() as database:
            return self._detail_payload(self._find_sync(database, skill_id))

    def _update_sync(
        self,
        skill_id: str,
        name: str,
        description: str,
        content: str,
    ) -> dict[str, Any]:
        with self.session_factory.begin() as database:
            record = self._find_sync(database, skill_id)
            record.name = name
            record.description = description
            record.content = content
            record.updated_by = self.identity
            record.updated_at = _utc_naive()
            payload = self._detail_payload(record)
        return payload

    def _delete_sync(self, skill_id: str) -> dict[str, Any]:
        with self.session_factory.begin() as database:
            record = self._find_sync(database, skill_id)
            now = _utc_naive()
            record.deleted_at = now
            record.deleted_by = self.identity
            record.updated_by = self.identity
            record.updated_at = now
        return {
            "skill_id": skill_id,
            "deleted": True,
            "deleted_at": _iso_utc(now),
        }

    @staticmethod
    def _summary_payload(record: SkillRecord) -> dict[str, Any]:
        return {
            "skill_id": record.id,
            "name": record.name,
            "description": record.description,
            "created_at": _iso_utc(record.created_at),
            "updated_at": _iso_utc(record.updated_at),
        }

    @staticmethod
    def _detail_payload(record: SkillRecord) -> dict[str, Any]:
        return {
            **SkillService._summary_payload(record),
            "content": record.content,
        }
