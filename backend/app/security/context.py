from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from dataclasses import dataclass
from typing import Iterator


@dataclass(frozen=True)
class Principal:
    company_id: str
    company_slug: str
    user_id: str
    username: str
    display_name: str
    company_role: str
    session_id: str


_principal: ContextVar[Principal | None] = ContextVar(
    "superagent_principal", default=None
)
_request_id: ContextVar[str | None] = ContextVar(
    "superagent_request_id", default=None
)


def current_principal() -> Principal | None:
    return _principal.get()


def current_actor(fallback: str) -> str:
    principal = current_principal()
    return principal.user_id if principal is not None else fallback


def current_company(fallback: str | None = None) -> str | None:
    principal = current_principal()
    return principal.company_id if principal is not None else fallback


def current_request_id() -> str | None:
    return _request_id.get()


def set_current_request_id(value: str | None):
    return _request_id.set(value)


def reset_current_request_id(token) -> None:
    _request_id.reset(token)


def set_current_principal(principal: Principal | None) -> Token:
    return _principal.set(principal)


def reset_current_principal(token: Token) -> None:
    _principal.reset(token)


@contextmanager
def principal_context(
    *,
    user_id: str,
    company_id: str,
    company_slug: str = "",
    username: str = "",
    display_name: str = "",
    company_role: str = "member",
    session_id: str = "",
) -> Iterator[Principal]:
    """Restore trusted IDs for background work without carrying cookies."""

    principal = Principal(
        company_id=company_id,
        company_slug=company_slug,
        user_id=user_id,
        username=username,
        display_name=display_name or username,
        company_role=company_role,
        session_id=session_id,
    )
    token = set_current_principal(principal)
    try:
        yield principal
    finally:
        reset_current_principal(token)
