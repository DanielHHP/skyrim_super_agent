from __future__ import annotations

import argparse
import asyncio
import json
import os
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


async def call_mcp(goal: str) -> dict[str, Any]:
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    url = os.environ.get("SUPERAGENT_MCP_URL", "")
    token = os.environ.get("SUPERAGENT_MCP_TOKEN", "")
    draft_id = os.environ.get("SUPERAGENT_MCP_DRAFT_ID", "")
    expected_tools = {
        item
        for item in os.environ.get(
            "SUPERAGENT_MCP_TOOLS", ""
        ).split(",")
        if item
    }
    if not url or not token:
        raise RuntimeError("MCP configuration is missing")
    async with httpx2.AsyncClient(
        headers={"Authorization": f"Bearer {token}"}
    ) as http_client:
        transport = streamable_http_client(
            url,
            http_client=http_client,
            terminate_on_close=False,
        )
        async with Client(transport) as client:
            listing = await client.list_tools()
            tools = {tool.name for tool in listing.tools}
            if tools != expected_tools:
                raise RuntimeError(
                    "MCP tools/list did not match the grant"
                )
            if draft_id:
                result = await client.call_tool(
                    "create_task", {"draft_id": draft_id}
                )
            else:
                template_id: str | None = None
                if "会员" in goal or "代码" in goal:
                    template_id = "member-feature-code"
                elif "学习" in goal or "内容" in goal:
                    template_id = "member-learning-content"
                arguments: dict[str, Any] = {
                    "title": goal.strip().splitlines()[0][:80],
                    "goal": goal.strip(),
                    "acceptance_criteria": (
                        "核对目标、交付物与验证记录，由员工人工审阅。"
                    ),
                }
                if template_id:
                    arguments["input_template_id"] = template_id
                result = await client.call_tool(
                    "prepare_task", arguments
                )
            if result.is_error:
                text = " ".join(
                    str(item.text)
                    for item in result.content
                    if getattr(item, "type", None) == "text"
                )
                raise RuntimeError(text or "MCP tool call failed")
            structured = getattr(result, "structured_content", None)
            if isinstance(structured, dict):
                return structured
            for item in result.content:
                if getattr(item, "type", None) == "text":
                    parsed = json.loads(item.text)
                    if isinstance(parsed, dict):
                        return parsed
            raise RuntimeError("MCP tool returned no structured result")


def _structured_result(result: Any) -> dict[str, Any] | None:
    structured = getattr(result, "structured_content", None)
    if isinstance(structured, dict):
        return structured
    for item in getattr(result, "content", []):
        if getattr(item, "type", None) == "text":
            try:
                parsed = json.loads(item.text)
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(parsed, dict):
                return parsed
    return None


