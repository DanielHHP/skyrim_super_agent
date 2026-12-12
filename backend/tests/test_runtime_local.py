from __future__ import annotations

import asyncio
import json
import shlex
import sys
from pathlib import Path

import pytest

from app.core.config import Settings
from app.runtime.adapters import MockAgentAdapter
from app.runtime.config import RuntimeConfig
from app.runtime.environments import (
    DockerEnvironment,
    ExecutionEnvironment,
    ManagedProcess,
)
from app.runtime.events import EventConsumerError
from app.runtime.manager import RuntimeManager
from app.runtime.models import (
    CleanupOutcome,
    CleanupUnconfirmedError,
    EnvironmentCapabilities,
    ExecutionStartError,
    LaunchSpec,
    RunEventType,
    RunRequest,
    RunStatus,
    RuntimeSubmissionError,
    SelfCheck,
)


def config(root: Path, **overrides) -> RuntimeConfig:
    values = {
        "allowed_workspace_roots": (root,),
        "event_buffer_bytes": 1024 * 1024,
        "display_output_bytes": 64 * 1024,
        "protocol_line_bytes": 2 * 1024 * 1024,
        "stop_grace_seconds": 0.2,
        "cleanup_grace_seconds": 0.2,
        "handle_retention_seconds": 0.1,
    }
    values.update(overrides)
    return RuntimeConfig(**values)


def workspace(root: Path, name: str = "workspace") -> Path:
    path = root / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def test_submit_is_immediate_single_consumer_and_repeated_wait(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(goal="分析会员提醒规则", workspace=workspace(tmp_path))
            )
            assert handle.status == RunStatus.CREATED

            stream = handle.events()
            with pytest.raises(EventConsumerError):
                handle.events()
            events = [event async for event in stream]

            assert events[0].type == RunEventType.STARTED
            assert events[-1].type == RunEventType.FINISHED
            assert [event.sequence for event in events] == list(
                range(1, len(events) + 1)
            )
            assert sum(
                event.type == RunEventType.FINISHED for event in events
            ) == 1
            usage = next(
                event for event in events if event.type == RunEventType.USAGE
            )
            assert usage.data["usage"]["source"] == "mock_test_data"

            first = await handle.wait()
            second = await handle.wait()
            assert first == second
            assert first.status == RunStatus.SUCCEEDED
            assert first.usage is not None
            assert first.usage.source == "mock_test_data"
            assert first.session_id.startswith("mock-")
            assert first.cleanup_confirmed is True
        finally:
            assert await manager.close() == []

    asyncio.run(scenario())


