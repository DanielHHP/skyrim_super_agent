from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.runtime.models import (
    AgentCapabilities,
    LaunchSpec,
    ParsedOutput,
    ProtocolError,
    RunRequest,
    RuntimeSubmissionError,
    SelfCheck,
    Usage,
)
from app.runtime.protocol import ByteLineFramer

MOCK_SCENARIOS = {
    "success",
    "stderr",
    "failure",
    "error_result",
    "slow",
    "large",
}

# Only trusted server configuration is accepted. User input cannot select an
# arbitrary executable or add an argv/environment variable.
TRUSTED_RUNTIME_OPTIONS = {
    "scenario",
    "task_mode",
    "output_count",
    "output_size",
    "delay_ms",
    "exit_code",
    "inbox_mode",
    "clarification",
}
MOCK_TASK_MODES = {"generic", "coding", "content"}
MOCK_INBOX_MODES = {"analysis", "advancement"}


class OutputParser(ABC):
    def __init__(self, max_line_bytes: int) -> None:
        self._framer = ByteLineFramer(max_line_bytes)
        self.session_id: str | None = None
        self.result_text: str | None = None
        self.usage: Usage | None = None
        self.protocol_error: str | None = None
        self.result_seen = False
        self.result_is_error = False
        self.unknown_event_types: list[str] = []

    def feed(self, chunk: bytes) -> list[ParsedOutput]:
        parsed: list[ParsedOutput] = []
        for line in self._framer.feed(chunk):
            parsed.extend(self._parse_line(line))
        return parsed

    def finish(self) -> list[ParsedOutput]:
        parsed: list[ParsedOutput] = []
        for line in self._framer.finish():
            parsed.extend(self._parse_line(line))
        return parsed

    def _parse_line(self, line: str) -> list[ParsedOutput]:
        if not line.strip():
            return []
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ProtocolError("protocol_record_invalid_json") from exc
        if not isinstance(record, dict):
            raise ProtocolError("protocol_record_not_object")
        outputs = self.parse_record(record)
        for output in outputs:
            self._observe(output)
        return outputs

    def _observe(self, output: ParsedOutput) -> None:
        if output.session_id:
            self.session_id = output.session_id
        if output.usage is not None:
            self.usage = output.usage
        if output.result_text is not None:
            self.result_text = output.result_text
        if output.is_error and output.terminal_error:
            self.result_is_error = True

    @abstractmethod
    def parse_record(self, record: dict[str, Any]) -> list[ParsedOutput]:
        raise NotImplementedError


class MockOutputParser(OutputParser):
    def parse_record(self, record: dict[str, Any]) -> list[ParsedOutput]:
        if record.get("type") != "mock":
            return []
        event = record.get("event")
        if event == "session":
            session_id = record.get("session_id")
            return [
                ParsedOutput(
                    session_id=session_id
                    if isinstance(session_id, str)
                    else None
                )
            ]
        if event == "output":
            content = record.get("content")
            if not isinstance(content, str):
                raise ProtocolError("mock_output_missing_content")
            return [
                ParsedOutput(
                    output=content,
                    stream="stdout",
                    raw_record=json.dumps(record, ensure_ascii=False),
                )
            ]
        if event == "usage":
            raw_usage = record.get("usage")
            if not isinstance(raw_usage, dict):
                raise ProtocolError("mock_usage_missing")
            return [ParsedOutput(usage=_mock_usage(raw_usage))]
        if event == "tool":
            return [
                ParsedOutput(
                    tool_event={
                        "connector_id": record.get("connector_id"),
                        "server_name": record.get("server_name"),
                        "tool_name": record.get("tool_name"),
                        "result_category": record.get(
                            "result_category", "error"
                        ),
                    }
                )
            ]
        if event == "finished":
            if self.result_seen:
                raise ProtocolError("mock_duplicate_finished")
            self.result_seen = True
            text = record.get("result")
            is_error = bool(record.get("is_error"))
            return [
                ParsedOutput(
                    result_text=text if isinstance(text, str) else "",
                    is_error=is_error,
                    error_message=(
                        text
                        if is_error and isinstance(text, str)
                        else "mock_error_result"
                        if is_error
                        else None
                    ),
                )
            ]
        # Mock protocol versions may add bookkeeping message kinds.
        return []


