from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import uuid

import pytest

from app.core.config import PROJECT_ROOT
from app.runtime.config import RuntimeConfig
from app.runtime.manager import RuntimeManager
from app.runtime.models import RunEventType, RunRequest, RunStatus


def docker_enabled() -> bool:
    return os.environ.get("RUN_DOCKER_TESTS") == "1"


@pytest.fixture
def docker_manager():
    if not docker_enabled():
        pytest.skip("set RUN_DOCKER_TESTS=1 to run Docker integration tests")
    root = (
        PROJECT_ROOT
        / "run"
        / "runtime-docker-tests"
        / uuid.uuid4().hex
    )
    root.mkdir(parents=True)
    config = RuntimeConfig(
        allowed_workspace_roots=(root,),
        stop_grace_seconds=0.5,
        cleanup_grace_seconds=2,
    )
    manager = RuntimeManager(config)
    try:
        yield manager, root
    finally:
        asyncio.run(manager.close())
        shutil.rmtree(root, ignore_errors=True)


def assert_container_removed(resource_id: str | None) -> None:
    if not resource_id:
        return
    checked = subprocess.run(
        ["docker", "container", "inspect", resource_id],
        capture_output=True,
        check=False,
    )
    assert checked.returncode != 0


def test_docker_mock_success_cancel_timeout_failure_and_cleanup(
    docker_manager,
):
    manager, root = docker_manager

    async def scenario():
        workspace = root / "success"
        workspace.mkdir()
        success = await manager.submit(
            RunRequest(
                goal="docker success",
                workspace=workspace,
                environment="docker",
            )
        )
        success_events = [event async for event in success.events()]
        success_result = await success.wait()
        assert success_result.status == RunStatus.SUCCEEDED
        assert success_events[0].type == RunEventType.STARTED
        assert success_result.cleanup_confirmed is True
        assert_container_removed(success_result.resource_id)

        cancelled_workspace = root / "cancel"
        cancelled_workspace.mkdir()
        cancelled = await manager.submit(
            RunRequest(
                goal="docker cancel",
                workspace=cancelled_workspace,
                environment="docker",
                timeout_seconds=30,
                runtime_options={"scenario": "slow"},
            )
        )
        cancelled_stream = cancelled.events()
        assert (await anext(cancelled_stream)).type == RunEventType.STARTED
        assert await cancelled.cancel() is True
        cancelled_result = await cancelled.wait()
        assert cancelled_result.status == RunStatus.CANCELLED
        assert cancelled_result.cleanup_confirmed is True
        assert_container_removed(cancelled_result.resource_id)

        timeout_workspace = root / "timeout"
        timeout_workspace.mkdir()
        timed = await manager.submit(
            RunRequest(
                goal="docker timeout",
                workspace=timeout_workspace,
                environment="docker",
                timeout_seconds=1,
                runtime_options={"scenario": "slow"},
            )
        )
        timeout_result = await timed.wait()
        assert timeout_result.status == RunStatus.TIMED_OUT
        assert timeout_result.cleanup_confirmed is True
        assert_container_removed(timeout_result.resource_id)

        failure_workspace = root / "failure"
        failure_workspace.mkdir()
        failed = await manager.submit(
            RunRequest(
                goal="docker failure",
                workspace=failure_workspace,
                environment="docker",
                runtime_options={"scenario": "failure"},
            )
        )
        failed_result = await failed.wait()
        assert failed_result.status == RunStatus.FAILED
        assert failed_result.error is not None
        assert failed_result.error.code == "non_zero_exit"
        assert failed_result.cleanup_confirmed is True
        assert_container_removed(failed_result.resource_id)

    asyncio.run(scenario())
