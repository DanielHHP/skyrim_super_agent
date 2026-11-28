from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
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
    parser.add_argument(
        "--task-mode",
        choices=("generic", "coding", "content"),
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
    if args.task_mode:
        write_task_artifacts(args.task_mode)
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


def write_task_artifacts(task_mode: str) -> None:
    results = Path.cwd() / "results"
    results.mkdir(exist_ok=True)
    if task_mode == "coding":
        (results / "CHANGES.md").write_text(
            "# 会员功能变更说明（Mock 测试数据）\n\n"
            "## 修改范围\n\n"
            "- 增加会员权益为空时的提示。\n"
            "- 保留现有课程入口和会员状态判断。\n\n"
            "## 验证记录\n\n"
            "Mock 场景记录了确定性测试结果，不代表真实代码修改。\n",
            encoding="utf-8",
        )
        (results / "tests.txt").write_text(
            "Mock test data\nmember benefits empty: passed\n"
            "member benefits pro: passed\n",
            encoding="utf-8",
        )
        (results / "member_benefits.py").write_text(
            '"""Mock task deliverable; not a real model output."""\n\n'
            "def empty_benefits_message() -> str:\n"
            '    return "当前会员等级暂未配置权益，请联系管理员。"\n',
            encoding="utf-8",
        )
    elif task_mode == "content":
        (results / "member-learning-path.md").write_text(
            "# 会员学习路径草稿（Mock 测试数据）\n\n"
            "先明确本周目标，再选择基础、进阶或实战课程，完成练习后复盘。\n\n"
            "资料来源：SRC-001、SRC-002、SRC-003。\n\n"
            "待编辑确认：课程顺序、适用人群与发布时间。\n",
            encoding="utf-8",
        )
    else:
        (results / "delivery.md").write_text(
            "# 任务交付说明\n\n"
            "这是 Mock CLI 生成的测试文件，不代表真实模型输出。\n",
            encoding="utf-8",
        )


def main() -> int:
    args = parse_args()
    goal = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    try:
        return run(args, goal)
    except BrokenPipeError:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
