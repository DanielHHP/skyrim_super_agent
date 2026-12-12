from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.core.config import PROJECT_ROOT, Settings


def _csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


@dataclass(frozen=True)
class RuntimeConfig:
    allowed_workspace_roots: tuple[Path, ...]
    mock_enabled: bool = True
    default_adapter: str = "mock"
    default_environment: str = "local"
    default_timeout_seconds: float = 120
    max_concurrency: int = 4
    event_buffer_bytes: int = 1024 * 1024
    display_output_bytes: int = 64 * 1024
    protocol_line_bytes: int = 4 * 1024 * 1024
    stop_grace_seconds: float = 5
    cleanup_grace_seconds: float = 5
    handle_retention_seconds: float = 600
    environment_allowlist: tuple[str, ...] = (
        "PATH",
        "HOME",
        "CODEX_HOME",
        "LANG",
        "LC_ALL",
        "TZ",
        "HTTPS_PROXY",
        "HTTP_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
    )
    passthrough_environment: tuple[str, ...] = ()
    mock_scenario: str = "success"
    codex_executable: str = "codex"
    codex_docker_program: str = "/usr/local/bin/codex"
    codex_use_user_config: bool = False
    docker_executable: str = "docker"
    docker_image: str = "superagent-runtime-mock:06"
    docker_user: str = "65532:65532"
    docker_cpu_limit: str = "1.0"
    docker_memory_limit: str = "512m"
    docker_pids_limit: int = 128

    @classmethod
    def from_settings(cls, settings: Settings) -> RuntimeConfig:
        roots = []
        for item in _csv(settings.runtime_allowed_workspace_roots):
            path = Path(item).expanduser()
            if not path.is_absolute():
                path = PROJECT_ROOT / path
            roots.append(path.resolve())
        return cls(
            allowed_workspace_roots=tuple(roots),
            mock_enabled=settings.mock_features_enabled,
            default_adapter=settings.runtime_default_adapter,
            default_environment=settings.runtime_default_environment,
            default_timeout_seconds=settings.runtime_default_timeout_seconds,
            max_concurrency=settings.runtime_max_concurrency,
            event_buffer_bytes=settings.runtime_event_buffer_bytes,
            display_output_bytes=settings.runtime_display_output_bytes,
            protocol_line_bytes=settings.runtime_protocol_line_bytes,
            stop_grace_seconds=settings.runtime_stop_grace_seconds,
            cleanup_grace_seconds=settings.runtime_cleanup_grace_seconds,
            handle_retention_seconds=settings.runtime_handle_retention_seconds,
            environment_allowlist=tuple(
                name.upper()
                for name in _csv(settings.runtime_environment_allowlist)
            ),
            passthrough_environment=tuple(
                name.upper()
                for name in _csv(settings.runtime_passthrough_environment)
            ),
            mock_scenario=settings.runtime_mock_scenario,
            codex_executable=settings.runtime_codex_executable,
            codex_docker_program=settings.runtime_codex_docker_program,
            codex_use_user_config=settings.runtime_codex_use_user_config,
            docker_executable=settings.runtime_docker_executable,
            docker_image=settings.runtime_docker_image,
            docker_user=settings.runtime_docker_user,
            docker_cpu_limit=settings.runtime_docker_cpu_limit,
            docker_memory_limit=settings.runtime_docker_memory_limit,
            docker_pids_limit=settings.runtime_docker_pids_limit,
        )

    def validate(self) -> None:
        if not self.allowed_workspace_roots:
            raise ValueError("at least one runtime workspace root is required")
        if not self.mock_enabled and self.default_adapter.lower() == "mock":
            raise ValueError(
                "runtime_default_adapter must not be mock when "
                "mock_features_enabled is false"
            )
        positive = {
            "default_timeout_seconds": self.default_timeout_seconds,
            "max_concurrency": self.max_concurrency,
            "event_buffer_bytes": self.event_buffer_bytes,
            "display_output_bytes": self.display_output_bytes,
            "protocol_line_bytes": self.protocol_line_bytes,
            "stop_grace_seconds": self.stop_grace_seconds,
            "cleanup_grace_seconds": self.cleanup_grace_seconds,
            "handle_retention_seconds": self.handle_retention_seconds,
            "docker_pids_limit": self.docker_pids_limit,
        }
        invalid = [name for name, value in positive.items() if value <= 0]
        if invalid:
            raise ValueError(
                "runtime settings must be positive: " + ", ".join(invalid)
            )
        for name, value in {
            "docker_image": self.docker_image,
            "docker_user": self.docker_user,
            "docker_executable": self.docker_executable,
            "codex_executable": self.codex_executable,
        }.items():
            if not value.strip():
                raise ValueError(f"runtime setting {name} must not be empty")
