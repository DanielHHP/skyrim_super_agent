from __future__ import annotations

import argparse
import asyncio
import json
import uuid
from typing import Any

from app.runtime.manager import RuntimeManager
from app.runtime.models import RunEventType, RunRequest, RunStatus


def print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


async def run_demo(args: argparse.Namespace) -> int:
    manager = RuntimeManager()
    root = manager.config.allowed_workspace_roots[0]
    workspace = root / f"mock-demo-{uuid.uuid4().hex[:12]}"
    workspace.mkdir(parents=True, exist_ok=False)

    request = RunRequest(
        goal="分析会员提醒规则",
        workspace=workspace,
        adapter=args.adapter,
        environment=args.environment,
        timeout_seconds=args.timeout,
        runtime_options={"scenario": args.scenario}
        if args.adapter == "mock"
        else {},
    )
    try:
        handle = await manager.submit(request)
        print_json(
            {
                "stage": "accepted",
                "run_id": handle.run_id,
                "workspace": str(workspace),
                "adapter": args.adapter,
                "environment": args.environment,
                "request": {
                    "goal": request.goal,
                    "timeout_seconds": args.timeout,
                    "agent_type": args.adapter,
                    "environment_type": args.environment,
                },
            }
        )
        print_json(
            {
                "stage": "launch",
                "run_id": handle.run_id,
                "description": handle.launch_description,
            }
        )

        finished = 0
        async for event in handle.events():
            print_json({"stage": "event", **event.to_dict()})
            if event.type == RunEventType.FINISHED:
                finished += 1

        first = await handle.wait()
        second = await handle.wait()
        print_json({"stage": "result", **first.to_dict()})
        if first != second:
            raise RuntimeError("repeated wait returned a different result")
        if finished != 1:
            raise RuntimeError("finished event was not emitted exactly once")
        await handle.release()
        return 0 if first.status == RunStatus.SUCCEEDED else 1
    finally:
        await manager.close()


async def run_self_check() -> int:
    manager = RuntimeManager()
    try:
        checks = await manager.self_check()
        for check in checks:
            print_json({"stage": "self_check", **check.to_dict()})
        return 0
    finally:
        await manager.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the no-web SuperAgent CLI runtime demo"
    )
    parser.add_argument(
        "command",
        nargs="?",
        choices=("demo", "self-check"),
        default="demo",
    )
    parser.add_argument("--adapter", choices=("mock", "codex"), default="mock")
    parser.add_argument(
        "--environment", choices=("local", "docker"), default="local"
    )
    parser.add_argument(
        "--scenario",
        choices=(
            "success",
            "stderr",
            "failure",
            "error_result",
            "slow",
            "large",
        ),
        default="success",
    )
    parser.add_argument("--timeout", type=float, default=120)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.command == "self-check":
        return asyncio.run(run_self_check())
    return asyncio.run(run_demo(args))


if __name__ == "__main__":
    raise SystemExit(main())