def test_consumer_leaving_early_does_not_cancel_run(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(goal="继续执行", workspace=workspace(tmp_path))
            )
            stream = handle.events()
            first = await anext(stream)
            assert first.type == RunEventType.STARTED

            result = await handle.wait()
            assert result.status == RunStatus.SUCCEEDED
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_stderr_is_consumed_as_output_and_nonzero_exit_fails(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="stdout and stderr",
                    workspace=workspace(tmp_path, "stderr"),
                    runtime_options={"scenario": "stderr"},
                )
            )
            events = [event async for event in handle.events()]
            result = await handle.wait()
            assert result.status == RunStatus.SUCCEEDED
            assert {
                event.data.get("stream")
                for event in events
                if event.type == RunEventType.OUTPUT
            } == {"stdout", "stderr"}

            failed = await manager.submit(
                RunRequest(
                    goal="failure",
                    workspace=workspace(tmp_path, "failure"),
                    runtime_options={"scenario": "failure"},
                )
            )
            failed_result = await failed.wait()
            failed_events = [event async for event in failed.events()]
            assert failed_result.status == RunStatus.FAILED
            assert failed_result.error is not None
            assert failed_result.error.code == "non_zero_exit"
            assert "secret-test-value" not in failed_result.error.message
            assert failed_events[-1].type == RunEventType.FINISHED
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_error_result_overrides_zero_exit(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="error result",
                    workspace=workspace(tmp_path),
                    runtime_options={"scenario": "error_result"},
                )
            )
            result = await handle.wait()
            assert result.status == RunStatus.FAILED
            assert result.exit_code == 0
            assert result.error is not None
            assert result.error.code == "adapter_error"
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_session_reference_is_passed_back_to_local_mock(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            root = workspace(tmp_path)
            first = await manager.submit(
                RunRequest(goal="first turn", workspace=root)
            )
            first_result = await first.wait()
            second = await manager.submit(
                RunRequest(
                    goal="second turn",
                    workspace=root,
                    session_ref=first_result.session_id,
                )
            )
            second_result = await second.wait()
            assert second_result.status == RunStatus.SUCCEEDED
            assert second_result.session_id == first_result.session_id
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_cancel_and_timeout_confirm_process_stop(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            cancelled = await manager.submit(
                RunRequest(
                    goal="cancel",
                    workspace=workspace(tmp_path, "cancel"),
                    timeout_seconds=30,
                    runtime_options={"scenario": "slow"},
                )
            )
            stream = cancelled.events()
            assert (await anext(stream)).type == RunEventType.STARTED
            assert await cancelled.cancel() is True
            cancel_result = await cancelled.wait()
            remaining = [event async for event in stream]
            assert cancel_result.status == RunStatus.CANCELLED
            assert cancel_result.cleanup_confirmed is True
            assert remaining[-1].type == RunEventType.FINISHED
            assert (
                sum(
                    event.type == RunEventType.FINISHED
                    for event in remaining
                )
                == 1
            )
            assert await cancelled.cancel() is False

            timed = await manager.submit(
                RunRequest(
                    goal="timeout",
                    workspace=workspace(tmp_path, "timeout"),
                    timeout_seconds=0.1,
                    runtime_options={"scenario": "slow"},
                )
            )
            timeout_result = await timed.wait()
            assert timeout_result.status == RunStatus.TIMED_OUT
            assert timeout_result.cleanup_confirmed is True
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_repeated_cancel_does_not_touch_another_run(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            first = await manager.submit(
                RunRequest(
                    goal="one",
                    workspace=workspace(tmp_path, "one"),
                    timeout_seconds=30,
                    runtime_options={"scenario": "slow"},
                )
            )
            second = await manager.submit(
                RunRequest(
                    goal="two",
                    workspace=workspace(tmp_path, "two"),
                    timeout_seconds=30,
                    runtime_options={"scenario": "slow"},
                )
            )
            await first.cancel()
            assert first.status == RunStatus.CANCELLED
            assert second.status in {
                RunStatus.STARTING,
                RunStatus.RUNNING,
            }
            await second.cancel()
            assert (await second.wait()).status == RunStatus.CANCELLED
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_unread_slow_consumer_has_bounded_buffer_and_final_result(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="large output",
                    workspace=workspace(tmp_path),
                    runtime_options={
                        "scenario": "large",
                        "output_count": "180",
                        "output_size": "8192",
                    },
                )
            )
            result = await handle.wait()
            metrics = handle.buffer_metrics
            assert result.status == RunStatus.SUCCEEDED
            assert metrics.bytes <= manager.config.event_buffer_bytes
            assert metrics.dropped_output_events > 0

            events = [event async for event in handle.events()]
            assert events[0].type == RunEventType.STARTED
            assert events[-1].type == RunEventType.FINISHED
            assert events[-1].data["buffer_truncated"] is True
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_validation_rejects_unknown_paths_capabilities_and_bad_options(
    tmp_path,
):
    async def scenario():
        root = tmp_path / "allowed"
        root.mkdir()
        outside = tmp_path / "outside"
        outside.mkdir()
        link = root / "link-outside"
        link.symlink_to(outside, target_is_directory=True)
        manager = RuntimeManager(config(root))
        try:
            invalid_requests = [
                RunRequest(
                    goal="unknown adapter",
                    workspace=workspace(root),
                    adapter="not-registered",
                ),
                RunRequest(
                    goal="unknown environment",
                    workspace=workspace(root),
                    environment="not-registered",
                ),
                RunRequest(
                    goal="outside",
                    workspace=outside,
                ),
                RunRequest(
                    goal="symlink outside",
                    workspace=link,
                ),
                RunRequest(
                    goal="missing",
                    workspace=root / "missing",
                ),
                RunRequest(
                    goal="docker resume",
                    workspace=workspace(root),
                    environment="docker",
                    session_ref="session-1",
                ),
                RunRequest(
                    goal="bad option",
                    workspace=workspace(root),
                    runtime_options={"scenario": "success", "executable": "x"},
                ),
                RunRequest(
                    goal="bad timeout",
                    workspace=workspace(root),
                    timeout_seconds=0,
                ),
            ]
            for request in invalid_requests:
                with pytest.raises(RuntimeSubmissionError):
                    await manager.submit(request)
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_mock_adapter_can_be_disabled(tmp_path):
    async def scenario():
        manager = RuntimeManager(
            config(
                tmp_path,
                mock_enabled=False,
                default_adapter="codex",
            )
        )
        try:
            assert "mock" not in manager.adapters
            assert "codex" in manager.adapters
            with pytest.raises(RuntimeSubmissionError) as caught:
                await manager.submit(
                    RunRequest(
                        goal="must not run mock",
                        workspace=workspace(tmp_path),
                        adapter="mock",
                    )
                )
            assert caught.value.code == "UNKNOWN_ADAPTER"
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_runtime_config_reads_mock_feature_switch(monkeypatch):
    monkeypatch.setenv("MOCK_FEATURES_ENABLED", "false")
    monkeypatch.setenv("RUNTIME_DEFAULT_ADAPTER", "codex")
    runtime_config = RuntimeConfig.from_settings(Settings())
    assert runtime_config.mock_enabled is False
    assert runtime_config.default_adapter == "codex"


def test_disabled_mock_rejects_mock_default_adapter(tmp_path):
    with pytest.raises(ValueError, match="runtime_default_adapter"):
        RuntimeManager(
            config(
                tmp_path,
                mock_enabled=False,
                default_adapter="mock",
            )
        )


def test_release_and_retention_make_handle_unavailable(tmp_path):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(goal="release", workspace=workspace(tmp_path))
            )
            await handle.wait()
            run_id = handle.run_id
            await handle.release()
            with pytest.raises(Exception, match="does not exist"):
                await handle.wait()
            with pytest.raises(Exception, match="does not exist"):
                await manager.lookup(run_id)

            retained = await manager.submit(
                RunRequest(
                    goal="retention", workspace=workspace(tmp_path, "second")
                )
            )
            retained_id = retained.run_id
            await retained.wait()
            await asyncio.sleep(0.15)
            with pytest.raises(Exception, match="does not exist"):
                await manager.lookup(retained_id)
        finally:
            await manager.close()

    asyncio.run(scenario())


class FakeManagedProcess(ManagedProcess):
    def __init__(self, resource_id: str = "container:test") -> None:
        self.stdout = asyncio.StreamReader()
        self.stdout.feed_eof()
        self.stderr = asyncio.StreamReader()
        self.stderr.feed_eof()
        self.resource_id = resource_id
        self._returncode: int | None = None
        self._exited = asyncio.Event()

    @property
    def returncode(self) -> int | None:
        return self._returncode

    async def wait(self) -> int:
        await self._exited.wait()
        assert self._returncode is not None
        return self._returncode

    async def stop(self) -> CleanupOutcome:
        if self._returncode is None:
            self._returncode = 137
            self._exited.set()
        return CleanupOutcome(
            confirmed=False,
            resource_id=self.resource_id,
            detail="fixture keeps resource",
        )

    async def cleanup(self) -> CleanupOutcome:
        return await self.stop()


class FakeEnvironment(ExecutionEnvironment):
    name = "local"
    capabilities = EnvironmentCapabilities(
        environment="local",
        requires_external_service=False,
        provides_isolation=False,
        supports_session_resume=True,
    )

    def __init__(self, root: Path, start_barrier: asyncio.Event | None = None):
        self.root = root
        self.start_barrier = start_barrier

    async def self_check(self) -> SelfCheck:
        return SelfCheck(
            name=self.name,
            kind="environment",
            registered=True,
            configuration_valid=True,
            dependency_available=True,
            detail="test",
        )

    def validate_workspace(self, path: Path) -> Path:
        path.mkdir(parents=True, exist_ok=True)
        return path.resolve()

    async def preflight(self, launch: LaunchSpec) -> None:
        return None

    async def start(self, launch: LaunchSpec, run_id: str) -> ManagedProcess:
        if self.start_barrier is not None:
            await self.start_barrier.wait()
        return FakeManagedProcess()


def test_cleanup_unconfirmed_is_reported_without_claiming_cancelled(
    tmp_path,
):
    async def scenario():
        manager = RuntimeManager(
            config(tmp_path),
            environments={"local": FakeEnvironment(tmp_path)},
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="unconfirmed",
                    workspace=workspace(tmp_path),
                    timeout_seconds=30,
                )
            )
            await asyncio.sleep(0)
            await handle.cancel()
            result = await handle.wait()
            assert result.status == RunStatus.FAILED
            assert result.error is not None
            assert result.error.code == "cleanup_unconfirmed"
            assert result.error.resource_may_be_running is True
            assert result.error.resource_id == "container:test"
            assert result.cleanup_confirmed is False
            await asyncio.sleep(0.15)
            retained = await manager.lookup(handle.run_id)
            assert retained.run_id == handle.run_id
            with pytest.raises(CleanupUnconfirmedError):
                await handle.release()
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_cancel_while_start_is_blocked_prevents_started_event(tmp_path):
    async def scenario():
        barrier = asyncio.Event()
        manager = RuntimeManager(
            config(tmp_path),
            environments={
                "local": FakeEnvironment(tmp_path, start_barrier=barrier)
            },
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="cancel startup",
                    workspace=workspace(tmp_path),
                    timeout_seconds=30,
                )
            )
            cancel_task = asyncio.create_task(handle.cancel())
            await asyncio.sleep(0.02)
            barrier.set()
            assert await cancel_task is True
            result = await handle.wait()
            events = [event async for event in handle.events()]
            assert result.status in {RunStatus.CANCELLED, RunStatus.FAILED}
            assert not any(
                event.type == RunEventType.STARTED for event in events
            )
            assert events[-1].type == RunEventType.FINISHED
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_stdout_and_stderr_are_drained_when_display_is_not_consumed(
    tmp_path,
):
    async def scenario():
        manager = RuntimeManager(
            config(tmp_path, event_buffer_bytes=1024)
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="both streams",
                    workspace=workspace(tmp_path),
                    runtime_options={
                        "scenario": "stderr",
                        "output_size": "8192",
                    },
                )
            )
            result = await handle.wait()
            assert result.status == RunStatus.SUCCEEDED
            assert handle.buffer_metrics.bytes <= 1024
            events = [event async for event in handle.events()]
            assert events[-1].type == RunEventType.FINISHED
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_single_display_output_is_clipped_to_utf8_byte_limit(tmp_path):
    async def scenario():
        manager = RuntimeManager(
            config(tmp_path, display_output_bytes=4096)
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="single large output",
                    workspace=workspace(tmp_path),
                    runtime_options={
                        "scenario": "large",
                        "output_count": "1",
                        "output_size": "8192",
                    },
                )
            )
            events = [event async for event in handle.events()]
            clipped = next(
                event
                for event in events
                if event.type == RunEventType.OUTPUT
                and event.data.get("truncated") is True
            )
            assert len(clipped.content.encode("utf-8")) <= 4096
            assert (await handle.wait()).status == RunStatus.SUCCEEDED
        finally:
            await manager.close()

    asyncio.run(scenario())


