from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from sqlalchemy import func, select, update

from app.core.config import Settings
from app.db.models import (
    AuthSessionRecord,
    CompanyRecord,
    SecurityAuditRecord,
    UserRecord,
)
from app.security.context import Principal, current_request_id
from app.security.errors import AuthServiceError
from app.security.passwords import hash_password, verify_password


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


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _csrf(token: str) -> str:
    return hmac.new(
        token.encode("utf-8"),
        b"superagent-csrf-v1",
        hashlib.sha256,
    ).hexdigest()


def normalize_username(value: str) -> str:
    normalized = value.strip().casefold()
    if not normalized or len(normalized) > 64:
        raise ValueError("username must contain 1 to 64 characters")
    if any(char.isspace() for char in normalized):
        raise ValueError("username must not contain whitespace")
    if "\x00" in normalized:
        raise ValueError("username must not contain NUL")
    return normalized


def normalize_company_slug(value: str) -> str:
    normalized = value.strip().casefold()
    if not normalized or len(normalized) > 64:
        raise ValueError("company slug must contain 1 to 64 characters")
    if any(
        not (char.isalnum() or char in {"-", "_"})
        for char in normalized
    ):
        raise ValueError("company slug contains unsupported characters")
    return normalized


@dataclass(frozen=True)
class LoginResult:
    token: str
    principal: Principal
    csrf_token: str
    expires_at: datetime