class CodexOutputParser(OutputParser):
    """Maps ``codex exec --json`` JSONL records.

    Protocol fields target the recorded Codex CLI 0.154 samples in the
    reference project and were checked against the local codex-cli 0.164
    ``exec --help`` contract.
    """

    def __init__(
        self, max_line_bytes: int, *, resumed: bool = False
    ) -> None:
        super().__init__(max_line_bytes)
        self.resumed = resumed
        self._last_agent_message = ""

    def parse_record(self, record: dict[str, Any]) -> list[ParsedOutput]:
        record_type = record.get("type")
        if record_type == "thread.started":
            thread_id = record.get("thread_id")
            if isinstance(thread_id, str) and thread_id:
                try:
                    uuid.UUID(thread_id)
                except ValueError as exc:
                    raise ProtocolError(
                        "codex_invalid_thread_id"
                    ) from exc
            return [
                ParsedOutput(
                    session_id=thread_id
                    if isinstance(thread_id, str) and thread_id
                    else None
                )
            ]
        if record_type == "item.completed":
            item = record.get("item")
            if not isinstance(item, dict):
                return []
            item_type = item.get("type")
            if item_type == "agent_message":
                text = item.get("text")
                if not isinstance(text, str):
                    return []
                self._last_agent_message = text
                return [ParsedOutput(output=text)]
            if item_type == "mcp_tool_call":
                status = item.get("status")
                is_error = item.get("isError")
                category = (
                    "success"
                    if status in {"completed", "success"}
                    or (status is None and is_error is False)
                    else "denied"
                    if status == "denied"
                    else "error"
                )
                return [
                    ParsedOutput(
                        tool_event={
                            "connector_id": None,
                            "server_name": item.get("server"),
                            "tool_name": item.get("tool"),
                            "result_category": category,
                        }
                    )
                ]
            # Reasoning is model-internal. Tool items and configuration
            # warnings are not part of the 06 display/result contract.
            known_item_types = {
                "reasoning",
                "error",
                "command_execution",
                "file_change",
                "web_search",
            }
            if (
                isinstance(item_type, str)
                and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", item_type)
                and item_type not in known_item_types
            ):
                key = f"item.{item_type}"
                if key not in self.unknown_event_types:
                    self.unknown_event_types.append(key)
            return []
        if record_type == "item.started":
            return []
        if record_type in {"turn.started", "item.updated"}:
            return []
        if record_type == "turn.completed":
            if self.result_seen:
                raise ProtocolError("codex_duplicate_turn_completed")
            self.result_seen = True
            return [
                ParsedOutput(
                    result_text=self._last_agent_message,
                    usage=self._turn_usage(record.get("usage")),
                )
            ]
        if record_type == "turn.failed":
            if self.result_seen:
                raise ProtocolError("codex_result_after_failure")
            self.result_seen = True
            error = record.get("error")
            message = (
                error.get("message")
                if isinstance(error, dict)
                else None
            )
            if not isinstance(message, str) or not message:
                message = "Codex turn failed"
            return [
                ParsedOutput(
                    result_text=message,
                    is_error=True,
                    error_message=message,
                    usage=self._turn_usage(record.get("usage")),
                )
            ]
        if record_type == "error":
            message = record.get("message")
            if not isinstance(message, str) or not message:
                message = "Codex reported an error"
            return [
                ParsedOutput(
                    is_error=True,
                    terminal_error=False,
                    error_message=message,
                )
            ]
        if (
            isinstance(record_type, str)
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", record_type)
            and record_type not in self.unknown_event_types
        ):
            self.unknown_event_types.append(record_type)
        return []

    def _turn_usage(self, raw: Any) -> Usage | None:
        if not isinstance(raw, dict):
            return None
        raw_input = _int_or_none(raw.get("input_tokens"))
        cache_read = _int_or_none(raw.get("cached_input_tokens"))
        cache_write = _int_or_none(raw.get("cache_write_input_tokens"))
        output = _int_or_none(raw.get("output_tokens"))
        reasoning = _int_or_none(raw.get("reasoning_output_tokens"))
        if raw_input is None:
            input_tokens = None
        elif cache_read is None and cache_write is None:
            input_tokens = raw_input
        else:
            input_tokens = max(
                0, raw_input - (cache_read or 0) - (cache_write or 0)
            )
        if all(
            value is None
            for value in (
                input_tokens,
                output,
                cache_read,
                cache_write,
                reasoning,
            )
        ):
            return None
        return Usage(
            input_tokens=input_tokens,
            output_tokens=output,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            reasoning_tokens=reasoning,
            cost_usd=None,
            cost_source=None,
            is_cumulative=True if self.resumed else False,
            source="codex_turn_completed",
        )


