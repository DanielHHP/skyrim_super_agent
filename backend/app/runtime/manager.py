from __future__ import annotations

import asyncio
import codecs
import logging
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from app.core.config import Settings, get_settings
from app.runtime.adapters import (
    AgentAdapter,
    OutputParser,
    default_adapters,
)
from app.runtime.config import RuntimeConfig
from app.runtime.environments import (
    ExecutionEnvironment,
    ManagedProcess,
    default_environments,
    safe_launch_description,
)
from app.runtime.events import BufferMetrics, EventChannel, EventStream
from app.runtime.models import (
    AgentCapabilities,
    CleanupOutcome,
    CleanupUnconfirmedError,
    EnvironmentCapabilities,
    ExecutionStartError,
    LaunchSpec,
    ParsedOutput,
    ProtocolError,
    RunEventType,
    RunFailure,
    RunNotFoundError,
    RunRequest,
    RunResult,
    RunStatus,
    RuntimeSubmissionError,
    SelfCheck,
    utc_now,
)

runtime_log = logging.getLogger("superagent.runtime")


@dataclass
class _RunControl:
    run_id: str
    request: RunRequest
    adapter: AgentAdapter
    environment: ExecutionEnvironment
    launch: LaunchSpec
    channel: EventChannel
    result_future: asyncio.Future[RunResult]
    state_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    status: RunStatus = RunStatus.CREATED
    end_reason: str | None = None
    process: ManagedProcess | None = None
    parser: OutputParser | None = None
    started_at: datetime | None = None
    exit_code: int | None = None
    cleanup: CleanupOutcome | None = None
    protocol_error: str | None = None
    startup_error: tuple[str, str] | None = None
    error_event_emitted: bool = False
    output_visible: bool = False
    stderr_tail: str = ""
    runtime_task: asyncio.Task[None] | None = None
    timeout_task: asyncio.Task[None] | None = None
    retention_task: asyncio.Task[None] | None = None
    released: bool = False


class RunHandle:
    """Control handle for one accepted in-memory run."""

    def __init__(self, manager: RuntimeManager, control: _RunControl) -> None:
        self._manager = manager
        self._control = control

    @property
    def run_id(self) -> str:
        return self._control.run_id

    @property
    def status(self) -> RunStatus:
        self._manager._ensure_available(self._control)
        return self._control.status

    @property
    def buffer_metrics(self) -> BufferMetrics:
        return BufferMetrics(self._control.channel)

    @property
    def launch_description(self) -> str:
        self._manager._ensure_available(self._control)
        return safe_launch_description(self._control.launch)

    def events(self) -> EventStream:
        self._manager._ensure_available(self._control)
        return self._control.channel.claim_consumer()

    async def cancel(self) -> bool:
        self._manager._ensure_available(self._control)
        return await self._manager._cancel(self._control)

    async def wait(self) -> RunResult:
        self._manager._ensure_available(self._control)
        return await asyncio.shield(self._control.result_future)

    async def release(self) -> None:
        if self._control.released:
            return
        self._manager._ensure_available(self._control)
        if not self._control.result_future.done():
            await self._manager._cancel(self._control)
            await asyncio.shield(self._control.result_future)
        result = self._control.result_future.result()
        if not result.cleanup_confirmed:
            outcome = await self.retry_cleanup()
            if not outcome.confirmed:
                raise CleanupUnconfirmedError(
                    self.run_id, outcome.resource_id
                )
        self._control.released = True
        if self._control.retention_task is not None:
            self._control.retention_task.cancel()
        self._manager._records.pop(self.run_id, None)

    async def retry_cleanup(self) -> CleanupOutcome:
        self._manager._ensure_available(self._control)
        return await self._manager._retry_cleanup(self._control)