class AuthService:
    def __init__(
        self,
        *,
        settings: Settings,
        session_factory: Any,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.settings = settings
        self.session_factory = session_factory
        self._failures: dict[str, tuple[int, float]] = {}
        self._failure_lock = threading.Lock()
        self.clock = clock or _utc_naive
        if settings.auth_session_absolute_seconds <= 0:
            raise ValueError("AUTH_SESSION_ABSOLUTE_SECONDS must be positive")
        if settings.auth_session_idle_seconds <= 0:
            raise ValueError("AUTH_SESSION_IDLE_SECONDS must be positive")
        if settings.auth_login_max_failures <= 0:
            raise ValueError("AUTH_LOGIN_MAX_FAILURES must be positive")
        self.allowed_origins = {
            item.strip().rstrip("/")
            for item in settings.auth_allowed_origins.split(",")
            if item.strip()
        }

    def _now(self) -> datetime:
        value = self.clock()
        return (
            value.replace(tzinfo=None)
            if value.tzinfo is not None
            else value
        )

    def origin_allowed(self, origin: str | None) -> bool:
        if not self.settings.auth_require_origin and not origin:
            return True
        if not origin:
            return False
        return origin.rstrip("/") in self.allowed_origins

    def check_csrf(self, token: str, supplied: str | None) -> bool:
        if not self.settings.auth_require_csrf:
            return True
        return bool(
            supplied
            and hmac.compare_digest(_csrf(token), supplied.strip())
        )

    def csrf_for(self, token: str) -> str:
        return _csrf(token)

    def _rate_key(
        self, company: str, username: str, client_key: str
    ) -> str:
        return f"{company}\x00{username}\x00{client_key}"

    def _is_locked(self, key: str) -> bool:
        now = time.monotonic()
        with self._failure_lock:
            failures, locked_until = self._failures.get(key, (0, 0.0))
            if locked_until > now:
                return True
            if locked_until and locked_until <= now:
                self._failures.pop(key, None)
            return failures >= self.settings.auth_login_max_failures

    def _record_failure(self, key: str) -> None:
        now = time.monotonic()
        with self._failure_lock:
            failures, locked_until = self._failures.get(key, (0, 0.0))
            failures += 1
            if failures >= self.settings.auth_login_max_failures:
                locked_until = now + self.settings.auth_login_lock_seconds
            self._failures[key] = (failures, locked_until)
            if len(self._failures) > self.settings.auth_max_failed_attempts:
                stale = [
                    item
                    for item, (_count, until) in self._failures.items()
                    if until <= now
                ]
                for item in stale:
                    self._failures.pop(item, None)

    def _clear_failure(self, key: str) -> None:
        with self._failure_lock:
            self._failures.pop(key, None)

    def login(
        self,
        *,
        organization: str,
        username: str,
        password: str,
        client_key: str,
    ) -> LoginResult:
        try:
            company_slug = normalize_company_slug(organization)
            normalized_username = normalize_username(username)
        except ValueError as exc:
            raise AuthServiceError(
                401, "AUTHENTICATION_FAILED", "invalid credentials"
            ) from exc
        rate_key = self._rate_key(
            company_slug, normalized_username, client_key
        )
        if self._is_locked(rate_key):
            raise AuthServiceError(
                429,
                "LOGIN_RATE_LIMITED",
                "too many failed login attempts",
            )
        now = self._now()
        token = secrets.token_urlsafe(48)
        with self.session_factory.begin() as database:
            row = database.execute(
                select(CompanyRecord, UserRecord)
                .join(UserRecord, UserRecord.company_id == CompanyRecord.id)
                .where(
                    CompanyRecord.slug == company_slug,
                    UserRecord.username_normalized
                    == normalized_username,
                )
            ).first()
            valid = bool(
                row
                and row.CompanyRecord.status == "active"
                and row.UserRecord.status == "active"
                and verify_password(
                    password, row.UserRecord.password_hash
                )
            )
            if not valid:
                self._record_failure(rate_key)
                raise AuthServiceError(
                    401,
                    "AUTHENTICATION_FAILED",
                    "invalid credentials",
                )
            company, user = row.CompanyRecord, row.UserRecord
            database.execute(
                update(AuthSessionRecord)
                .where(
                    AuthSessionRecord.user_id == user.id,
                    AuthSessionRecord.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
            session_id = str(uuid.uuid4())
            expires_at = now + timedelta(
                seconds=self.settings.auth_session_absolute_seconds
            )
            database.add(
                AuthSessionRecord(
                    id=session_id,
                    token_digest=_digest(token),
                    company_id=company.id,
                    user_id=user.id,
                    auth_version=user.auth_version,
                    created_at=now,
                    last_activity_at=now,
                    expires_at=expires_at,
                    revoked_at=None,
                )
            )
            principal = self._principal(company, user, session_id)
        self._clear_failure(rate_key)
        self.audit(
            principal,
            action="auth.login",
            resource_type="auth_session",
            resource_id=principal.session_id,
            result_category="success",
        )
        return LoginResult(
            token=token,
            principal=principal,
            csrf_token=_csrf(token),
            expires_at=expires_at,
        )

    def validate_session(
        self, token: str, *, touch: bool = True
    ) -> Principal | None:
        if not token or len(token) > 512:
            return None
        now = self._now()
        with self.session_factory.begin() as database:
            row = database.execute(
                select(AuthSessionRecord, UserRecord, CompanyRecord)
                .join(UserRecord, UserRecord.id == AuthSessionRecord.user_id)
                .join(
                    CompanyRecord,
                    CompanyRecord.id == AuthSessionRecord.company_id,
                )
                .where(
                    AuthSessionRecord.token_digest == _digest(token)
                )
                .with_for_update()
            ).first()
            if row is None:
                return None
            session, user, company = (
                row.AuthSessionRecord,
                row.UserRecord,
                row.CompanyRecord,
            )
            if (
                session.revoked_at is not None
                or session.auth_version != user.auth_version
                or user.status != "active"
                or company.status != "active"
                or session.expires_at <= now
                or session.last_activity_at
                + timedelta(
                    seconds=self.settings.auth_session_idle_seconds
                )
                <= now
            ):
                if session.revoked_at is None:
                    session.revoked_at = now
                return None
            if touch:
                session.last_activity_at = now
            return self._principal(company, user, session.id)

    def logout(self, principal: Principal) -> None:
        with self.session_factory.begin() as database:
            session = database.get(AuthSessionRecord, principal.session_id)
            if session is not None and session.revoked_at is None:
                session.revoked_at = self._now()
        self.audit(
            principal,
            action="auth.logout",
            resource_type="auth_session",
            resource_id=principal.session_id,
            result_category="success",
        )

    def me(self, principal: Principal, token: str) -> dict[str, Any]:
        with self.session_factory() as database:
            user = database.get(UserRecord, principal.user_id)
            company = database.get(CompanyRecord, principal.company_id)
            session = database.get(
                AuthSessionRecord, principal.session_id
            )
        if user is None or company is None:
            raise AuthServiceError(
                401, "AUTHENTICATION_REQUIRED", "login is required"
            )
        return {
            "user": self._user_payload(user),
            "company": self._company_payload(company),
            "csrf_token": _csrf(token),
            "session_expires_at": _iso(
                session.expires_at if session is not None else None
            ),
        }

    def change_password(
        self,
        principal: Principal,
        *,
        current_password: str,
        new_password: str,
    ) -> None:
        try:
            replacement = hash_password(new_password)
        except ValueError as exc:
            raise AuthServiceError(
                422, "INVALID_PASSWORD", str(exc)
            ) from exc
        now = self._now()
        with self.session_factory.begin() as database:
            user = database.scalar(
                select(UserRecord)
                .where(
                    UserRecord.id == principal.user_id,
                    UserRecord.company_id == principal.company_id,
                )
                .with_for_update()
            )
            if user is None or not verify_password(
                current_password, user.password_hash
            ):
                raise AuthServiceError(
                    401,
                    "CURRENT_PASSWORD_INVALID",
                    "current password is invalid",
                )
            user.password_hash = replacement
            user.auth_version += 1
            user.updated_at = now
            database.execute(
                update(AuthSessionRecord)
                .where(
                    AuthSessionRecord.user_id == user.id,
                    AuthSessionRecord.revoked_at.is_(None),
                )
                .values(revoked_at=now)
            )
        self.audit(
            principal,
            action="auth.password.change",
            resource_type="user",
            resource_id=principal.user_id,
            result_category="success",
        )

    def list_users(self, principal: Principal) -> dict[str, Any]:
        self._require_admin(principal)
        with self.session_factory() as database:
            users = list(
                database.scalars(
                    select(UserRecord)
                    .where(UserRecord.company_id == principal.company_id)
                    .order_by(
                        UserRecord.created_at.asc(), UserRecord.id.asc()
                    )
                )
            )
        return {"users": [self._user_payload(user) for user in users]}

    def directory(self, principal: Principal) -> dict[str, Any]:
        with self.session_factory() as database:
            users = list(
                database.scalars(
                    select(UserRecord)
                    .where(
                        UserRecord.company_id == principal.company_id,
                        UserRecord.status == "active",
                    )
                    .order_by(
                        UserRecord.display_name.asc(),
                        UserRecord.id.asc(),
                    )
                )
            )
        return {
            "users": [
                {
                    "user_id": user.id,
                    "display_name": user.display_name,
                    "username": user.username_normalized,
                }
                for user in users
            ]
        }

    def create_user(
        self,
        principal: Principal,
        *,
        username: str,
        display_name: str,
        password: str,
        company_role: str,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        normalized = self._valid_user_fields(
            username=username,
            display_name=display_name,
            company_role=company_role,
        )
        try:
            password_hash = hash_password(password)
        except ValueError as exc:
            raise AuthServiceError(
                422, "INVALID_PASSWORD", str(exc)
            ) from exc
        now = self._now()
        user = UserRecord(
            id=str(uuid.uuid4()),
            company_id=principal.company_id,
            username_normalized=normalized["username"],
            display_name=normalized["display_name"],
            password_hash=password_hash,
            company_role=normalized["company_role"],
            status="active",
            auth_version=1,
            created_at=now,
            updated_at=now,
        )
        try:
            with self.session_factory.begin() as database:
                database.add(user)
        except Exception as exc:
            if "uq_users_company_username" in str(exc):
                raise AuthServiceError(
                    409,
                    "USERNAME_TAKEN",
                    "username is already used in this company",
                ) from exc
            raise
        self.audit(
            principal,
            action="admin.user.create",
            resource_type="user",
            resource_id=user.id,
            result_category="success",
        )
        return self._user_payload(user)

    def update_user(
        self,
        principal: Principal,
        user_id: str,
        *,
        expected_version: int,
        display_name: str | None,
        company_role: str | None,
        status: str | None,
        password: str | None,
    ) -> dict[str, Any]:
        self._require_admin(principal)
        if company_role is not None and company_role not in {
            "admin",
            "member",
        }:
            raise AuthServiceError(
                422, "INVALID_COMPANY_ROLE", "company role is invalid"
            )
        if status is not None and status not in {"active", "disabled"}:
            raise AuthServiceError(
                422, "INVALID_USER_STATUS", "user status is invalid"
            )
        password_hash = None
        if password is not None:
            try:
                password_hash = hash_password(password)
            except ValueError as exc:
                raise AuthServiceError(
                    422, "INVALID_PASSWORD", str(exc)
                ) from exc
        now = self._now()
        with self.session_factory.begin() as database:
            company = database.scalar(
                select(CompanyRecord)
                .where(CompanyRecord.id == principal.company_id)
                .with_for_update()
            )
            if company is None:
                raise AuthServiceError(
                    404, "USER_NOT_FOUND", "user not found"
                )
            user = database.scalar(
                select(UserRecord)
                .where(
                    UserRecord.id == user_id,
                    UserRecord.company_id == principal.company_id,
                )
                .with_for_update()
            )
            if user is None:
                raise AuthServiceError(
                    404, "USER_NOT_FOUND", "user not found"
                )
            if user.auth_version != expected_version:
                raise AuthServiceError(
                    409,
                    "VERSION_CONFLICT",
                    "user was changed by another request",
                )
            next_role = company_role or user.company_role
            next_status = status or user.status
            if user.company_role == "admin" and (
                next_role != "admin" or next_status != "active"
            ):
                other_admins = database.scalar(
                    select(func.count(UserRecord.id)).where(
                        UserRecord.company_id == principal.company_id,
                        UserRecord.id != user.id,
                        UserRecord.company_role == "admin",
                        UserRecord.status == "active",
                    )
                )
                if not other_admins:
                    raise AuthServiceError(
                        409,
                        "LAST_ADMIN_REQUIRED",
                        "at least one active administrator is required",
                    )
            changed = False
            if display_name is not None:
                normalized_name = display_name.strip()
                if not normalized_name or len(normalized_name) > 100:
                    raise AuthServiceError(
                        422,
                        "INVALID_DISPLAY_NAME",
                        "display name must contain 1 to 100 characters",
                    )
                if user.display_name != normalized_name:
                    user.display_name = normalized_name
                    changed = True
            if user.company_role != next_role:
                user.company_role = next_role
                changed = True
            if user.status != next_status:
                user.status = next_status
                changed = True
            if password_hash is not None:
                user.password_hash = password_hash
                changed = True
            if changed:
                user.auth_version += 1
                user.updated_at = now
                if next_status != "active" or next_role != "admin":
                    database.execute(
                        update(AuthSessionRecord)
                        .where(
                            AuthSessionRecord.user_id == user.id,
                            AuthSessionRecord.revoked_at.is_(None),
                        )
                        .values(revoked_at=now)
                    )
            payload = self._user_payload(user)
        self.audit(
            principal,
            action="admin.user.update",
            resource_type="user",
            resource_id=user_id,
            result_category="success",
        )
        return payload

    def bootstrap(
        self,
        *,
        company_slug: str,
        company_name: str,
        username: str,
        display_name: str,
        password: str,
    ) -> dict[str, Any]:
        slug = normalize_company_slug(company_slug)
        normalized_username = normalize_username(username)
        normalized_name = company_name.strip()
        display = (display_name.strip() or normalized_username)[:100]
        if not normalized_name or len(normalized_name) > 200:
            raise ValueError("company name must contain 1 to 200 characters")
        replacement_hash = hash_password(password)
        now = self._now()
        with self.session_factory.begin() as database:
            company = database.scalar(
                select(CompanyRecord)
                .where(CompanyRecord.slug == slug)
                .with_for_update()
            )
            created_company = company is None
            if company is None:
                company = CompanyRecord(
                    id=str(uuid.uuid4()),
                    slug=slug,
                    name=normalized_name,
                    status="active",
                    created_at=now,
                    updated_at=now,
                )
                database.add(company)
                database.flush()
            user = database.scalar(
                select(UserRecord)
                .where(
                    UserRecord.company_id == company.id,
                    UserRecord.username_normalized
                    == normalized_username,
                )
                .with_for_update()
            )
            if user is None:
                user = UserRecord(
                    id=str(uuid.uuid4()),
                    company_id=company.id,
                    username_normalized=normalized_username,
                    display_name=display,
                    password_hash=replacement_hash,
                    company_role="admin",
                    status="active",
                    auth_version=1,
                    created_at=now,
                    updated_at=now,
                )
                database.add(user)
            else:
                if user.company_role != "admin":
                    user.company_role = "admin"
                if user.status != "active":
                    user.status = "active"
                if user.password_hash.startswith("!"):
                    user.password_hash = replacement_hash
                    user.auth_version += 1
                elif not verify_password(password, user.password_hash):
                    raise AuthServiceError(
                        409,
                        "BOOTSTRAP_IDENTITY_EXISTS",
                        "the selected account already has credentials",
                    )
                user.updated_at = now
            payload = {
                "company_id": company.id,
                "company_slug": company.slug,
                "user_id": user.id,
                "username": user.username_normalized,
                "created_company": created_company,
            }
        return payload

    def bootstrap_from_settings(self) -> dict[str, Any] | None:
        password = self.settings.auth_bootstrap_password.get_secret_value()
        if not password:
            return None
        company_slug = self.settings.auth_bootstrap_company_slug.strip()
        username = self.settings.auth_bootstrap_username.strip()
        if not company_slug or not username:
            raise ValueError(
                "AUTH_BOOTSTRAP_COMPANY_SLUG and "
                "AUTH_BOOTSTRAP_USERNAME are required with a bootstrap password"
            )
        return self.bootstrap(
            company_slug=company_slug,
            company_name=(
                self.settings.auth_bootstrap_company_name.strip()
                or company_slug
            ),
            username=username,
            display_name=self.settings.auth_bootstrap_display_name,
            password=password,
        )

    def audit(
        self,
        principal: Principal | None,
        *,
        action: str,
        resource_type: str,
        resource_id: str | None,
        result_category: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if principal is None:
            return
        safe_metadata = {
            str(key)[:64]: (
                str(value)[:200]
                if isinstance(value, (str, int, float, bool))
                else None
            )
            for key, value in (metadata or {}).items()
        }
        safe_metadata = {
            key: value
            for key, value in safe_metadata.items()
            if value is not None
        }
        try:
            with self.session_factory.begin() as database:
                database.add(
                    SecurityAuditRecord(
                        id=str(uuid.uuid4()),
                        company_id=principal.company_id,
                        actor_id=principal.user_id,
                        action=action[:128],
                        resource_type=resource_type[:64],
                        resource_id=(
                            resource_id[:128]
                            if resource_id is not None
                            else None
                        ),
                        result_category=result_category[:32],
                        metadata_json=safe_metadata,
                        request_id=current_request_id(),
                        created_at=self._now(),
                    )
                )
        except Exception:
            return

    @staticmethod
    def _require_admin(principal: Principal) -> None:
        if principal.company_role != "admin":
            raise AuthServiceError(
                403,
                "COMPANY_ADMIN_REQUIRED",
                "company administrator permission is required",
            )

    @staticmethod
    def _valid_user_fields(
        *, username: str, display_name: str, company_role: str
    ) -> dict[str, str]:
        try:
            normalized = normalize_username(username)
        except ValueError as exc:
            raise AuthServiceError(
                422, "INVALID_USERNAME", str(exc)
            ) from exc
        name = display_name.strip()
        if not name or len(name) > 100:
            raise AuthServiceError(
                422,
                "INVALID_DISPLAY_NAME",
                "display name must contain 1 to 100 characters",
            )
        if company_role not in {"admin", "member"}:
            raise AuthServiceError(
                422, "INVALID_COMPANY_ROLE", "company role is invalid"
            )
        return {
            "username": normalized,
            "display_name": name,
            "company_role": company_role,
        }

    @staticmethod
    def _principal(
        company: CompanyRecord,
        user: UserRecord,
        session_id: str,
    ) -> Principal:
        return Principal(
            company_id=company.id,
            company_slug=company.slug,
            user_id=user.id,
            username=user.username_normalized,
            display_name=user.display_name,
            company_role=user.company_role,
            session_id=session_id,
        )

    @staticmethod
    def _user_payload(user: UserRecord) -> dict[str, Any]:
        return {
            "user_id": user.id,
            "company_id": user.company_id,
            "username": user.username_normalized,
            "display_name": user.display_name,
            "company_role": user.company_role,
            "status": user.status,
            "version": user.auth_version,
            "created_at": _iso(user.created_at),
            "updated_at": _iso(user.updated_at),
        }

    @staticmethod
    def _company_payload(company: CompanyRecord) -> dict[str, Any]:
        return {
            "company_id": company.id,
            "slug": company.slug,
            "name": company.name,
            "status": company.status,
        }