def _mock_usage(raw: dict[str, Any]) -> Usage:
    return Usage(
        input_tokens=_int_or_none(raw.get("input_tokens")),
        output_tokens=_int_or_none(raw.get("output_tokens")),
        cache_read_tokens=_int_or_none(raw.get("cache_read_tokens")),
        cache_write_tokens=_int_or_none(raw.get("cache_write_tokens")),
        cost_usd=None,
        cost_source=None,
        is_cumulative=False,
        source="mock_test_data",
    )


def _int_or_none(value: Any) -> int | None:
    return (
        int(value)
        if isinstance(value, (int, float))
        and not isinstance(value, bool)
        else None
    )


class AgentAdapter(ABC):
    name: str
    capabilities: AgentCapabilities

    @abstractmethod
    def validate_request(self, request: RunRequest) -> None:
        raise NotImplementedError

    @abstractmethod
    def build_launch(
        self,
        request: RunRequest,
        run_id: str,
        environment: str,
    ) -> LaunchSpec:
        raise NotImplementedError

    @abstractmethod
    def output_parser(self) -> OutputParser:
        raise NotImplementedError

    @abstractmethod
    def self_check(self) -> SelfCheck:
        raise NotImplementedError

    def _stdin(self, request: RunRequest) -> bytes:
        parts: list[str] = []
        if request.context_materials:
            parts.append("服务端提供的上下文资料：")
            parts.extend(request.context_materials)
            parts.append("")
        parts.append(request.goal)
        return ("\n".join(parts)).encode("utf-8")


@dataclass
class MockAgentAdapter(AgentAdapter):
    config: Any
    name: str = "mock"
    capabilities: AgentCapabilities = field(
        init=False,
        default_factory=lambda: AgentCapabilities(
            adapter="mock",
            supports_model_id=True,
            supports_context_materials=True,
            supports_session_resume=True,
            supports_configuration=True,
            returns_usage=True,
            supports_external_mcp=True,
        ),
    )

    def validate_request(self, request: RunRequest) -> None:
        unknown = set(request.runtime_options) - TRUSTED_RUNTIME_OPTIONS
        if unknown:
            raise RuntimeSubmissionError(
                "INVALID_RUNTIME_OPTIONS",
                "unsupported mock runtime options: "
                + ", ".join(sorted(unknown)),
            )
        scenario = request.runtime_options.get(
            "scenario", self.config.mock_scenario
        )
        if scenario not in MOCK_SCENARIOS:
            raise RuntimeSubmissionError(
                "INVALID_MOCK_SCENARIO",
                f"unsupported mock scenario: {scenario}",
            )
        task_mode = request.runtime_options.get("task_mode")
        if task_mode is not None and task_mode not in MOCK_TASK_MODES:
            raise RuntimeSubmissionError(
                "INVALID_MOCK_TASK_MODE",
                f"unsupported mock task mode: {task_mode}",
            )
        inbox_mode = request.runtime_options.get("inbox_mode")
        if (
            inbox_mode is not None
            and inbox_mode not in MOCK_INBOX_MODES
        ):
            raise RuntimeSubmissionError(
                "INVALID_MOCK_INBOX_MODE",
                f"unsupported mock inbox mode: {inbox_mode}",
            )
        clarification = request.runtime_options.get("clarification")
        if clarification not in {None, "true"}:
            raise RuntimeSubmissionError(
                "INVALID_MOCK_CLARIFICATION",
                "clarification must be true when supplied",
            )

    def build_launch(
        self,
        request: RunRequest,
        run_id: str,
        environment: str,
    ) -> LaunchSpec:
        scenario = request.runtime_options.get(
            "scenario", self.config.mock_scenario
        )
        mock_program = (
            str(Path(__file__).with_name("mock_cli.py"))
            if environment == "local"
            else "/app/app/runtime/mock_cli.py"
        )
        args = [mock_program, "--scenario", scenario]
        if "task_mode" in request.runtime_options:
            args.extend(
                ["--task-mode", request.runtime_options["task_mode"]]
            )
        if "inbox_mode" in request.runtime_options:
            args.extend(
                ["--inbox-mode", request.runtime_options["inbox_mode"]]
            )
        if request.runtime_options.get("clarification") == "true":
            args.append("--clarification")
        if request.session_ref:
            args.extend(["--resume-session", request.session_ref])
        else:
            args.extend(["--session-id", f"mock-{run_id}"])
        for option in (
            "output_count",
            "output_size",
            "delay_ms",
            "exit_code",
        ):
            if option in request.runtime_options:
                args.extend(
                    [f"--{option.replace('_', '-')}", request.runtime_options[option]]
                )
        if request.model_id:
            args.extend(["--model", request.model_id])

        program = (
            sys.executable
            if environment == "local"
            else "/usr/local/bin/python"
        )
        env = {
            "PYTHONPATH": str(
                Path(__file__).resolve().parents[2]
                if environment == "local"
                else "/app"
            ),
        }
        if environment == "local":
            env["SUPERAGENT_USER_GOAL"] = request.goal
        else:
            env["SUPERAGENT_USER_GOAL_B64"] = base64.b64encode(
                request.goal.encode("utf-8")
            ).decode("ascii")
        if request.mcp_server_url and request.mcp_token:
            env.update(
                {
                    "SUPERAGENT_MCP_URL": request.mcp_server_url,
                    "SUPERAGENT_MCP_TOKEN": request.mcp_token,
                    "SUPERAGENT_MCP_TOOLS": ",".join(
                        request.mcp_allowed_tools
                    ),
                    "SUPERAGENT_MCP_DRAFT_ID": (
                        request.mcp_draft_id or ""
                    ),
                    "SUPERAGENT_MCP_DRAFT_TYPE": (
                        request.mcp_draft_type or ""
                    ),
                }
            )
        if request.external_mcp_servers:
            env["SUPERAGENT_EXTERNAL_MCP_SERVERS"] = json.dumps(
                [
                    {
                        "connector_id": server.connector_id,
                        "display_name": server.display_name,
                        "server_name": server.server_name,
                        "url": server.url,
                        "token": server.token,
                        "allowed_tools": list(server.allowed_tools),
                    }
                    for server in request.external_mcp_servers
                ],
                ensure_ascii=False,
                separators=(",", ":"),
            )
        description = (
            "mock-cli",
            "local-python" if environment == "local" else "container-python",
            scenario,
        )
        return LaunchSpec(
            program=program,
            args=tuple(args),
            workspace=request.workspace,
            stdin=self._stdin(request),
            environment=env,
            timeout_seconds=request.timeout_seconds
            or self.config.default_timeout_seconds,
            description=description,
        )

    def output_parser(self) -> OutputParser:
        return MockOutputParser(self.config.protocol_line_bytes)

    def self_check(self) -> SelfCheck:
        available = bool(sys.executable and Path(sys.executable).is_file())
        return SelfCheck(
            name=self.name,
            kind="adapter",
            registered=True,
            configuration_valid=True,
            dependency_available=available,
            detail=(
                "mock adapter uses a local Python test double; "
                "its output is not a real model result"
            ),
        )