class RuntimeManager:
    def __init__(
        self,
        config: RuntimeConfig | None = None,
        *,
        adapters: dict[str, AgentAdapter] | None = None,
        environments: dict[str, ExecutionEnvironment] | None = None,
    ) -> None:
        if config is None:
            config = RuntimeConfig.from_settings(get_settings())
        config.validate()
        self.config = config
        self._adapters = adapters or default_adapters(config)
        self._environments = environments or default_environments(config)
        self._records: dict[str, _RunControl] = {}
        self._closing = False
        self._admission_lock = asyncio.Lock()
        self._admission_reserved = 0

    @classmethod
    def from_settings(cls, settings: Settings) -> RuntimeManager:
        return cls(RuntimeConfig.from_settings(settings))

    @property
    def adapters(self) -> dict[str, AgentAdapter]:
        return dict(self._adapters)

    @property
    def environments(self) -> dict[str, ExecutionEnvironment]:
        return dict(self._environments)

    def adapter_capabilities(self, name: str) -> AgentCapabilities:
        adapter = self._adapters.get(name)
        if adapter is None:
            raise RuntimeSubmissionError(
                "UNKNOWN_ADAPTER", f"unknown Agent adapter: {name}"
            )
        return adapter.capabilities

    def environment_capabilities(
        self, name: str
    ) -> EnvironmentCapabilities:
        environment = self._environments.get(name)
        if environment is None:
            raise RuntimeSubmissionError(
                "UNKNOWN_ENVIRONMENT",
                f"unknown execution environment: {name}",
            )
        return environment.capabilities

    def admission_available(self) -> bool:
        active = sum(
            1
            for control in self._records.values()
            if control.status
            in {
                RunStatus.CREATED,
                RunStatus.STARTING,
                RunStatus.RUNNING,
                RunStatus.STOPPING,
            }
        )
        return (
            active + self._admission_reserved
            < self.config.max_concurrency
        )

    async def self_check(self) -> list[SelfCheck]:
        adapter_checks = [
            adapter.self_check() for adapter in self._adapters.values()
        ]
        environment_checks = await asyncio.gather(
            *[
                environment.self_check()
                for environment in self._environments.values()
            ]
        )
        return [*adapter_checks, *environment_checks]

    async def submit(self, request: RunRequest) -> RunHandle:
        async with self._admission_lock:
            active = sum(
                1
                for control in self._records.values()
                if control.status
                in {
                    RunStatus.CREATED,
                    RunStatus.STARTING,
                    RunStatus.RUNNING,
                    RunStatus.STOPPING,
                }
            )
            if (
                active + self._admission_reserved
                >= self.config.max_concurrency
            ):
                raise RuntimeSubmissionError(
                    "RUNTIME_CAPACITY_EXCEEDED",
                    "runtime concurrency capacity is exhausted",
                )
            self._admission_reserved += 1
        try:
            return await self._submit_reserved(request)
        finally:
            async with self._admission_lock:
                self._admission_reserved -= 1

    async def _submit_reserved(
        self, request: RunRequest
    ) -> RunHandle:
        if self._closing:
            raise RuntimeSubmissionError(
                "RUNTIME_CLOSING", "runtime manager is shutting down"
            )
        if not request.goal.strip():
            raise RuntimeSubmissionError(
                "INVALID_GOAL", "runtime goal must not be empty"
            )
        timeout = (
            request.timeout_seconds
            if request.timeout_seconds is not None
            else self.config.default_timeout_seconds
        )
        if timeout <= 0:
            raise RuntimeSubmissionError(
                "INVALID_TIMEOUT", "runtime timeout must be positive"
            )

        adapter_name = (request.adapter or self.config.default_adapter).lower()
        environment_name = (
            request.environment or self.config.default_environment
        ).lower()
        adapter = self._adapters.get(adapter_name)
        if adapter is None:
            raise RuntimeSubmissionError(
                "UNKNOWN_ADAPTER",
                f"unknown Agent adapter: {adapter_name}",
            )
        environment = self._environments.get(environment_name)
        if environment is None:
            raise RuntimeSubmissionError(
                "UNKNOWN_ENVIRONMENT",
                f"unknown execution environment: {environment_name}",
            )

        if request.model_id and not adapter.capabilities.supports_model_id:
            raise RuntimeSubmissionError(
                "UNSUPPORTED_CAPABILITY",
                f"adapter {adapter_name} does not support model_id",
            )
        if (
            request.context_materials
            and not adapter.capabilities.supports_context_materials
        ):
            raise RuntimeSubmissionError(
                "UNSUPPORTED_CAPABILITY",
                f"adapter {adapter_name} does not support context materials",
            )
        if request.session_ref:
            if not adapter.capabilities.supports_session_resume:
                raise RuntimeSubmissionError(
                    "SESSION_RESUME_UNSUPPORTED",
                    f"adapter {adapter_name} does not support session resume",
                )
            if not environment.capabilities.supports_session_resume:
                raise RuntimeSubmissionError(
                    "SESSION_RESUME_UNSUPPORTED",
                    f"environment {environment_name} does not support "
                    "session resume",
                )

        if (
            request.external_mcp_servers
            and not adapter.capabilities.supports_external_mcp
        ):
            raise RuntimeSubmissionError(
                "EXTERNAL_MCP_UNSUPPORTED",
                f"adapter {adapter_name} cannot safely inject external MCP",
            )
        if (
            request.external_mcp_servers
            and not environment.capabilities.supports_external_mcp
        ):
            raise RuntimeSubmissionError(
                "EXTERNAL_MCP_ENVIRONMENT_UNSUPPORTED",
                f"environment {environment_name} has no approved external MCP "
                "network boundary",
            )

        adapter.validate_request(request)
        workspace = await asyncio.to_thread(
            environment.validate_workspace, Path(request.workspace)
        )
        normalized = replace(
            request,
            workspace=workspace,
            adapter=adapter_name,
            environment=environment_name,
            timeout_seconds=timeout,
        )
        run_id = str(uuid.uuid4())
        try:
            launch = adapter.build_launch(
                normalized, run_id, environment_name
            )
            await environment.preflight(launch)
        except (ExecutionStartError, RuntimeSubmissionError):
            raise
        except Exception as exc:
            raise RuntimeSubmissionError(
                "RUNTIME_CONFIGURATION_ERROR",
                "runtime launch configuration is invalid",
            ) from exc

        control = _RunControl(
            run_id=run_id,
            request=normalized,
            adapter=adapter,
            environment=environment,
            launch=launch,
            channel=EventChannel(run_id, self.config.event_buffer_bytes),
            result_future=asyncio.get_running_loop().create_future(),
        )
        self._records[run_id] = control
        control.runtime_task = asyncio.create_task(
            self._execute(control), name=f"runtime-{run_id}"
        )
        control.timeout_task = asyncio.create_task(
            self._timeout(control, timeout), name=f"runtime-timeout-{run_id}"
        )
        runtime_log.info(
            "runtime accepted",
            extra={
                "runtime_run_id": run_id,
                "runtime_adapter": adapter_name,
                "runtime_environment": environment_name,
                "runtime_status": RunStatus.CREATED.value,
                "request_id": normalized.request_id,
            },
        )
        runtime_log.info(
            "runtime launch prepared",
            extra={
                "runtime_run_id": run_id,
                "runtime_adapter": adapter_name,
                "runtime_environment": environment_name,
                "runtime_status": RunStatus.STARTING.value,
                "request_id": normalized.request_id,
            },
        )
        runtime_log.debug(
            "runtime launch description: %s",
            safe_launch_description(launch),
            extra={
                "runtime_run_id": run_id,
                "request_id": normalized.request_id,
            },
        )
        return RunHandle(self, control)

    async def lookup(self, run_id: str) -> RunHandle:
        control = self._records.get(run_id)
        if control is None or control.released:
            raise RunNotFoundError(run_id)
        return RunHandle(self, control)

    async def get_run(self, run_id: str) -> RunHandle:
        return await self.lookup(run_id)

    async def close(self) -> list[str]:
        self._closing = True
        controls = [
            control
            for control in self._records.values()
            if not control.result_future.done()
        ]
        await asyncio.gather(
            *[self._cancel(control) for control in controls],
            return_exceptions=True,
        )
        unconfirmed = [
            (
                control.cleanup.resource_id
                if control.cleanup and control.cleanup.resource_id
                else control.run_id
            )
            for control in self._records.values()
            if control.cleanup is not None
            and not control.cleanup.confirmed
        ]
        for resource_id in unconfirmed:
            runtime_log.warning(
                "runtime resource cleanup unconfirmed at shutdown: %s",
                resource_id,
                extra={
                    "runtime_status": "cleanup_unconfirmed",
                    "runtime_resource_id": resource_id,
                },
            )
        for control in list(self._records.values()):
            if control.retention_task is not None:
                control.retention_task.cancel()
            if control.timeout_task is not None:
                control.timeout_task.cancel()
        self._records.clear()
        return unconfirmed

    async def __aenter__(self) -> RuntimeManager:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        await self.close()

    def _ensure_available(self, control: _RunControl) -> None:
        if control.released or self._records.get(control.run_id) is not control:
            raise RunNotFoundError(control.run_id)

    async def _cancel(self, control: _RunControl) -> bool:
        if control.result_future.done():
            return False
        claimed = False
        async with control.state_lock:
            if control.end_reason is None:
                process = control.process
                if process is not None and process.returncode is not None:
                    control.end_reason = "natural"
                else:
                    control.end_reason = "cancelled"
                    control.status = RunStatus.STOPPING
                    claimed = True
        if claimed and control.process is not None:
            await self._stop_process(control)
        await asyncio.shield(control.result_future)
        return claimed

    async def _timeout(
        self, control: _RunControl, timeout_seconds: float
    ) -> None:
        try:
            await asyncio.sleep(timeout_seconds)
            if control.result_future.done():
                return
            claimed = False
            async with control.state_lock:
                if control.end_reason is None:
                    if (
                        control.process is not None
                        and control.process.returncode is not None
                    ):
                        control.end_reason = "natural"
                    else:
                        control.end_reason = "timed_out"
                        control.status = RunStatus.STOPPING
                        claimed = True
            if claimed and control.process is not None:
                await self._stop_process(control)
        except asyncio.CancelledError:
            return

    async def _stop_process(self, control: _RunControl) -> CleanupOutcome:
        process = control.process
        if process is None:
            return CleanupOutcome(
                confirmed=True,
                resource_id=None,
                detail="CLI process was not created",
            )
        try:
            outcome = await process.stop()
        except Exception:
            outcome = CleanupOutcome(
                confirmed=False,
                resource_id=process.resource_id,
                detail="cleanup failed",
            )
        control.cleanup = outcome
        return outcome

    async def _retry_cleanup(
        self, control: _RunControl
    ) -> CleanupOutcome:
        process = control.process
        if process is None:
            outcome = CleanupOutcome(
                confirmed=True,
                resource_id=None,
                detail="CLI process was not created",
            )
        else:
            outcome = await process.stop()
        control.cleanup = outcome
        return outcome

    async def _claim_end(self, control: _RunControl, reason: str) -> bool:
        async with control.state_lock:
            if control.end_reason is not None:
                return False
            control.end_reason = reason
            if control.status not in {
                RunStatus.SUCCEEDED,
                RunStatus.FAILED,
                RunStatus.CANCELLED,
                RunStatus.TIMED_OUT,
            }:
                control.status = RunStatus.STOPPING
            return True

    async def _execute(self, control: _RunControl) -> None:
        control.status = RunStatus.STARTING
        readers: list[asyncio.Task[None]] = []
        try:
            if control.end_reason is not None:
                await self._finalize(control)
                return
            try:
                process = await control.environment.start(
                    control.launch, control.run_id
                )
            except ExecutionStartError as exc:
                control.startup_error = (exc.code, exc.message)
                if exc.resource_id is not None or not exc.cleanup_confirmed:
                    control.cleanup = CleanupOutcome(
                        confirmed=exc.cleanup_confirmed,
                        resource_id=exc.resource_id,
                        detail=exc.message,
                    )
                await self._claim_end(control, "startup_failure")
                self._emit_error(
                    control, exc.code, exc.message, startup=True
                )
                await self._finalize(control)
                return
            except asyncio.CancelledError:
                raise
            except Exception:
                control.startup_error = (
                    "cli_start_failed",
                    "CLI process could not be started",
                )
                await self._claim_end(control, "startup_failure")
                self._emit_error(
                    control,
                    "cli_start_failed",
                    "CLI process could not be started",
                    startup=True,
                )
                await self._finalize(control)
                return

            control.process = process
            control.parser = control.adapter.output_parser()
            if hasattr(control.parser, "resumed"):
                control.parser.resumed = bool(control.request.session_ref)
            control.output_visible = control.end_reason is None
            readers = [
                asyncio.create_task(
                    self._read_stdout(control),
                    name=f"runtime-stdout-{control.run_id}",
                ),
                asyncio.create_task(
                    self._read_stderr(control),
                    name=f"runtime-stderr-{control.run_id}",
                ),
            ]
            if control.output_visible:
                control.status = RunStatus.RUNNING
                event = control.channel.emit(
                    RunEventType.STARTED,
                    data={"process_started": True},
                )
                if event is not None:
                    control.started_at = event.timestamp
            else:
                await self._stop_process(control)

            control.exit_code = await process.wait()
            await self._claim_end(control, "natural")
            _done, pending = await asyncio.wait(
                readers,
                timeout=self.config.cleanup_grace_seconds,
            )
            for reader in pending:
                reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
            if control.parser is not None:
                try:
                    for output in control.parser.finish():
                        await self._handle_parsed(control, output)
                except ProtocolError as exc:
                    self._mark_protocol_error(control, str(exc))

            if control.cleanup is None:
                control.cleanup = await process.cleanup()
            await self._finalize(control)
        except asyncio.CancelledError:
            if control.process is not None and control.cleanup is None:
                await self._stop_process(control)
            raise
        except Exception:
            if control.process is not None and control.cleanup is None:
                try:
                    control.cleanup = await control.process.stop()
                except Exception:
                    control.cleanup = CleanupOutcome(
                        confirmed=False,
                        resource_id=control.process.resource_id,
                        detail="cleanup failed",
                    )
            await self._claim_end(control, "execution_error")
            self._emit_error(
                control,
                "runtime_execution_error",
                "runtime execution failed",
            )
            await self._finalize(control)
        finally:
            for reader in readers:
                if not reader.done():
                    reader.cancel()
            if control.timeout_task is not None:
                control.timeout_task.cancel()

    async def _read_stdout(self, control: _RunControl) -> None:
        process = control.process
        parser = control.parser
        if process is None or process.stdout is None or parser is None:
            return
        while True:
            chunk = await process.stdout.read(64 * 1024)
            if not chunk:
                break
            if control.protocol_error is not None:
                continue
            try:
                outputs = parser.feed(chunk)
            except ProtocolError as exc:
                self._mark_protocol_error(control, str(exc))
                await self._stop_process(control)
                continue
            for output in outputs:
                await self._handle_parsed(control, output)

    async def _read_stderr(self, control: _RunControl) -> None:
        process = control.process
        if process is None or process.stderr is None:
            return
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        while True:
            chunk = await process.stderr.read(64 * 1024)
            if not chunk:
                break
            text = decoder.decode(chunk)
            if text:
                self._append_stderr_tail(control, text)
                if control.output_visible:
                    self._emit_output(control, text, "stderr")
        trailing = decoder.decode(b"", final=True)
        if trailing:
            self._append_stderr_tail(control, trailing)
            if control.output_visible:
                self._emit_output(control, trailing, "stderr")

    async def _handle_parsed(
        self, control: _RunControl, output: ParsedOutput
    ) -> None:
        if output.session_id and control.parser is not None:
            control.parser.session_id = output.session_id
        if output.usage is not None:
            control.parser.usage = output.usage  # type: ignore[union-attr]
            if control.output_visible:
                control.channel.emit(
                    RunEventType.USAGE,
                    data={"usage": output.usage.to_dict()},
                )
        if output.tool_event is not None and control.output_visible:
            control.channel.emit(
                RunEventType.TOOL,
                data=dict(output.tool_event),
            )
        if output.output and control.output_visible:
            self._emit_output(
                control,
                output.output,
                output.stream,
                raw_record=output.raw_record,
            )
        if output.result_text is not None and control.parser is not None:
            control.parser.result_text = output.result_text
        if output.is_error:
            self._emit_error(
                control,
                "adapter_error",
                self._sanitize(
                    control,
                    output.error_message or "Agent CLI reported an error",
                ),
            )

    def _emit_output(
        self,
        control: _RunControl,
        content: str,
        stream: str,
        *,
        raw_record: str | None = None,
    ) -> None:
        clipped, truncated = _clip_utf8(
            content, self.config.display_output_bytes
        )
        if not clipped:
            return
        data: dict[str, Any] = {
            "stream": stream,
            "truncated": truncated,
        }
        if raw_record is not None:
            data["raw_record"] = raw_record
        control.channel.emit(
            RunEventType.OUTPUT,
            content=clipped,
            data=data,
        )

    def _emit_error(
        self,
        control: _RunControl,
        code: str,
        message: str,
        *,
        startup: bool = False,
    ) -> None:
        if control.error_event_emitted:
            return
        control.error_event_emitted = True
        control.channel.emit(
            RunEventType.ERROR,
            content=self._sanitize(control, message)[-4096:],
            data={"code": code, "startup": startup},
        )

    def _mark_protocol_error(
        self, control: _RunControl, code: str
    ) -> None:
        if control.protocol_error is not None:
            return
        control.protocol_error = code
        control.end_reason = control.end_reason or "protocol_error"
        control.status = RunStatus.STOPPING
        self._emit_error(control, code, "Agent CLI protocol output is invalid")

    def _append_stderr_tail(
        self, control: _RunControl, text: str
    ) -> None:
        control.stderr_tail = (control.stderr_tail + text)[-4096:]

    async def _finalize(self, control: _RunControl) -> None:
        if control.result_future.done():
            return
        cleanup = control.cleanup
        cleanup_confirmed = cleanup.confirmed if cleanup else True
        status, failure = self._final_status(control, cleanup_confirmed)
        control.status = status
        ended_at = utc_now()
        parser = control.parser
        result = RunResult(
            run_id=control.run_id,
            status=status,
            result_text=(
                self._sanitize(control, parser.result_text)
                if parser is not None and parser.result_text is not None
                else None
            ),
            started_at=control.started_at,
            ended_at=ended_at,
            session_id=parser.session_id if parser else None,
            usage=parser.usage if parser else None,
            error=failure,
            exit_code=control.exit_code,
            cleanup_confirmed=cleanup_confirmed,
            resource_id=(
                cleanup.resource_id
                if cleanup
                else (
                    control.process.resource_id
                    if control.process is not None
                    else None
                )
            ),
        )
        if failure and failure.code not in {
            "adapter_error",
            "cli_start_failed",
            "protocol_record_invalid_json",
        }:
            self._emit_error(control, failure.code, failure.message)
        control.channel.finish(
            status=status.value,
            content=result.result_text,
            data={
                "exit_code": result.exit_code,
                "cleanup_confirmed": result.cleanup_confirmed,
                "session_id": result.session_id,
                "usage": result.usage.to_dict() if result.usage else None,
                "error": result.error.to_dict() if result.error else None,
            },
        )
        control.result_future.set_result(result)
        runtime_log.info(
            "runtime finished",
            extra={
                "runtime_run_id": control.run_id,
                "runtime_adapter": control.adapter.name,
                "runtime_environment": control.environment.name,
                "runtime_status": status.value,
                "runtime_unknown_event_types": (
                    parser.unknown_event_types if parser is not None else []
                ),
                "request_id": control.request.request_id,
            },
        )
        if cleanup_confirmed:
            control.retention_task = asyncio.create_task(
                self._retire(control),
                name=f"runtime-retention-{control.run_id}",
            )

    def _final_status(
        self, control: _RunControl, cleanup_confirmed: bool
    ) -> tuple[RunStatus, RunFailure | None]:
        resource_id = (
            control.cleanup.resource_id
            if control.cleanup is not None
            else (
                control.process.resource_id
                if control.process is not None
                else None
            )
        )
        if not cleanup_confirmed:
            return (
                RunStatus.FAILED,
                RunFailure(
                    code="cleanup_unconfirmed",
                    message=(
                        "process or container exit could not be confirmed; "
                        "the resource may still be running"
                    ),
                    resource_may_be_running=True,
                    resource_id=resource_id,
                ),
            )
        if control.end_reason == "cancelled":
            return RunStatus.CANCELLED, None
        if control.end_reason == "timed_out":
            return RunStatus.TIMED_OUT, None
        if control.protocol_error is not None:
            return (
                RunStatus.FAILED,
                RunFailure(
                    code=control.protocol_error,
                    message="Agent CLI protocol output could not be parsed",
                ),
            )
        if control.startup_error is not None:
            code, message = control.startup_error
            return RunStatus.FAILED, RunFailure(code=code, message=message)
        if control.end_reason == "execution_error":
            return (
                RunStatus.FAILED,
                RunFailure(
                    code="runtime_execution_error",
                    message="runtime execution failed",
                ),
            )

        parser = control.parser
        if parser is not None and parser.result_is_error:
            return (
                RunStatus.FAILED,
                RunFailure(
                    code="adapter_error",
                    message=self._sanitize(
                        control,
                        parser.result_text or "Agent CLI reported an error",
                    )[-4096:],
                ),
            )
        if control.exit_code not in (None, 0):
            message = f"Agent CLI exited with code {control.exit_code}"
            stderr = self._sanitize(control, control.stderr_tail.strip())
            if stderr:
                message += f": {stderr[-1024:]}"
            return (
                RunStatus.FAILED,
                RunFailure(code="non_zero_exit", message=message),
            )
        if parser is None or not parser.result_seen:
            return (
                RunStatus.FAILED,
                RunFailure(
                    code="missing_final_result",
                    message="Agent CLI exited without a parseable final result",
                ),
            )
        return RunStatus.SUCCEEDED, None

    def _sanitize(self, control: _RunControl, value: str) -> str:
        sanitized = value
        for secret in control.launch.environment.values():
            if secret and len(secret) >= 4:
                sanitized = sanitized.replace(secret, "[REDACTED]")
        sanitized = re.sub(
            r"(?i)(api[_-]?key|token|authorization)\s*[=:]\s*\S+",
            r"\1=[REDACTED]",
            sanitized,
        )
        sanitized = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[REDACTED]", sanitized)
        return sanitized

    async def _retire(self, control: _RunControl) -> None:
        try:
            await asyncio.sleep(self.config.handle_retention_seconds)
        except asyncio.CancelledError:
            return
        if self._records.get(control.run_id) is control:
            self._records.pop(control.run_id, None)


def _clip_utf8(value: str, max_bytes: int) -> tuple[str, bool]:
    encoded = value.encode("utf-8")
    if len(encoded) <= max_bytes:
        return value, False
    clipped = encoded[:max_bytes].decode("utf-8", errors="ignore")
    return clipped, True
