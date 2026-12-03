from __future__ import annotations

import asyncio
import importlib.metadata
import json
from dataclasses import dataclass
from typing import Any

import httpcore2
import httpx2
from httpcore2._backends.auto import AutoBackend
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp_types import Tool

from app.connectors.address_policy import ResolvedTarget


@dataclass(frozen=True)
class ConnectorDiscovery:
    status: str
    tools: tuple[dict[str, Any], ...]
    sdk_version: str
    protocol_version: str | None
    server_name: str | None
    server_version: str | None
    error_category: str | None = None


class _PinnedBackend(AutoBackend):
    def __init__(self, target: ResolvedTarget) -> None:
        self._target = target

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> Any:
        if host.lower() == self._target.hostname and port == self._target.port:
            last_error: Exception | None = None
            for address in self._target.ip_addresses:
                try:
                    return await super().connect_tcp(
                        host=address,
                        port=port,
                        timeout=timeout,
                        local_address=local_address,
                        socket_options=socket_options,
                    )
                except Exception as exc:
                    last_error = exc
            if last_error is not None:
                raise last_error
        return await super().connect_tcp(
            host=host,
            port=port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


class _PinnedHTTPTransport(httpx2.AsyncHTTPTransport):
    def __init__(self, target: ResolvedTarget) -> None:
        super().__init__(verify=True, trust_env=False, retries=0)
        ssl_context = httpx2.create_ssl_context(
            verify=True, cert=None, trust_env=False
        )
        self._pool = httpcore2.AsyncConnectionPool(
            ssl_context=ssl_context,
            max_connections=2,
            max_keepalive_connections=1,
            network_backend=_PinnedBackend(target),
            http1=True,
            http2=False,
            retries=0,
        )


class ConnectorDiscoveryClient:
    def __init__(
        self,
        *,
        connect_timeout_seconds: float,
        read_timeout_seconds: float,
        max_response_bytes: int,
        max_tools: int,
        max_description_chars: int,
        max_schema_bytes: int,
    ) -> None:
        self._connect_timeout = connect_timeout_seconds
        self._read_timeout = read_timeout_seconds
        self._max_response_bytes = max_response_bytes
        self._max_tools = max_tools
        self._max_description_chars = max_description_chars
        self._max_schema_bytes = max_schema_bytes
        try:
            self.sdk_version = importlib.metadata.version("mcp")
        except importlib.metadata.PackageNotFoundError:
            self.sdk_version = "unknown"

    async def discover(
        self,
        target: ResolvedTarget,
        token: str | None,
    ) -> ConnectorDiscovery:
        headers = (
            {"Authorization": f"Bearer {token}"}
            if token is not None
            else {}
        )
        timeout = httpx2.Timeout(
            connect=self._connect_timeout,
            read=self._read_timeout,
            write=self._read_timeout,
            pool=self._connect_timeout,
        )
        transport = _PinnedHTTPTransport(target)
        response_statuses: list[int] = []

        async def inspect_response(response: httpx2.Response) -> None:
            response_statuses.append(response.status_code)
            if 300 <= response.status_code < 400:
                raise httpx2.HTTPStatusError(
                    "connector redirects are not allowed",
                    request=response.request,
                    response=response,
                )

        try:
            async with httpx2.AsyncClient(
                transport=transport,
                headers=headers,
                timeout=timeout,
                follow_redirects=False,
                trust_env=False,
                event_hooks={"response": [inspect_response]},
            ) as http_client:
                stream = streamable_http_client(
                    target.url,
                    http_client=http_client,
                    terminate_on_close=False,
                    max_sse_event_size=self._max_response_bytes,
                )
                async with Client(
                    stream,
                    read_timeout_seconds=self._read_timeout,
                    raise_exceptions=True,
                ) as sdk:
                    listed_tools: list[Tool] = []
                    cursor: str | None = None
                    seen_cursors: set[str] = set()
                    while len(listed_tools) < self._max_tools:
                        listing = await asyncio.wait_for(
                            sdk.list_tools(cursor=cursor),
                            timeout=self._read_timeout,
                        )
                        listed_tools.extend(listing.tools)
                        next_cursor = listing.next_cursor
                        if (
                            not next_cursor
                            or next_cursor in seen_cursors
                        ):
                            break
                        seen_cursors.add(next_cursor)
                        cursor = next_cursor
                    unique_tools: dict[str, Tool] = {}
                    for tool in listed_tools:
                        unique_tools.setdefault(tool.name, tool)
                    tools = [
                        self._safe_tool(tool)
                        for tool in list(unique_tools.values())[
                            : self._max_tools
                        ]
                    ]
                    server_info = sdk.server_info
                    return ConnectorDiscovery(
                        status="available",
                        tools=tuple(tools),
                        sdk_version=self.sdk_version,
                        protocol_version=sdk.protocol_version,
                        server_name=getattr(server_info, "name", None),
                        server_version=getattr(server_info, "version", None),
                    )
        except Exception as exc:
            status, category = self._classify(exc, response_statuses)
            return ConnectorDiscovery(
                status=status,
                tools=(),
                sdk_version=self.sdk_version,
                protocol_version=None,
                server_name=None,
                server_version=None,
                error_category=category,
            )

    @staticmethod
    def _classify(
        exc: Exception, response_statuses: list[int]
    ) -> tuple[str, str]:
        if any(status in {401, 407} for status in response_statuses):
            return "authorization_required", "remote_unauthorized"
        if 403 in response_statuses:
            return "authorization_required", "remote_forbidden"
        if any(300 <= status < 400 for status in response_statuses):
            return "unreachable", "redirect_denied"
        exception_text = _exception_text(exc)
        if "connector redirects are not allowed" in exception_text:
            return "unreachable", "redirect_denied"
        if "timed out" in exception_text or "timeout" in exception_text:
            return "unreachable", "timeout_or_unreachable"
        response = getattr(exc, "response", None)
        status_code = getattr(response, "status_code", None)
        message = str(exc).lower()
        if status_code in {401, 407} or "401" in message:
            return "authorization_required", "remote_unauthorized"
        if status_code == 403 or "403" in message:
            return "authorization_required", "remote_forbidden"
        if isinstance(
            exc,
            (
                TimeoutError,
                httpx2.TimeoutException,
                httpx2.ConnectError,
                httpcore2.ConnectError,
            ),
        ):
            return "unreachable", "timeout_or_unreachable"
        name = type(exc).__name__.lower()
        if any(token in name for token in ("protocol", "json", "parse")):
            return "protocol_error", "mcp_protocol_error"
        if any(token in message for token in ("mcp", "jsonrpc", "protocol")):
            return "protocol_error", "mcp_protocol_error"
        return "unreachable", "connection_failed"

    def _safe_tool(self, tool: Tool) -> dict[str, Any]:
        schema = self._safe_schema(tool.input_schema)
        description = (tool.description or "").strip()
        annotation = tool.annotations
        return {
            "name": tool.name,
            "title": (tool.title or "").strip()[:200] or None,
            "description": (
                description[: self._max_description_chars] or None
            ),
            "input_schema": schema,
            "read_only": (
                getattr(annotation, "readOnlyHint", None)
                if annotation
                else None
            ),
            "destructive": (
                getattr(annotation, "destructiveHint", None)
                if annotation
                else None
            ),
        }

    def _safe_schema(self, schema: dict[str, Any]) -> dict[str, Any]:
        raw = json.dumps(
            schema, ensure_ascii=False, separators=(",", ":")
        )
        if len(raw.encode("utf-8")) > self._max_schema_bytes:
            return {
                "type": "object",
                "truncated": True,
                "property_count": len(schema.get("properties", {})),
            }
        properties: dict[str, Any] = {}
        for name, value in list(
            schema.get("properties", {}).items()
        )[:50]:
            if not isinstance(value, dict):
                continue
            safe: dict[str, Any] = {}
            raw_type = value.get("type")
            if isinstance(raw_type, str):
                safe["type"] = raw_type[:64]
            elif isinstance(raw_type, list):
                safe["type"] = [
                    item[:64]
                    for item in raw_type[:8]
                    if isinstance(item, str)
                ]
            if isinstance(value.get("description"), str):
                safe["description"] = value["description"][:500]
            if isinstance(value.get("enum"), list):
                safe["enum"] = [
                    item
                    for item in value["enum"][:30]
                    if isinstance(item, (str, int, float, bool))
                ]
            properties[str(name)[:128]] = safe
        required = schema.get("required")
        return {
            "type": "object",
            "properties": properties,
            "required": (
                [str(item)[:128] for item in required[:50]]
                if isinstance(required, list)
                else []
            ),
        }


def _exception_text(exc: BaseException) -> str:
    parts = [type(exc).__name__.lower(), str(exc).lower()]
    nested = getattr(exc, "exceptions", None)
    if isinstance(nested, (list, tuple)):
        parts.extend(_exception_text(item) for item in nested)
    cause = exc.__cause__
    if cause is not None:
        parts.append(_exception_text(cause))
    return " ".join(parts)
