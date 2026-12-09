from __future__ import annotations

import argparse
import asyncio
import base64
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
    # A Mock output record is a complete logical text segment. The newline
    # gives downstream safe streaming an explicit trusted boundary.
    if not content.endswith("\n"):
        content += "\n"
    emit(
        {
            "type": "mock",
            "event": "output",
            "content": content,
            "test_data": True,
        }
    )


def environment_goal(default: str) -> str:
    encoded = os.environ.get("SUPERAGENT_USER_GOAL_B64", "")
    if encoded:
        try:
            return base64.b64decode(encoded, validate=True).decode("utf-8")
        except (ValueError, UnicodeError):
            raise RuntimeError("SUPERAGENT_USER_GOAL_B64 is invalid")
    return os.environ.get("SUPERAGENT_USER_GOAL", default)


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
    parser.add_argument(
        "--inbox-mode",
        choices=("analysis", "advancement"),
    )
    parser.add_argument("--clarification", action="store_true")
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
    goal = environment_goal(goal)
    draft_id = os.environ.get("SUPERAGENT_MCP_DRAFT_ID", "")
    draft_type = os.environ.get("SUPERAGENT_MCP_DRAFT_TYPE", "")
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
                tool_name = (
                    "create_agent"
                    if draft_type == "agent"
                    else "create_task"
                )
                result = await client.call_tool(
                    tool_name, {"draft_id": draft_id}
                )
            else:
                listed_agents: list[dict[str, Any]] = []
                if "list_agents" in tools:
                    listed = await client.call_tool("list_agents", {})
                    if listed.is_error:
                        raise RuntimeError("MCP list_agents failed")
                    listed_payload = _structured_result(listed) or {}
                    raw_agents = listed_payload.get("agents")
                    if isinstance(raw_agents, list):
                        listed_agents = [
                            item
                            for item in raw_agents
                            if isinstance(item, dict)
                        ]
                wants_agent = (
                    "prepare_agent" in tools
                    and any(
                        keyword in goal
                        for keyword in (
                            "数字员工",
                            "新 Agent",
                            "新Agent",
                            "创建一个 Agent",
                            "创建一个Agent",
                        )
                    )
                )
                if wants_agent:
                    arguments = {
                        "name": (
                            "研发助手"
                            if "研发" in goal
                            else "内容助手"
                            if "内容" in goal
                            else "协作助手"
                        ),
                        "role_description": goal.strip()[:2000],
                        "personality": "清晰、严谨，交付前说明验证结果。",
                        "model_mode": "default",
                    }
                    result = await client.call_tool(
                        "prepare_agent", arguments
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
                    standard_agents = [
                        item
                        for item in listed_agents
                        if item.get("kind") == "standard"
                    ]
                    if standard_agents:
                        preferred = next(
                            (
                                item
                                for item in standard_agents
                                if "研发" in str(item.get("name") or "")
                            ),
                            standard_agents[0],
                        )
                        arguments["assignee_agent_id"] = preferred.get(
                            "agent_id"
                        )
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


def _exception_detail(exc: BaseException) -> str:
    parts = [f"{type(exc).__name__}: {exc}"]
    children = getattr(exc, "exceptions", ())
    if isinstance(children, tuple):
        for child in children[:3]:
            parts.append(f"{type(child).__name__}: {child}")
            grandchildren = getattr(child, "exceptions", ())
            if isinstance(grandchildren, tuple):
                for nested in grandchildren[:2]:
                    parts.append(f"{type(nested).__name__}: {nested}")
    return " | ".join(parts)[:1000]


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
    user_goal = environment_goal(goal)
    if args.inbox_mode == "analysis":
        payload = _extract_marked_json(user_goal, "INBOX_INPUT_JSON:")
        result = _inbox_analysis_result(payload)
        emit(
            {
                "type": "mock",
                "event": "session",
                "session_id": session_id,
                "test_data": True,
            }
        )
        mock_output(
            "Mock Inbox 分析完成；结果为确定性测试数据，不是真实模型输出。"
        )
        _emit_mock_usage()
        emit(
            {
                "type": "mock",
                "event": "finished",
                "test_data": True,
                "is_error": False,
                "result": json.dumps(
                    result, ensure_ascii=False, separators=(",", ":")
                ),
            }
        )
        return 0
    if args.inbox_mode == "advancement":
        payload = _extract_marked_json(
            user_goal, "INBOX_ADVANCEMENT_JSON:"
        )
        result = _inbox_advancement_result(payload)
        emit(
            {
                "type": "mock",
                "event": "session",
                "session_id": session_id,
                "test_data": True,
            }
        )
        mock_output(
            "Mock Inbox 澄清判断完成；结果为确定性测试数据。"
        )
        _emit_mock_usage()
        emit(
            {
                "type": "mock",
                "event": "finished",
                "test_data": True,
                "is_error": False,
                "result": json.dumps(
                    result, ensure_ascii=False, separators=(",", ":")
                ),
            }
        )
        return 0
    if (
        args.clarification
        and "按已确认清单 C1 检查" not in user_goal
    ):
        emit(
            {
                "type": "mock",
                "event": "session",
                "session_id": session_id,
                "test_data": True,
            }
        )
        mock_output(
            "Mock Task 需要员工确认检查清单（测试数据）。"
        )
        _emit_mock_usage()
        emit(
            {
                "type": "mock",
                "event": "finished",
                "test_data": True,
                "is_error": False,
                "result": json.dumps(
                    {
                        "type": "clarification",
                        "question": "这次按哪份已确认清单检查？",
                        "allowed_actions": ["answer"],
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            }
        )
        return 0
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
            mcp_result = asyncio.run(call_mcp(user_goal))
            if mcp_result.get("draft_id"):
                draft_kind = mcp_result.get("draft_type") or (
                    "agent"
                    if os.environ.get("SUPERAGENT_MCP_DRAFT_TYPE")
                    == "agent"
                    else "task"
                )
                mock_output(
                    "已准备待确认"
                    + ("数字员工" if draft_kind == "agent" else "任务")
                    + f"草案 {mcp_result['draft_id']}（Mock 协议测试数据）。"
                )
            elif mcp_result.get("agent_id"):
                mock_output(
                    "已通过 MCP 创建数字员工 "
                    f"{mcp_result['agent_id']}（Mock 协议测试数据）。"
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
                + _exception_detail(exc)[:800]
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
            asyncio.run(call_external_connectors(user_goal))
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
            + user_goal.strip().replace("\n", " ")[:120]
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
        _emit_mock_usage()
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


def _emit_mock_usage() -> None:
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


def _extract_marked_json(goal: str, marker: str) -> dict[str, Any]:
    offset = goal.find(marker)
    if offset < 0:
        raise RuntimeError("Mock Inbox input contract is missing")
    start = goal.find("{", offset + len(marker))
    if start < 0:
        raise RuntimeError("Mock Inbox input JSON is missing")
    try:
        payload, _end = json.JSONDecoder().raw_decode(goal[start:])
    except json.JSONDecodeError as exc:
        raise RuntimeError("Mock Inbox input JSON is invalid") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Mock Inbox input JSON must be an object")
    return payload


def _inbox_analysis_result(payload: dict[str, Any]) -> dict[str, Any]:
    batch_id = str(payload.get("batch_id") or "")
    raw_events = payload.get("events")
    events = [
        item
        for item in raw_events
        if isinstance(item, dict) and item.get("event_id")
    ] if isinstance(raw_events, list) else []
    candidates = [
        item
        for item in payload.get("task_candidates", [])
        if isinstance(item, dict) and item.get("task_id")
    ] if isinstance(payload.get("task_candidates"), list) else []
    proposals: list[dict[str, Any]] = []

    def add(
        key: str,
        disposition: str,
        event: dict[str, Any],
        explanation: str,
        **extra: Any,
    ) -> None:
        if len(proposals) >= 10:
            return
        proposals.append(
            {
                "proposal_key": key,
                "disposition": disposition,
                "source_event_ids": [str(event["event_id"])],
                "explanation": explanation,
                **extra,
            }
        )

    member_events: list[dict[str, Any]] = []
    has_existing = False
    for index, event in enumerate(events):
        text = str(event.get("text") or "")
        key = f"e{index + 1}"
        if "无需处理" in text:
            add(key, "ignore", event, "测试消息明确标记为无需处理。")
        elif "汇总" in text:
            add(key, "summary", event, "员工要求了解这一批消息的摘要。")
        elif "补偿" in text:
            add(
                key,
                "human_todo",
                event,
                "补偿策略属于员工作出的业务决定。",
                title="确认会员补偿方案",
                detail="消息询问是否补偿受影响会员，需要员工决定。",
            )
        elif "提醒" in text:
            add(
                key,
                "notify",
                event,
                "消息要求员工知悉，不创建外部通知或任务。",
                title="查看会员提醒异常",
            )
        if "已有任务" in text and candidates and not has_existing:
            add(
                key,
                "existing_task",
                event,
                "服务端候选任务与可信线程匹配。",
                existing_task_id=str(candidates[0]["task_id"]),
            )
            has_existing = True
        if "会员到期提醒没有发送" in text:
            member_events.append(event)

    if member_events:
        source_ids = [
            str(item["event_id"])
            for item in events
            if "补偿" not in str(item.get("text") or "")
        ][:10]
        if len(source_ids) < len(member_events):
            source_ids = [str(item["event_id"]) for item in member_events]
        proposals.insert(
            0,
            {
                "proposal_key": "member-reminder-task",
                "disposition": "task_candidate",
                "source_event_ids": source_ids,
                "explanation": "同线程消息给出了异常、复现资料和验收线索。",
                "title": "修复会员提醒",
                "goal": "排查并修复受控测试场景中的会员到期提醒未发送问题。",
                "acceptance_criteria": (
                    "依据复现步骤验证问题，完成修复并通过指定测试。"
                ),
            },
        )
    return {
        "batch_id": batch_id,
        "summary": (
            f"Mock 固定批次分析完成，共审阅 {len(events)} 条消息。"
            "这是确定性测试数据。"
        ),
        "proposals": proposals[:10],
    }


def _inbox_advancement_result(
    payload: dict[str, Any],
) -> dict[str, Any]:
    request_id = str(payload.get("request_id") or "")
    answer_value = str(payload.get("answer_value") or "")
    evidence_ref = str(payload.get("evidence_ref") or "")
    question = str(payload.get("question") or "")
    if (
        request_id
        and answer_value
        and evidence_ref
        and "清单" in question
        and "C1" in answer_value
    ):
        return {
            "action": "answer",
            "request_id": request_id,
            "evidence_refs": [evidence_ref],
            "answer": answer_value,
        }
    return {
        "action": "escalate",
        "request_id": request_id,
        "evidence_refs": [],
        "reason": "资料中没有登记可以自动代答的确定答案。",
    }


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
