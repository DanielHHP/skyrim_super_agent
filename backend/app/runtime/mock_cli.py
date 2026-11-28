from __future__ import annotations

import argparse
import json
import sys
import time
from typing import Any


def emit(record: dict[str, Any]) -> None:
    print(
        json.dumps(record, ensure_ascii=False, separators=(",", ":")),
        flush=True,
    )


def mock_output(content: str) -> None:
    emit(
        {
            "type": "mock",
            "event": "output",
            "content": content,
            "test_data": True,
        }
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="SuperAgent deterministic Mock Agent CLI"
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
    parser.add_argument("--session-id", default="mock-session")
    parser.add_argument("--resume-session")
    parser.add_argument("--model")
    parser.add_argument("--output-count", type=int, default=200)
    parser.add_argument("--output-size", type=int, default=8192)
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--exit-code", type=int)
    return parser.parse_args()


def run(args: argparse.Namespace, goal: str) -> int:
    session_id = args.resume_session or args.session_id
    emit(
        {
            "type": "mock",
            "event": "session",
            "session_id": session_id,
            "resumed": bool(args.resume_session),
            "test_data": True,
        }
    )

    if args.scenario == "slow":
        mock_output("Mock 慢输出开始（测试数据）。")
        time.sleep(60)
        mock_output("Mock 慢输出结束（测试数据）。")
    elif args.scenario == "large":
        count = max(1, min(args.output_count, 2000))
        size = max(1, min(args.output_size, 1024 * 1024))
        for index in range(count):
            mock_output(
                f"{index:04d}:" + ("输" * (size // 3))
            )
    elif args.scenario == "failure":
        mock_output("Mock 即将返回非零退出码（测试数据）。")
        print(
            "mock stderr: deliberate failure token=secret-test-value",
            file=sys.stderr,
            flush=True,
        )
        return args.exit_code if args.exit_code is not None else 3
    else:
        mock_output("Mock 运行时已接收目标。")
        mock_output(
            "测试目标摘要："
            + goal.strip().replace("\n", " ")[:120]
        )
        mock_output(
            "会员提醒规则分析完成（Mock 测试结果，不是真实模型输出）。"
        )
        if args.scenario == "stderr":
            print(
                "mock stderr: non-fatal diagnostic line",
                file=sys.stderr,
                flush=True,
            )

    if args.delay_ms > 0:
        time.sleep(min(args.delay_ms, 60_000) / 1000)

    if args.scenario != "failure":
        emit(
            {
                "type": "mock",
                "event": "usage",
                "test_data": True,
                "usage": {
                    "input_tokens": 12,
                    "output_tokens": 34,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                },
            }
        )
    is_error = args.scenario == "error_result"
    emit(
        {
            "type": "mock",
            "event": "finished",
            "test_data": True,
            "is_error": is_error,
            "result": (
                "Mock 场景要求返回错误（测试数据）。"
                if is_error
                else "Mock 运行成功（测试数据，不是真实模型结果）。"
            ),
        }
    )
    if args.exit_code is not None:
        return args.exit_code
    return 0


def main() -> int:
    args = parse_args()
    goal = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        return run(args, goal)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
