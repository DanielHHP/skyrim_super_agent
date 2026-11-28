import json
import logging
import sys
from datetime import datetime, timezone

EXTRA_FIELDS = (
    "method",
    "path",
    "status_code",
    "duration_ms",
    "request_id",
    "runtime_run_id",
    "runtime_adapter",
    "runtime_environment",
    "runtime_status",
    "runtime_unknown_event_types",
    "runtime_resource_id",
    "chat_run_id",
    "save_attempt",
    "error_type",
)


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(
                record.created, timezone.utc
            ).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self.service,
        }
        if record.name != "superagent.access":
            payload["message"] = record.getMessage()
        for field in EXTRA_FIELDS:
            if hasattr(record, field):
                payload[field] = getattr(record, field)
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class StdoutHandler(logging.StreamHandler):
    """Resolve stdout at write time so redirects and test capture both work."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self):
        return sys.stdout

    @stream.setter
    def stream(self, _value) -> None:
        pass


def setup_logging(level: str, service: str) -> None:
    handler = StdoutHandler()
    handler.setFormatter(JsonFormatter(service))

    logger = logging.getLogger("superagent")
    logger.handlers = [handler]
    logger.setLevel(level.upper())
    logger.propagate = False

    uvicorn_logger = logging.getLogger("uvicorn")
    uvicorn_logger.handlers = [handler]
    uvicorn_logger.setLevel(level.upper())
    uvicorn_logger.propagate = False

    uvicorn_error = logging.getLogger("uvicorn.error")
    uvicorn_error.handlers = []
    uvicorn_error.propagate = True

    # Application access events are emitted with structured fields by
    # RequestContextMiddleware; suppress Uvicorn's duplicate plain-text line.
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.handlers = []
    uvicorn_access.propagate = False