class StartFailureEnvironment(FakeEnvironment):
    async def start(self, launch: LaunchSpec, run_id: str) -> ManagedProcess:
        raise ExecutionStartError(
            "cli_start_failed", "fixture start failure"
        )


def test_start_failure_after_acceptance_has_no_started_event(tmp_path):
    async def scenario():
        manager = RuntimeManager(
            config(tmp_path),
            environments={"local": StartFailureEnvironment(tmp_path)},
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="start failure",
                    workspace=workspace(tmp_path),
                )
            )
            result = await handle.wait()
            events = [event async for event in handle.events()]
            assert result.status == RunStatus.FAILED
            assert result.started_at is None
            assert result.error is not None
            assert result.error.code == "cli_start_failed"
            assert events[0].type == RunEventType.ERROR
            assert not any(
                event.type == RunEventType.STARTED for event in events
            )
            assert sum(
                event.type == RunEventType.FINISHED for event in events
            ) == 1
        finally:
            await manager.close()

    asyncio.run(scenario())


class BadProtocolAdapter(MockAgentAdapter):
    def build_launch(
        self, request: RunRequest, run_id: str, environment: str
    ) -> LaunchSpec:
        script = (
            "import sys;"
            "sys.stdout.write('{not-json}\\\\n');"
            "sys.stdout.flush();"
            "sys.stderr.write('consumed-stderr\\\\n');"
            "sys.stderr.flush()"
        )
        return LaunchSpec(
            program=sys.executable,
            args=("-c", script),
            workspace=request.workspace,
            stdin=None,
            environment={},
            timeout_seconds=request.timeout_seconds or 5,
            description=("bad-protocol-fixture",),
        )