async def call_external_connectors(goal: str) -> None:
    import httpx2
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    raw = os.environ.get("SUPERAGENT_EXTERNAL_MCP_SERVERS", "[]")
    try:
        servers = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            "external MCP configuration is invalid"
        ) from exc
    if not isinstance(servers, list):
        raise RuntimeError("external MCP configuration is invalid")

    for server in servers:
        if not isinstance(server, dict):
            raise RuntimeError("external MCP server entry is invalid")
        connector_id = str(server.get("connector_id") or "")
        server_name = str(server.get("server_name") or "")
        display_name = str(server.get("display_name") or connector_id)
        url = str(server.get("url") or "")
        token = server.get("token")
        allowed = {
            str(item)
            for item in server.get("allowed_tools", [])
            if isinstance(item, str)
        }
        if (
            not connector_id
            or not server_name
            or not url
            or not allowed
            or not (token is None or isinstance(token, str))
        ):
            raise RuntimeError("external MCP server entry is invalid")
        headers = (
            {"Authorization": f"Bearer {token}"}
            if token
            else {}
        )
        mock_output(
            f"Mock 正在通过真实 MCP 协议连接外部 Connector：{display_name}。"
        )
        try:
            async with httpx2.AsyncClient(
                headers=headers,
                trust_env=False,
            ) as http_client:
                transport = streamable_http_client(
                    url,
                    http_client=http_client,
                    terminate_on_close=False,
                )
                async with Client(transport, raise_exceptions=True) as client:
                    listing = await client.list_tools()
                    visible = {tool.name for tool in listing.tools}
                    missing = allowed - visible
                    if missing:
                        raise RuntimeError(
                            "external MCP allowed tool was not discovered"
                        )

                    if "search_documents" in allowed:
                        result = await client.call_tool(
                            "search_documents",
                            {"query": goal.strip()[:120] or "会员"},
                        )
                        if result.is_error:
                            raise RuntimeError(
                                "external MCP search tool failed"
                            )
                        emit(
                            {
                                "type": "mock",
                                "event": "tool",
                                "connector_id": connector_id,
                                "server_name": server_name,
                                "tool_name": "search_documents",
                                "result_category": "success",
                                "test_data": True,
                            }
                        )
                        payload = _structured_result(result)
                        if payload:
                            mock_output(
                                "外部 Connector 真实协议返回（样例资料）："
                                + json.dumps(
                                    payload,
                                    ensure_ascii=False,
                                )[:1200]
                            )
                            documents = payload.get("documents")
                            if (
                                "read_document" in allowed
                                and isinstance(documents, list)
                                and documents
                                and isinstance(documents[0], dict)
                                and documents[0].get("id")
                            ):
                                document_id = str(documents[0]["id"])
                                read = await client.call_tool(
                                    "read_document",
                                    {"document_id": document_id},
                                )
                                if read.is_error:
                                    raise RuntimeError(
                                        "external MCP read tool failed"
                                    )
                                emit(
                                    {
                                        "type": "mock",
                                        "event": "tool",
                                        "connector_id": connector_id,
                                        "server_name": server_name,
                                        "tool_name": "read_document",
                                        "result_category": "success",
                                        "test_data": True,
                                    }
                                )
                                read_payload = _structured_result(read)
                                if read_payload:
                                    mock_output(
                                        "外部 Connector 文档正文（样例资料）："
                                        + json.dumps(
                                            read_payload,
                                            ensure_ascii=False,
                                        )[:1200]
                                    )
                    elif "read_document" in allowed:
                        result = await client.call_tool(
                            "read_document",
                            {"document_id": "SRC-101"},
                        )
                        if result.is_error:
                            raise RuntimeError(
                                "external MCP read tool failed"
                            )
                        emit(
                            {
                                "type": "mock",
                                "event": "tool",
                                "connector_id": connector_id,
                                "server_name": server_name,
                                "tool_name": "read_document",
                                "result_category": "success",
                                "test_data": True,
                            }
                        )
                        payload = _structured_result(result)
                        if payload:
                            mock_output(
                                "外部 Connector 真实协议返回（样例资料）："
                                + json.dumps(
                                    payload,
                                    ensure_ascii=False,
                                )[:1200]
                            )
                    else:
                        mock_output(
                            f"Connector {display_name} 已发现工具，但 Mock "
                            "只自动调用样例只读工具。"
                        )
        except Exception as exc:
            emit(
                {
                    "type": "mock",
                    "event": "tool",
                    "connector_id": connector_id,
                    "server_name": server_name,
                    "tool_name": "tools/list",
                    "result_category": "error",
                    "test_data": True,
                }
            )
            raise RuntimeError(
                f"external MCP connector {display_name} failed"
            ) from exc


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

    mcp_result: dict[str, Any] | None = None
    if os.environ.get("SUPERAGENT_MCP_URL"):
        try:
            mock_output("Mock 正在通过 MCP 协议发现平台工具。")
            mcp_result = asyncio.run(call_mcp(goal))
            if mcp_result.get("draft_id"):
                mock_output(
                    "已准备待确认任务草案 "
                    f"{mcp_result['draft_id']}（Mock 协议测试数据）。"
                )
            elif mcp_result.get("task_id"):
                mock_output(
                    "已通过 MCP 创建任务 "
                    f"{mcp_result['task_id']}，状态 "
                    f"{mcp_result.get('status')}（Mock 协议测试数据）。"
                )
        except Exception as exc:
            mock_output(
                "MCP 协议调用失败（Mock 测试数据）："
                + str(exc)[:300]
            )
            emit(
                {
                    "type": "mock",
                    "event": "finished",
                    "test_data": True,
                    "is_error": True,
                    "result": "MCP 工具调用失败，任务没有创建。",
                }
            )
            return 4

    if os.environ.get("SUPERAGENT_EXTERNAL_MCP_SERVERS"):
        try:
            asyncio.run(call_external_connectors(goal))
        except Exception as exc:
            mock_output(
                "外部 Connector MCP 协议调用失败（Mock 测试数据）："
                + str(exc)[:300]
            )
            emit(
                {
                    "type": "mock",
                    "event": "finished",
                    "test_data": True,
                    "is_error": True,
                    "result": "外部 Connector 调用失败，未伪造工具结果。",
                }
            )
            return 5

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