@dataclass
class CodexAgentAdapter(AgentAdapter):
    config: Any
    name: str = "codex"
    capabilities: AgentCapabilities = field(
        init=False,
        default_factory=lambda: AgentCapabilities(
            adapter="codex",
            supports_model_id=True,
            supports_context_materials=True,
            supports_session_resume=True,
            supports_configuration=True,
            returns_usage=True,
            supports_external_mcp=True,
        ),
    )

    def validate_request(self, request: RunRequest) -> None:
        if request.runtime_options:
            raise RuntimeSubmissionError(
                "INVALID_RUNTIME_OPTIONS",
                "codex adapter does not accept per-run runtime options",
            )
        if request.model_id and request.model_id.startswith("-"):
            raise RuntimeSubmissionError(
                "INVALID_MODEL_ID", "model_id must not begin with '-'"
            )
        if request.session_ref:
            try:
                uuid.UUID(request.session_ref)
            except ValueError as exc:
                raise RuntimeSubmissionError(
                    "INVALID_SESSION_REF",
                    "Codex session_ref must be a thread UUID",
                ) from exc

    def build_launch(
        self,
        request: RunRequest,
        run_id: str,
        environment: str,
    ) -> LaunchSpec:
        write_tools = {
            "Bash",
            "Edit",
            "Write",
            "MultiEdit",
            "NotebookEdit",
        }
        sandbox = (
            "workspace-write"
            if any(tool in write_tools for tool in request.allowed_tools)
            else "read-only"
        )
        args = [
            "exec",
            "--json",
            "--skip-git-repo-check",
        ]
        if not self.config.codex_use_user_config:
            args.append("--ignore-user-config")
        args.extend(["--color", "never", "-s", sandbox])
        if request.mcp_server_url and request.mcp_token:
            args.extend(
                [
                    "-c",
                    "mcp_servers.superagent.url="
                    + json.dumps(request.mcp_server_url),
                    "-c",
                    "mcp_servers.superagent.bearer_token_env_var="
                    + json.dumps("SUPERAGENT_MCP_TOKEN"),
                    "-c",
                    "mcp_servers.superagent.tool_timeout_sec=60",
                    "-c",
                    "mcp_servers.superagent.default_tools_approval_mode="
                    + json.dumps("approve"),
                ]
            )
        external_environment: dict[str, str] = {}
        for server in request.external_mcp_servers:
            prefix = f"mcp_servers.{server.server_name}"
            args.extend(
                [
                    "-c",
                    f"{prefix}.url={json.dumps(server.url)}",
                    "-c",
                    f"{prefix}.enabled_tools="
                    + json.dumps(list(server.allowed_tools)),
                    "-c",
                    f"{prefix}.tool_timeout_sec=60",
                    "-c",
                    f"{prefix}.startup_timeout_sec=20",
                    "-c",
                    f"{prefix}.default_tools_approval_mode="
                    + json.dumps("approve"),
                ]
            )
            if server.token:
                token_var = (
                    "SUPERAGENT_CONNECTOR_TOKEN_"
                    + server.server_name.upper()
                )
                args.extend(
                    [
                        "-c",
                        f"{prefix}.bearer_token_env_var="
                        + json.dumps(token_var),
                    ]
                )
                external_environment[token_var] = server.token
        if request.session_ref:
            args.extend(
                ["resume", "-m", request.model_id]
                if request.model_id
                else ["resume"]
            )
            args.extend([str(uuid.UUID(request.session_ref)), "-"])
        else:
            if request.model_id:
                args.extend(["-m", request.model_id])
            args.append("-")

        program = (
            self.config.codex_executable
            if environment == "local"
            else self.config.codex_docker_program
        )
        environment_values: dict[str, str] = {}
        environment_values.update(external_environment)
        if request.mcp_server_url and request.mcp_token:
            environment_values.update(
                {
                    "SUPERAGENT_MCP_TOKEN": request.mcp_token,
                    "SUPERAGENT_MCP_URL": request.mcp_server_url,
                    "SUPERAGENT_MCP_TOOLS": ",".join(
                        request.mcp_allowed_tools
                    ),
                    "SUPERAGENT_MCP_DRAFT_ID": (
                        request.mcp_draft_id or ""
                    ),
                    "SUPERAGENT_MCP_DRAFT_TYPE": (
                        request.mcp_draft_type or ""
                    ),
                }
            )
        trusted_passthrough = {"CODEX_API_KEY", "OPENAI_API_KEY"}
        for key in trusted_passthrough:
            if key in self.config.passthrough_environment and os.environ.get(
                key
            ):
                environment_values[key] = os.environ[key]
        return LaunchSpec(
            program=program,
            args=tuple(args),
            workspace=request.workspace,
            stdin=self._stdin(request),
            environment=environment_values,
            timeout_seconds=request.timeout_seconds
            or self.config.default_timeout_seconds,
            description=(
                "codex-exec-json",
                "local-executable"
                if environment == "local"
                else "container-executable",
                f"external-mcp:{len(request.external_mcp_servers)}",
            ),
        )

    def output_parser(self) -> OutputParser:
        return CodexOutputParser(self.config.protocol_line_bytes)

    def self_check(self) -> SelfCheck:
        executable = (
            shutil.which(self.config.codex_executable)
            if not Path(self.config.codex_executable).is_absolute()
            else (
                self.config.codex_executable
                if Path(self.config.codex_executable).is_file()
                else None
            )
        )
        version = ""
        if executable:
            try:
                checked = subprocess.run(
                    [executable, "--version"],
                    capture_output=True,
                    text=True,
                    timeout=3,
                    check=False,
                )
                lines = (checked.stdout or checked.stderr).strip().splitlines()
                version = lines[0][:120] if lines else ""
            except (OSError, subprocess.SubprocessError):
                version = ""
        return SelfCheck(
            name=self.name,
            kind="adapter",
            registered=True,
            configuration_valid=bool(self.config.codex_executable),
            dependency_available=bool(executable),
            detail=(
                "Codex exec JSON protocol target 0.154 samples and 0.164 "
                "help; host executable "
                + ((version or "found") if executable else "not found")
                + (
                    "; user config allowed"
                    if self.config.codex_use_user_config
                    else "; user config ignored"
                )
            ),
        )


def default_adapters(config: Any) -> dict[str, AgentAdapter]:
    adapters: dict[str, AgentAdapter] = {}
    if config.mock_enabled:
        adapters["mock"] = MockAgentAdapter(config)
    adapters["codex"] = CodexAgentAdapter(config)
    return adapters
