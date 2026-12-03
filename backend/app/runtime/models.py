from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import Any, Mapping


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class RunStatus(StrEnum):
    CREATED = "created"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"
    TIMED_OUT = "timed_out"


class RunEventType(StrEnum):
    STARTED = "started"
    OUTPUT = "output"
    TOOL = "tool"
    USAGE = "usage"
    ERROR = "error"
    FINISHED = "finished"


class RuntimeSubmissionError(Exception):
    """A synchronous request validation failure; no run was created."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


class RunNotFoundError(Exception):
    def __init__(self, run_id: str) -> None:
        super().__init__(f"run {run_id} does not exist or has been released")
        self.run_id = run_id


class CleanupUnconfirmedError(Exception):
    def __init__(self, run_id: str, resource_id: str | None) -> None:
        super().__init__(
            f"run {run_id} cleanup is still unconfirmed"
            + (f" for resource {resource_id}" if resource_id else "")
        )
        self.run_id = run_id
        self.resource_id = resource_id


class EventConsumerError(Exception):
    pass


class ProtocolError(Exception):
    pass


class ExecutionStartError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        resource_id: str | None = None,
        cleanup_confirmed: bool = True,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.resource_id = resource_id
        self.cleanup_confirmed = cleanup_confirmed


@dataclass(frozen=True)
class Usage:
    """Only values actually supplied by the CLI are set; unknown stays ``None``."""

    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    reasoning_tokens: int | None = None
    cost_usd: float | None = None
    cost_source: str | None = None
    is_cumulative: bool | None = None
    source: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "reasoning_tokens": self.reasoning_tokens,
            "cost_usd": self.cost_usd,
            "cost_source": self.cost_source,
            "is_cumulative": self.is_cumulative,
            "source": self.source,
        }


@dataclass(frozen=True)
class RunFailure:
    code: str
    message: str
    resource_may_be_running: bool = False
    resource_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "resource_may_be_running": self.resource_may_be_running,
            "resource_id": self.resource_id,
        }


@dataclass(frozen=True)
class RunEvent:
    run_id: str
    sequence: int
    type: RunEventType
    timestamp: datetime
    content: str | None = None
    data: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "run_id": self.run_id,
            "sequence": self.sequence,
            "type": self.type.value,
            "timestamp": self.timestamp.isoformat(),
        }
        if self.content is not None:
            payload["content"] = self.content
        if self.data:
            payload["data"] = dict(self.data)
        return payload


@dataclass(frozen=True)
class RunResult:
    run_id: str
    status: RunStatus
    result_text: str | None
    started_at: datetime | None
    ended_at: datetime
    session_id: str | None = None
    usage: Usage | None = None
    error: RunFailure | None = None
    exit_code: int | None = None
    cleanup_confirmed: bool = True
    resource_id: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "status": self.status.value,
            "result_text": self.result_text,
            "started_at": (
                self.started_at.isoformat() if self.started_at else None
            ),
            "ended_at": self.ended_at.isoformat(),
            "session_id": self.session_id,
            "usage": self.usage.to_dict() if self.usage else None,
            "error": self.error.to_dict() if self.error else None,
            "exit_code": self.exit_code,
            "cleanup_confirmed": self.cleanup_confirmed,
            "resource_id": self.resource_id,
        }


@dataclass(frozen=True)
class ExternalMcpServerConfig:
    connector_id: str
    display_name: str
    server_name: str
    url: str
    token: str | None = field(default=None, repr=False)
    allowed_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunRequest:
    """A server-constructed request. User-controlled HTTP fields never map here."""

    goal: str
    workspace: Path
    adapter: str = "mock"
    environment: str = "local"
    timeout_seconds: float | None = None
    model_id: str | None = None
    context_materials: tuple[str, ...] = ()
    session_ref: str | None = None
    allowed_tools: tuple[str, ...] = ()
    mcp_server_url: str | None = None
    mcp_token: str | None = None
    mcp_allowed_tools: tuple[str, ...] = ()
    mcp_draft_id: str | None = None
    mcp_draft_type: str | None = None
    external_mcp_servers: tuple[ExternalMcpServerConfig, ...] = ()
    runtime_options: Mapping[str, str] = field(default_factory=dict)
    request_id: str | None = None


@dataclass(frozen=True)
class AgentCapabilities:
    adapter: str
    supports_model_id: bool
    supports_context_materials: bool
    supports_session_resume: bool
    supports_configuration: bool
    returns_usage: bool
    supports_external_mcp: bool = False


@dataclass(frozen=True)
class EnvironmentCapabilities:
    environment: str
    requires_external_service: bool
    provides_isolation: bool
    supports_session_resume: bool
    supports_external_mcp: bool = False


@dataclass(frozen=True)
class SelfCheck:
    name: str
    kind: str
    registered: bool
    configuration_valid: bool
    dependency_available: bool
    detail: str
    provides_isolation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "registered": self.registered,
            "configuration_valid": self.configuration_valid,
            "dependency_available": self.dependency_available,
            "detail": self.detail,
            "provides_isolation": self.provides_isolation,
        }


@dataclass(frozen=True)
class LaunchSpec:
    """Environment-neutral CLI launch description produced by an adapter."""

    program: str
    args: tuple[str, ...]
    workspace: Path
    stdin: bytes | None
    environment: Mapping[str, str]
    timeout_seconds: float
    description: tuple[str, ...]


@dataclass(frozen=True)
class ParsedOutput:
    output: str | None = None
    stream: str = "stdout"
    usage: Usage | None = None
    session_id: str | None = None
    result_text: str | None = None
    is_error: bool = False
    terminal_error: bool = True
    error_message: str | None = None
    raw_record: str | None = None
    tool_event: Mapping[str, Any] | None = None


@dataclass(frozen=True)
class CleanupOutcome:
    confirmed: bool
    resource_id: str | None
    detail: str