def test_invalid_protocol_stops_run_and_still_drains_stderr(tmp_path):
    async def scenario():
        base = config(tmp_path)
        manager = RuntimeManager(
            base,
            adapters={"bad": BadProtocolAdapter(base)},
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="bad protocol",
                    workspace=workspace(tmp_path),
                    adapter="bad",
                )
            )
            result = await handle.wait()
            events = [event async for event in handle.events()]
            assert result.status == RunStatus.FAILED
            assert result.error is not None
            assert result.error.code == "protocol_record_invalid_json"
            assert result.cleanup_confirmed is True
            assert any(
                event.type == RunEventType.OUTPUT
                and event.content is not None
                and event.content.startswith("consumed-stderr")
                for event in events
            )
            assert sum(
                event.type == RunEventType.FINISHED for event in events
            ) == 1
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_runtime_logs_have_run_and_request_ids_without_secret_output(
    tmp_path, stdout_logs
):
    async def scenario():
        manager = RuntimeManager(config(tmp_path))
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="log redaction",
                    workspace=workspace(tmp_path),
                    request_id="request-for-runtime-log",
                    runtime_options={"scenario": "failure"},
                )
            )
            result = await handle.wait()
            assert result.status == RunStatus.FAILED
            run_id = handle.run_id
        finally:
            await manager.close()
        return run_id

    run_id = asyncio.run(scenario())
    output = stdout_logs.readouterr().out
    records = [
        json.loads(line) for line in output.splitlines() if line.strip()
    ]
    runtime_records = [
        record
        for record in records
        if record.get("runtime_run_id") == run_id
    ]
    assert runtime_records
    assert all(
        record.get("request_id") == "request-for-runtime-log"
        for record in runtime_records
    )
    assert "secret-test-value" not in output
    assert "Mock 即将返回非零退出码" not in output


