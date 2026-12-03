from __future__ import annotations

import argparse
import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from mcp.server.mcpserver import MCPServer
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Mount, Route

DOCUMENTS = (
    {
        "id": "SRC-101",
        "title": "会员权益说明（Connector 样例）",
        "content": (
            "这是外部 MCP 测试服务的固定样例资料，不是客户真实数据。"
            "会员等级与权益以正式业务系统为准。"
        ),
    },
    {
        "id": "SRC-102",
        "title": "课程内容审阅清单（Connector 样例）",
        "content": (
            "样例文档要求保留来源编号、区分事实与建议，并标记待人工确认事项。"
        ),
    },
)


def create_test_server(
    *,
    expected_token: str | None = None,
) -> tuple[FastAPI, MCPServer[Any]]:
    server: MCPServer[Any] = MCPServer(
        name="superagent-connector-test",
        title="SuperAgent External Connector Test",
        version="11.0.0",
        instructions=(
            "Read-only sample document service for connector protocol tests."
        ),
    )

    @server.tool(
        name="search_documents",
        description="Search two fixed, clearly marked connector sample documents.",
    )
    def search_documents(query: str) -> dict[str, Any]:
        normalized = query.strip().lower()
        matches = [
            {
                "id": item["id"],
                "title": item["title"],
                "snippet": item["content"][:80],
            }
            for item in DOCUMENTS
            if not normalized
            or normalized in item["title"].lower()
            or normalized in item["content"].lower()
            or "会员" in normalized
        ]
        return {
            "test_data": True,
            "source": "superagent-connector-test",
            "documents": matches,
        }

    @server.tool(
        name="read_document",
        description="Read one fixed connector sample document by source ID.",
    )
    def read_document(document_id: str) -> dict[str, Any]:
        for item in DOCUMENTS:
            if item["id"] == document_id:
                return {
                    "test_data": True,
                    "source": "superagent-connector-test",
                    **item,
                }
        raise ValueError("sample document not found")

    http_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        json_response=False,
        max_request_body_size=256 * 1024,
    )

    class BearerGate:
        def __init__(self, target: Any) -> None:
            self.target = target

        async def __call__(self, scope, receive, send) -> None:
            if scope["type"] != "http" or not expected_token:
                await self.target(scope, receive, send)
                return
            headers = {
                key.decode("latin-1").lower(): value.decode("latin-1")
                for key, value in scope.get("headers", [])
            }
            if headers.get("authorization") != f"Bearer {expected_token}":
                response = JSONResponse(
                    {"error": "unauthorized"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
                await response(scope, receive, send)
                return
            await self.target(scope, receive, send)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with server.session_manager.run():
            yield

    app = FastAPI(
        title="SuperAgent Connector Test MCP",
        lifespan=lifespan,
        routes=[
            Route(
                "/slow",
                slow_response,
                methods=["POST"],
            ),
            Route(
                "/redirect",
                lambda _request: RedirectResponse(
                    "/mcp", status_code=307
                ),
                methods=["POST"],
            ),
            Mount("/", app=BearerGate(http_app)),
        ],
    )
    return app, server


async def slow_response(_request) -> JSONResponse:
    await asyncio.sleep(1)
    return JSONResponse({"slow": True})


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run the read-only SuperAgent Connector test MCP"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--token",
        help="Require this bearer token; omit for a no-auth test server",
    )
    args = parser.parse_args()

    import uvicorn

    app, _server = create_test_server(expected_token=args.token)
    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="warning",
    )


if __name__ == "__main__":
    main()
