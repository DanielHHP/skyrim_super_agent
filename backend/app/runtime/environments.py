from __future__ import annotations

import asyncio
import math
import os
import shlex
import shutil
import signal
import tempfile
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Mapping

from app.runtime.models import (
    CleanupOutcome,
    EnvironmentCapabilities,
    ExecutionStartError,
    LaunchSpec,
    RunRequest,
    RuntimeSubmissionError,
    SelfCheck,
)


class ManagedProcess(ABC):
    stdout: asyncio.StreamReader | None
    stderr: asyncio.StreamReader | None
    resource_id: str

    @abstractmethod
    async def wait(self) -> int:
        raise NotImplementedError

    @property
    @abstractmethod
    def returncode(self) -> int | None:
        raise NotImplementedError

    @abstractmethod
    async def stop(self) -> CleanupOutcome:
        raise NotImplementedError

    @abstractmethod
    async def cleanup(self) -> CleanupOutcome:
        raise NotImplementedError


class ExecutionEnvironment(ABC):
    name: str
    capabilities: EnvironmentCapabilities

    @abstractmethod
    async def self_check(self) -> SelfCheck:
        raise NotImplementedError

    @abstractmethod
    def validate_workspace(self, workspace: Path) -> Path:
        raise NotImplementedError

    @abstractmethod
    async def preflight(self, launch: LaunchSpec) -> None:
        raise NotImplementedError

    @abstractmethod
    async def start(
        self, launch: LaunchSpec, run_id: str
    ) -> ManagedProcess:
        raise NotImplementedError


def validate_workspace_path(
    workspace: Path, roots: tuple[Path, ...]
) -> Path:
    if not workspace.is_absolute():
        raise RuntimeSubmissionError(
            "INVALID_WORKSPACE",
            "runtime workspace must be an absolute path",
        )
    try:
        resolved = workspace.resolve(strict=True)
    except (FileNotFoundError, OSError) as exc:
        raise RuntimeSubmissionError(
            "WORKSPACE_NOT_FOUND",
            "runtime workspace does not exist",
        ) from exc
    if not resolved.is_dir():
        raise RuntimeSubmissionError(
            "INVALID_WORKSPACE",
            "runtime workspace must be a directory",
        )
    for root in roots:
        try:
            resolved.relative_to(root.resolve(strict=False))
        except ValueError:
            continue
        return resolved
    raise RuntimeSubmissionError(
        "WORKSPACE_OUTSIDE_ALLOWED_ROOTS",
        "runtime workspace is outside the configured allowed roots",
    )


def _minimal_environment(
    launch_environment: Mapping[str, str],
    allowlist: tuple[str, ...],
    passthrough: tuple[str, ...],
) -> dict[str, str]:
    environment: dict[str, str] = {}
    for key in allowlist:
        value = os.environ.get(key)
        if value is not None:
            environment[key] = value
    for key in passthrough:
        value = os.environ.get(key)
        if value is not None:
            environment[key] = value
    environment.update(launch_environment)
    environment.setdefault("PATH", os.defpath)
    return environment