def test_docker_environment_values_do_not_appear_in_argv(tmp_path):
    base = config(tmp_path)
    environment = DockerEnvironment(base)
    launch = LaunchSpec(
        program="/usr/local/bin/example-cli",
        args=("--safe",),
        workspace=workspace(tmp_path),
        stdin=b"goal",
        environment={"TEST_API_TOKEN": "secret-docker-value"},
        timeout_seconds=10,
        description=("test",),
    )
    env_file = environment._write_environment_file(launch.environment)
    assert env_file is not None
    try:
        command = environment._create_command(launch, "test-container", env_file)
        rendered = " ".join(command)
        assert "--env-file" in command
        assert "secret-docker-value" not in rendered
        assert Path(env_file).read_text() == "TEST_API_TOKEN=secret-docker-value\n"
    finally:
        Path(env_file).unlink(missing_ok=True)


class DescendantAdapter(MockAgentAdapter):
    def build_launch(
        self, request: RunRequest, run_id: str, environment: str
    ) -> LaunchSpec:
        child = (
            "import pathlib,signal,time;"
            "signal.signal(signal.SIGTERM, signal.SIG_IGN);"
            "p=pathlib.Path('child.alive');"
            "\nwhile True:\n"
            " p.write_text(str(time.time()))\n"
            " time.sleep(0.05)\n"
        )
        parent = (
            "import subprocess,sys,time;"
            f"subprocess.Popen([sys.executable, '-c', {child!r}]);"
            "time.sleep(60)"
        )
        return LaunchSpec(
            program=sys.executable,
            args=("-c", parent),
            workspace=request.workspace,
            stdin=None,
            environment={},
            timeout_seconds=30,
            description=("descendant-fixture",),
        )


