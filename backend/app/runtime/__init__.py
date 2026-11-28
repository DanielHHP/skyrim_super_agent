"""In-process Agent CLI runtime.

This package deliberately has no FastAPI route. The Chat and Task courses
consume ``RuntimeManager`` directly before they add their own domain APIs.
"""

from app.runtime.manager import RunHandle, RuntimeManager
from app.runtime.models import (
    AgentCapabilities,
    EnvironmentCapabilities,
    RunEvent,
    RunEventType,
    RunRequest,
    RunResult,
    RunStatus,
    Usage,
)

__all__ = [
    "AgentCapabilities",
    "EnvironmentCapabilities",
    "RunEvent",
    "RunEventType",
    "RunHandle",
    "RunRequest",
    "RunResult",
    "RunStatus",
    "RuntimeManager",
    "Usage",
]