class LocalManagedProcess(ManagedProcess):
    def __init__(
        self,
        process: asyncio.subprocess.Process,
        stop_grace: float,
        cleanup_grace: float,
    ) -> None:
        self._process = process
        self.stdout = process.stdout
        self.stderr = process.stderr
        self.resource_id = f"pid:{process.pid}"
        self._pgid = process.pid if os.name == "posix" else None
        self._stop_grace = stop_grace
        self._cleanup_grace = cleanup_grace
        self._lock = asyncio.Lock()
        self._cleanup_outcome: CleanupOutcome | None = None

    @property
    def returncode(self) -> int | None:
        return self._process.returncode

    async def wait(self) -> int:
        return await self._process.wait()

    async def stop(self) -> CleanupOutcome:
        async with self._lock:
            if (
                self._cleanup_outcome is not None
                and self._cleanup_outcome.confirmed
            ):
                return self._cleanup_outcome
            self._cleanup_outcome = None
            if os.name != "posix":
                self._cleanup_outcome = CleanupOutcome(
                    confirmed=False,
                    resource_id=self.resource_id,
                    detail="controlled local process-group termination unsupported",
                )
                return self._cleanup_outcome

            started = asyncio.get_running_loop().time()
            await self._signal_group(signal.SIGTERM)
            try:
                await asyncio.wait_for(
                    self._process.wait(),
                    timeout=max(
                        0.01,
                        self._stop_grace
                        - (asyncio.get_running_loop().time() - started),
                    ),
                )
            except TimeoutError:
                await self._signal_group(signal.SIGKILL)
                try:
                    await asyncio.wait_for(
                        self._process.wait(),
                        timeout=self._cleanup_grace,
                    )
                except TimeoutError:
                    pass

            deadline = started + self._stop_grace
            while (
                self._group_alive()
                and asyncio.get_running_loop().time() < deadline
            ):
                await asyncio.sleep(0.02)
            if self._group_alive():
                await self._signal_group(signal.SIGKILL)
            await self._settle_children()
            confirmed = (
                self._process.returncode is not None
                and not self._group_alive()
            )
            self._cleanup_outcome = CleanupOutcome(
                confirmed=confirmed,
                resource_id=self.resource_id,
                detail=(
                    "process group exited"
                    if confirmed
                    else "process group exit could not be confirmed"
                ),
            )
            return self._cleanup_outcome

    async def cleanup(self) -> CleanupOutcome:
        if self._cleanup_outcome is not None:
            return self._cleanup_outcome
            if self._process.returncode is None:
                return await self.stop()
        async with self._lock:
            if self._cleanup_outcome is not None:
                return self._cleanup_outcome
            if os.name == "posix" and self._group_alive():
                await self._signal_group(signal.SIGTERM)
                deadline = (
                    asyncio.get_running_loop().time() + self._stop_grace
                )
                while (
                    self._group_alive()
                    and asyncio.get_running_loop().time() < deadline
                ):
                    await asyncio.sleep(0.02)
                if self._group_alive():
                    await self._signal_group(signal.SIGKILL)
            await self._settle_children()
            confirmed = self._process.returncode is not None and not self._group_alive()
            self._cleanup_outcome = CleanupOutcome(
                confirmed=confirmed,
                resource_id=self.resource_id,
                detail=(
                    "process group cleanup confirmed"
                    if confirmed
                    else "process group cleanup could not be confirmed"
                ),
            )
            return self._cleanup_outcome

    async def _signal_group(self, sig: signal.Signals) -> None:
        if self._pgid is None:
            return
        try:
            os.killpg(self._pgid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            # The run started under this process, so this is a cleanup error,
            # not permission to widen the target.
            pass

    def _group_alive(self) -> bool:
        if self._pgid is None:
            return self._process.returncode is None
        try:
            os.killpg(self._pgid, 0)
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        return True

    async def _settle_children(self) -> None:
        deadline = asyncio.get_running_loop().time() + self._cleanup_grace
        while self._group_alive():
            if asyncio.get_running_loop().time() >= deadline:
                break
            await asyncio.sleep(0.02)


class LocalEnvironment(ExecutionEnvironment):
    name = "local"
    capabilities = EnvironmentCapabilities(
        environment="local",
        requires_external_service=False,
        provides_isolation=False,
        supports_session_resume=True,
        supports_external_mcp=True,
    )

    def __init__(self, config: Any) -> None:
        self.config = config

    async def self_check(self) -> SelfCheck:
        valid = bool(self.config.allowed_workspace_roots)
        available = os.name == "posix"
        return SelfCheck(
            name=self.name,
            kind="environment",
            registered=True,
            configuration_valid=valid,
            dependency_available=available,
            detail=(
                "local subprocess with process-group termination; "
                "inherits host-user permissions and provides no isolation"
                if available
                else "unsupported platform: controlled process-group "
                "termination is not implemented"
            ),
            provides_isolation=False,
        )

    def validate_workspace(self, workspace: Path) -> Path:
        return validate_workspace_path(
            workspace, self.config.allowed_workspace_roots
        )

    async def preflight(self, launch: LaunchSpec) -> None:
        if os.name != "posix":
            raise RuntimeSubmissionError(
                "ENVIRONMENT_UNSUPPORTED",
                "local controlled process-group termination is unsupported "
                "on this platform",
            )
        executable = shutil.which(launch.program)
        if executable is None:
            raise RuntimeSubmissionError(
                "CLI_NOT_AVAILABLE",
                f"CLI executable is not available: {launch.program}",
            )

    async def start(
        self, launch: LaunchSpec, run_id: str
    ) -> ManagedProcess:
        environment = _minimal_environment(
            launch.environment,
            self.config.environment_allowlist,
            self.config.passthrough_environment,
        )
        try:
            process = await asyncio.create_subprocess_exec(
                launch.program,
                *launch.args,
                cwd=launch.workspace,
                env=environment,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                start_new_session=True,
            )
        except (FileNotFoundError, PermissionError, OSError) as exc:
            raise ExecutionStartError(
                "cli_start_failed", "CLI process could not be started"
            ) from exc

        managed = LocalManagedProcess(
            process,
            stop_grace=self.config.stop_grace_seconds,
            cleanup_grace=self.config.cleanup_grace_seconds,
        )
        if launch.stdin is not None and process.stdin is not None:
            try:
                process.stdin.write(launch.stdin)
                await asyncio.wait_for(
                    process.stdin.drain(),
                    timeout=self.config.stop_grace_seconds,
                )
            except (BrokenPipeError, ConnectionResetError):
                pass
            except asyncio.CancelledError:
                outcome = await managed.stop()
                raise ExecutionStartError(
                    "cli_start_failed",
                    "CLI startup was interrupted",
                    resource_id=outcome.resource_id,
                    cleanup_confirmed=outcome.confirmed,
                )
            except Exception as exc:
                outcome = await managed.stop()
                raise ExecutionStartError(
                    "cli_start_failed",
                    "CLI input could not be delivered",
                    resource_id=outcome.resource_id,
                    cleanup_confirmed=outcome.confirmed,
                ) from exc
            finally:
                process.stdin.close()
        elif process.stdin is not None:
            process.stdin.close()

        return managed


class DockerManagedProcess(ManagedProcess):
    def __init__(
        self,
        attach_process: asyncio.subprocess.Process,
        container_id: str,
        container_name: str,
        docker_executable: str,
        stop_grace: float,
        cleanup_grace: float,
    ) -> None:
        self._attach_process = attach_process
        self.stdout = attach_process.stdout
        self.stderr = attach_process.stderr
        self.resource_id = container_id
        self.container_name = container_name
        self._docker_executable = docker_executable
        self._stop_grace = stop_grace
        self._cleanup_grace = cleanup_grace
        self._lock = asyncio.Lock()
        self._cleanup_outcome: CleanupOutcome | None = None

    @property
    def returncode(self) -> int | None:
        return self._attach_process.returncode

    async def wait(self) -> int:
        return await self._attach_process.wait()

    async def stop(self) -> CleanupOutcome:
        async with self._lock:
            if (
                self._cleanup_outcome is not None
                and self._cleanup_outcome.confirmed
            ):
                return self._cleanup_outcome
            self._cleanup_outcome = None
            await self._docker(
                "stop",
                "--time",
                str(max(1, math.ceil(self._stop_grace))),
                self.resource_id,
                timeout=self._stop_grace + self._cleanup_grace,
            )
            try:
                await asyncio.wait_for(
                    self._attach_process.wait(),
                    timeout=self._cleanup_grace,
                )
            except TimeoutError:
                self._attach_process.kill()
                await self._attach_process.wait()
            self._cleanup_outcome = await self._remove_container()
            return self._cleanup_outcome

    async def cleanup(self) -> CleanupOutcome:
        async with self._lock:
            if self._cleanup_outcome is not None:
                return self._cleanup_outcome
            self._cleanup_outcome = await self._remove_container()
            return self._cleanup_outcome

    async def _remove_container(self) -> CleanupOutcome:
        removed = await self._docker(
            "rm",
            "--force",
            self.resource_id,
            timeout=self._cleanup_grace,
        )
        inspected = await self._docker(
            "container",
            "inspect",
            self.resource_id,
            timeout=self._cleanup_grace,
        )
        confirmed = removed == 0 and inspected != 0
        return CleanupOutcome(
            confirmed=confirmed,
            resource_id=self.resource_id,
            detail=(
                "temporary container removed"
                if confirmed
                else "temporary container cleanup could not be confirmed"
            ),
        )

    async def _docker(
        self, *args: str, timeout: float
    ) -> int:
        try:
            process = await asyncio.create_subprocess_exec(
                self._docker_executable,
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            return await asyncio.wait_for(process.wait(), timeout=timeout)
        except (FileNotFoundError, OSError, TimeoutError):
            return 1


class DockerEnvironment(ExecutionEnvironment):
    name = "docker"
    capabilities = EnvironmentCapabilities(
        environment="docker",
        requires_external_service=True,
        provides_isolation=False,
        supports_session_resume=False,
        supports_external_mcp=False,
    )

    def __init__(self, config: Any) -> None:
        self.config = config

    async def self_check(self) -> SelfCheck:
        executable = shutil.which(self.config.docker_executable)
        if executable is None:
            return SelfCheck(
                name=self.name,
                kind="environment",
                registered=True,
                configuration_valid=bool(self.config.docker_image),
                dependency_available=False,
                detail="Docker CLI is not installed",
                provides_isolation=False,
            )
        engine = await self._command(
            "version", "--format", "{{.Server.Version}}", timeout=3
        )
        if engine[0] != 0:
            return SelfCheck(
                name=self.name,
                kind="environment",
                registered=True,
                configuration_valid=bool(self.config.docker_image),
                dependency_available=False,
                detail="Docker Engine is not reachable",
                provides_isolation=False,
            )
        image = await self._command(
            "image", "inspect", self.config.docker_image, timeout=3
        )
        return SelfCheck(
            name=self.name,
            kind="environment",
            registered=True,
            configuration_valid=bool(self.config.docker_image),
            dependency_available=image[0] == 0,
            detail=(
                f"Docker Engine reachable; image "
                f"{self.config.docker_image} "
                + ("found" if image[0] == 0 else "not found")
                + "; container constraints are not enterprise isolation"
            ),
            provides_isolation=False,
        )

    def validate_workspace(self, workspace: Path) -> Path:
        return validate_workspace_path(
            workspace, self.config.allowed_workspace_roots
        )

    async def preflight(self, launch: LaunchSpec) -> None:
        check = await self.self_check()
        if not check.dependency_available:
            raise RuntimeSubmissionError(
                "ENVIRONMENT_UNAVAILABLE", check.detail
            )

    async def start(
        self, launch: LaunchSpec, run_id: str
    ) -> ManagedProcess:
        container_name = f"superagent-{run_id}-{uuid.uuid4().hex[:8]}"
        env_file = self._write_environment_file(launch.environment)
        create_command = self._create_command(
            launch, container_name, env_file
        )
        create: asyncio.subprocess.Process | None = None
        try:
            create = await asyncio.create_subprocess_exec(
                *create_command,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _stderr = await asyncio.wait_for(
                create.communicate(), timeout=10
            )
        except TimeoutError as exc:
            if create is not None:
                create.kill()
                await create.wait()
            confirmed, resource_id = await self._cleanup_named_container(
                container_name
            )
            raise ExecutionStartError(
                "docker_start_failed",
                "temporary container could not be created",
                resource_id=resource_id,
                cleanup_confirmed=confirmed,
            ) from exc
        except (FileNotFoundError, OSError) as exc:
            raise ExecutionStartError(
                "docker_start_failed",
                "temporary container could not be created",
            ) from exc
        finally:
            if env_file is not None:
                Path(env_file).unlink(missing_ok=True)
        try:
            container_id = stdout.decode("ascii", errors="strict").strip()
        except UnicodeDecodeError as exc:
            confirmed, resource_id = await self._cleanup_named_container(
                container_name
            )
            raise ExecutionStartError(
                "docker_start_failed",
                "temporary container could not be created",
                resource_id=resource_id,
                cleanup_confirmed=confirmed,
            ) from exc
        if create.returncode != 0 or not container_id:
            confirmed, resource_id = await self._cleanup_named_container(
                container_name
            )
            raise ExecutionStartError(
                "docker_start_failed",
                "temporary container could not be created",
                resource_id=resource_id,
                cleanup_confirmed=confirmed,
            )

        try:
            attach = await asyncio.create_subprocess_exec(
                self.config.docker_executable,
                "start",
                "--attach",
                "--interactive",
                container_id,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except (FileNotFoundError, OSError) as exc:
            confirmed, _resource_id = await self._cleanup_named_container(
                container_id
            )
            raise ExecutionStartError(
                "docker_start_failed",
                "temporary container could not be started",
                resource_id=container_id,
                cleanup_confirmed=confirmed,
            ) from exc

        managed = DockerManagedProcess(
            attach,
            container_id=container_id,
            container_name=container_name,
            docker_executable=self.config.docker_executable,
            stop_grace=self.config.stop_grace_seconds,
            cleanup_grace=self.config.cleanup_grace_seconds,
        )
        if launch.stdin is not None and attach.stdin is not None:
            try:
                attach.stdin.write(launch.stdin)
                await asyncio.wait_for(
                    attach.stdin.drain(),
                    timeout=self.config.stop_grace_seconds,
                )
            except (BrokenPipeError, ConnectionResetError):
                pass
            except asyncio.CancelledError:
                outcome = await managed.stop()
                raise ExecutionStartError(
                    "docker_start_failed",
                    "container startup was interrupted",
                    resource_id=outcome.resource_id,
                    cleanup_confirmed=outcome.confirmed,
                )
            except Exception as exc:
                outcome = await managed.stop()
                raise ExecutionStartError(
                    "docker_start_failed",
                    "container input could not be delivered",
                    resource_id=outcome.resource_id,
                    cleanup_confirmed=outcome.confirmed,
                ) from exc
            finally:
                attach.stdin.close()
        elif attach.stdin is not None:
            attach.stdin.close()

        return managed

    async def _cleanup_named_container(
        self, container: str
    ) -> tuple[bool, str | None]:
        inspect_before, container_id = await self._command(
            "container",
            "inspect",
            "--format",
            "{{.Id}}",
            container,
            timeout=2,
        )
        if inspect_before != 0:
            return True, None
        resource_id = container_id or container
        await self._command(
            "rm",
            "--force",
            resource_id,
            timeout=max(1, math.ceil(self.config.cleanup_grace_seconds)),
        )
        inspect_after, _unused = await self._command(
            "container",
            "inspect",
            resource_id,
            timeout=2,
        )
        return inspect_after != 0, resource_id

    def _create_command(
        self,
        launch: LaunchSpec,
        container_name: str,
        env_file: str | None,
    ) -> list[str]:
        command = [
            self.config.docker_executable,
            "create",
            "--name",
            container_name,
            "--pull",
            "never",
            "--init",
            "--network",
            "none",
            "--user",
            self.config.docker_user,
            "--cpus",
            self.config.docker_cpu_limit,
            "--memory",
            self.config.docker_memory_limit,
            "--pids-limit",
            str(self.config.docker_pids_limit),
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,nosuid,nodev,noexec,size=64m",
            "--mount",
            (
                "type=bind,source="
                f"{launch.workspace},target=/workspace"
            ),
            "--workdir",
            "/workspace",
            "--interactive",
        ]
        if env_file is not None:
            command.extend(["--env-file", env_file])
        command.append(self.config.docker_image)
        command.append(launch.program)
        command.extend(launch.args)
        return command

    @staticmethod
    def _write_environment_file(
        environment: Mapping[str, str],
    ) -> str | None:
        if not environment:
            return None
        for key, value in environment.items():
            if not key or "=" in key or "\n" in key or "\n" in value:
                raise ExecutionStartError(
                    "docker_environment_invalid",
                    "container environment contains an unsupported value",
                )
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="superagent-runtime-env-",
            delete=False,
        ) as handle:
            os.chmod(handle.name, 0o600)
            for key, value in sorted(environment.items()):
                handle.write(f"{key}={value}\n")
            return handle.name

    async def _command(
        self, *args: str, timeout: float
    ) -> tuple[int, str]:
        try:
            process = await asyncio.create_subprocess_exec(
                self.config.docker_executable,
                *args,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, _stderr = await asyncio.wait_for(
                process.communicate(), timeout=timeout
            )
            return (
                process.returncode or 0,
                stdout.decode("utf-8", errors="replace").strip(),
            )
        except (FileNotFoundError, OSError, TimeoutError):
            return 1, ""


def default_environments(config: Any) -> dict[str, ExecutionEnvironment]:
    return {
        "local": LocalEnvironment(config),
        "docker": DockerEnvironment(config),
    }


def safe_launch_description(launch: LaunchSpec) -> str:
    """A log-safe description that never includes stdin or environment values."""

    rendered = " ".join(
        shlex.quote(part)
        for part in (launch.program, *launch.args)
    )
    return rendered