def test_local_stop_terminates_ignoring_descendant_process_group(tmp_path):
    async def scenario():
        base = config(tmp_path, stop_grace_seconds=0.2)
        manager = RuntimeManager(
            base, adapters={"descendant": DescendantAdapter(base)}
        )
        try:
            workdir = workspace(tmp_path)
            handle = await manager.submit(
                RunRequest(
                    goal="process tree",
                    workspace=workdir,
                    adapter="descendant",
                    timeout_seconds=30,
                )
            )
            heartbeat = workdir / "child.alive"
            for _ in range(50):
                if heartbeat.exists():
                    break
                await asyncio.sleep(0.02)
            assert heartbeat.exists()
            await handle.cancel()
            result = await handle.wait()
            assert result.status == RunStatus.CANCELLED
            assert result.cleanup_confirmed is True
            stopped_value = heartbeat.read_text()
            await asyncio.sleep(0.2)
            assert heartbeat.read_text() == stopped_value
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_codex_local_adapter_runs_exec_json_and_resume(tmp_path):
    args_file = tmp_path / "codex.args"
    stdin_file = tmp_path / "codex.stdin"
    fake_codex = tmp_path / "fake-codex"
    fake_codex.write_text(
        "#!/bin/sh\n"
        f"printf '%s\\n' \"$@\" > {shlex.quote(str(args_file))}\n"
        f"cat > {shlex.quote(str(stdin_file))}\n"
        "printf '%s\\n' '{\"type\":\"thread.started\","
        "\"thread_id\":\"01a1f45e-5b40-7250-a4f1-0376d248f39c\"}'\n"
        "printf '%s\\n' '{\"type\":\"item.completed\","
        "\"item\":{\"type\":\"agent_message\",\"text\":\"分析完成\"}}'\n"
        "printf '%s\\n' '{\"type\":\"turn.completed\","
        "\"usage\":{\"input_tokens\":100,\"cached_input_tokens\":40,"
        "\"cache_write_input_tokens\":0,\"output_tokens\":5,"
        "\"reasoning_output_tokens\":1}}'\n",
        encoding="utf-8",
    )
    fake_codex.chmod(0o755)

    async def scenario():
        manager = RuntimeManager(
            config(
                tmp_path,
                codex_executable=str(fake_codex),
            )
        )
        try:
            handle = await manager.submit(
                RunRequest(
                    goal="codex goal",
                    workspace=workspace(tmp_path),
                    adapter="codex",
                    model_id="gpt-5.5",
                )
            )
            result = await handle.wait()
            assert result.status == RunStatus.SUCCEEDED
            assert result.session_id == (
                "01a1f45e-5b40-7250-a4f1-0376d248f39c"
            )
            assert result.usage is not None
            assert result.usage.input_tokens == 60
            assert result.usage.cache_read_tokens == 40
            assert result.usage.reasoning_tokens == 1
            argv = args_file.read_text().splitlines()
            assert argv[:4] == [
                "exec",
                "--json",
                "--skip-git-repo-check",
                "--ignore-user-config",
            ]
            assert "read-only" in argv
            assert argv[argv.index("-m") + 1] == "gpt-5.5"
            assert "--dangerously-bypass-approvals-and-sandbox" not in argv
            assert stdin_file.read_text() == "codex goal"

            resumed = await manager.submit(
                RunRequest(
                    goal="resume",
                    workspace=workspace(tmp_path),
                    adapter="codex",
                    session_ref=result.session_id,
                    allowed_tools=("Bash",),
                )
            )
            resumed_result = await resumed.wait()
            assert resumed_result.status == RunStatus.SUCCEEDED
            argv = args_file.read_text().splitlines()
            assert "workspace-write" in argv
            assert "resume" in argv
            assert "01a1f45e-5b40-7250-a4f1-0376d248f39c" in argv
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_codex_user_config_switch_removes_ignore_flag(tmp_path):
    async def scenario():
        base = config(tmp_path, codex_use_user_config=True)
        manager = RuntimeManager(base)
        try:
            codex = manager.adapters["codex"]
            launch = codex.build_launch(
                RunRequest(
                    goal="use user config",
                    workspace=workspace(tmp_path),
                    adapter="codex",
                ),
                "run-id",
                "local",
            )
            assert "--ignore-user-config" not in launch.args
        finally:
            await manager.close()

    asyncio.run(scenario())


def test_codex_rejects_unsafe_session_reference_and_model(tmp_path):
    async def scenario():
        base = config(tmp_path)
        manager = RuntimeManager(base)
        try:
            for request in (
                RunRequest(
                    goal="bad session",
                    workspace=workspace(tmp_path),
                    adapter="codex",
                    session_ref="--dangerously-bypass-approvals-and-sandbox",
                ),
                RunRequest(
                    goal="bad model",
                    workspace=workspace(tmp_path),
                    adapter="codex",
                    model_id="--bad",
                ),
            ):
                with pytest.raises(RuntimeSubmissionError):
                    await manager.submit(request)
        finally:
            await manager.close()

    asyncio.run(scenario())
