from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from mcp.server.auth.settings import AuthSettings
from mcp.server.context import (
    CallNext,
    HandlerResult,
    ServerRequestContext,
)
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from mcp_types import (
    CallToolResult,
    CallToolRequestParams,
    ListToolsResult,
    PaginatedRequestParams,
    TextContent,
)

from app.agents.drafts import AgentDraftService
from app.agents.errors import AgentServiceError
from app.agents.service import AgentService
from app.core.config import Settings
from app.mcp.grants import (
    ALL_TOOLS,
    ActiveGrant,
    McpGrantService,
)
from app.security.context import principal_context
from app.tasks.errors import TaskServiceError
from app.tasks.service import TaskService
from app.task_drafts.service import DraftServiceError, TaskDraftService


def _csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


class GrantToolFilter:
    def __init__(self, grants: McpGrantService) -> None:
        self.grants = grants

    async def __call__(
        self,
        ctx: ServerRequestContext[Any, Any],
        call_next: CallNext,
    ) -> HandlerResult:
        if ctx.method not in {"tools/list", "tools/call"}:
            return await call_next(ctx)
        grant = await _grant_from_headers(
            self.grants, getattr(ctx.request, "headers", None)
        )
        if grant is None:
            if ctx.method == "tools/call":
                return _tool_error("AUTH_GRANT_INVALID")
            return ListToolsResult(tools=[])
        if ctx.method == "tools/list":
            result = await call_next(ctx)
            if isinstance(result, ListToolsResult):
                result.tools = [
                    tool
                    for tool in result.tools
                    if tool.name in grant.allowed_tools
                ]
            return result
        raw_name = (ctx.params or {}).get("name")
        if raw_name not in grant.allowed_tools:
            return _tool_error("TOOL_NOT_ALLOWED")
        return await call_next(ctx)


class GrantedMCPServer(MCPServer[Any]):
    def __init__(self, grants: McpGrantService, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._platform_grants = grants

    async def _handle_list_tools(
        self,
        ctx: ServerRequestContext[Any, Any],
        params: PaginatedRequestParams | None,
    ) -> ListToolsResult:
        result = await super()._handle_list_tools(ctx, params)
        grant = await _grant_from_headers(
            self._platform_grants,
            getattr(ctx.request, "headers", None),
        )
        if grant is None:
            result.tools = []
        else:
            result.tools = [
                tool
                for tool in result.tools
                if tool.name in grant.allowed_tools
            ]
        return result

    async def _handle_call_tool(
        self,
        ctx: ServerRequestContext[Any, Any],
        params: CallToolRequestParams,
    ) -> Any:
        tool = self._tool_manager.get_tool(params.name)
        if tool is not None:
            properties = tool.parameters.get("properties", {})
            unknown = set(params.arguments or {}) - set(properties)
            if unknown:
                return _tool_error("UNKNOWN_TOOL_ARGUMENT")
        return await super()._handle_call_tool(ctx, params)


def _tool_error(code: str) -> CallToolResult:
    return CallToolResult(
        content=[TextContent(type="text", text=code)],
        is_error=True,
    )


class McpPlatform:
    def __init__(
        self,
        *,
        settings: Settings,
        grants: McpGrantService,
    ) -> None:
        self.settings = settings
        self.grants = grants
        self.tasks: TaskService | None = None
        self.agents: AgentService | None = None
        self.task_drafts: TaskDraftService | None = None
        self.agent_drafts: AgentDraftService | None = None

    def bind(self, tasks: TaskService, agents: AgentService) -> None:
        self.tasks = tasks
        self.agents = agents
        self.task_drafts = TaskDraftService(
            settings=self.settings,
            session_factory=tasks.session_factory,
            task_service=tasks,
            agent_service=agents,
        )
        # Backward-compatible accessor for the pre-12 task draft service.
        self.drafts = self.task_drafts
        self.agent_drafts = AgentDraftService(
            settings=self.settings,
            session_factory=tasks.session_factory,
            agents=agents,
        )

    async def prepare_task(
        self,
        grant: ActiveGrant,
        *,
        title: str,
        goal: str,
        acceptance_criteria: str,
        input_template_id: str | None,
        assignee_agent_id: str | None,
    ) -> dict[str, Any]:
        if self.task_drafts is None:
            raise RuntimeError("task draft service is not bound")
        return await self.task_drafts.prepare(
            grant,
            title=title,
            goal=goal,
            acceptance_criteria=acceptance_criteria,
            input_template_id=input_template_id,
            assignee_agent_id=assignee_agent_id,
        )

    async def create_task(
        self, grant: ActiveGrant, draft_id: str
    ) -> dict[str, Any]:
        if self.task_drafts is None:
            raise RuntimeError("task draft service is not bound")
        return await self.task_drafts.create_task(grant, draft_id)

    async def list_agents(
        self, grant: ActiveGrant
    ) -> dict[str, Any]:
        if self.agents is None:
            raise RuntimeError("Agent service is not bound")
        agent = await self.agents.get(grant.agent_id)
        if agent["kind"] != "super":
            raise AgentServiceError(
                403,
                "SUPER_AGENT_REQUIRED",
                "only SuperAgent can list member Agents through MCP",
            )
        return await self.agents.list()

    async def prepare_agent(
        self,
        grant: ActiveGrant,
        *,
        name: str,
        role_description: str,
        personality: str,
        avatar: str | None,
        model_mode: str,
        execution_config_ref: str | None,
        skill_ids: list[str],
        connector_bindings: list[dict[str, Any]],
    ) -> dict[str, Any]:
        if self.agent_drafts is None:
            raise RuntimeError("Agent draft service is not bound")
        return await self.agent_drafts.prepare(
            grant,
            name=name,
            role_description=role_description,
            personality=personality,
            avatar=avatar,
            model_mode=model_mode,
            execution_config_ref=execution_config_ref,
            skill_ids=skill_ids,
            connector_bindings=connector_bindings,
        )

    async def create_agent(
        self, grant: ActiveGrant, draft_id: str
    ) -> dict[str, Any]:
        if self.agent_drafts is None:
            raise RuntimeError("Agent draft service is not bound")
        return await self.agent_drafts.create_agent(grant, draft_id)

    async def list_tasks(
        self,
        grant: ActiveGrant,
        *,
        page: int,
        page_size: int,
    ) -> dict[str, Any]:
        if self.tasks is None:
            raise RuntimeError("task service is not bound")
        rows = await self.tasks.list_tasks_for_owner(
            grant.owner_identity
        )
        tasks = rows["tasks"]
        start = (page - 1) * page_size
        return {
            "tasks": tasks[start : start + page_size],
            "page": page,
            "page_size": page_size,
            "total": len(tasks),
        }

    async def get_task(
        self, grant: ActiveGrant, task_id: str
    ) -> dict[str, Any]:
        if self.tasks is None:
            raise RuntimeError("task service is not bound")
        detail = await self.tasks.task_detail_for_owner(
            task_id, grant.owner_identity
        )
        run = detail.get("run") or {}
        return {
            "task_id": detail["task_id"],
            "title": detail["title"],
            "goal": detail["goal"],
            "acceptance_criteria": detail["acceptance_criteria"],
            "status": detail["status"],
            "review_status": detail["review_status"],
            "assignee_agent_id": detail.get("assignee_agent_id"),
            "assignee_name": detail.get("assignee_name"),
            "result": run.get("result"),
            "error": run.get("error"),
            "created_at": detail["created_at"],
            "updated_at": detail["updated_at"],
        }


def create_mcp_server(
    settings: Settings,
    platform: McpPlatform,
) -> MCPServer[Any]:
    grants = platform.grants
    auth = AuthSettings(
        issuer_url=settings.mcp_server_url,
        resource_server_url=settings.mcp_server_url,
        required_scopes=[],
        validate_token_resource=True,
    )
    server: MCPServer[Any] = GrantedMCPServer(
        grants,
        name=settings.mcp_server_name,
        title="SuperAgent Task MCP",
        description=(
            "Prepare confirmed Agent and task drafts. SuperAgent can also "
            "list Agents and propose a member Agent."
        ),
        version="12.0.0",
        token_verifier=grants,
        auth=auth,
        middleware=[GrantToolFilter(grants)],
    )

    @server.tool(
        name="prepare_task",
        description=(
            "Create a task draft for the current user to review. This "
            "does not create or execute a task."
        ),
    )
    async def prepare_task(
        title: str,
        goal: str,
        acceptance_criteria: str = "",
        input_template_id: str | None = None,
        assignee_agent_id: str | None = None,
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.prepare_task(
                grant,
                title=title,
                goal=goal,
                acceptance_criteria=acceptance_criteria,
                input_template_id=input_template_id,
                assignee_agent_id=assignee_agent_id,
            )

        return await _audited_call(
            ctx, grants, "prepare_task", operation
        )

    @server.tool(
        name="list_agents",
        description=(
            "List safe summaries of the current identity's active Agents. "
            "Use this before proposing a duplicate member Agent."
        ),
    )
    async def list_agents(
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.list_agents(grant)

        return await _audited_call(
            ctx, grants, "list_agents", operation
        )

    @server.tool(
        name="prepare_agent",
        description=(
            "Create a member Agent draft for explicit user confirmation. "
            "This does not create the Agent."
        ),
    )
    async def prepare_agent(
        name: str,
        role_description: str = "",
        personality: str = "",
        avatar: str | None = None,
        model_mode: str = "default",
        execution_config_ref: str | None = None,
        skill_ids: list[str] | None = None,
        connector_bindings: list[dict[str, Any]] | None = None,
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.prepare_agent(
                grant,
                name=name,
                role_description=role_description,
                personality=personality,
                avatar=avatar,
                model_mode=model_mode,
                execution_config_ref=execution_config_ref,
                skill_ids=skill_ids or [],
                connector_bindings=connector_bindings or [],
            )

        return await _audited_call(
            ctx, grants, "prepare_agent", operation
        )

    @server.tool(
        name="create_agent",
        description=(
            "Create the single member Agent bound to this confirmed "
            "continuation grant. Repeated calls are idempotent."
        ),
    )
    async def create_agent(
        draft_id: str,
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.create_agent(grant, draft_id)

        return await _audited_call(
            ctx, grants, "create_agent", operation
        )

    @server.tool(
        name="create_task",
        description=(
            "Create the single task bound to this confirmed continuation "
            "grant. Repeated calls for the same draft are idempotent."
        ),
    )
    async def create_task(
        draft_id: str,
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.create_task(grant, draft_id)

        return await _audited_call(
            ctx, grants, "create_task", operation
        )

    @server.tool(
        name="list_tasks",
        description="List safe task summaries owned by the grant identity.",
    )
    async def list_tasks(
        page: int = 1,
        page_size: int = 20,
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        if page < 1 or page_size < 1 or page_size > 100:
            raise ToolError("INVALID_PAGINATION")

        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.list_tasks(
                grant, page=page, page_size=page_size
            )

        return await _audited_call(
            ctx, grants, "list_tasks", operation
        )

    @server.tool(
        name="get_task",
        description=(
            "Read a task owned by the grant identity, including its "
            "status, stored requirements and displayable result."
        ),
    )
    async def get_task(
        task_id: str,
        ctx: Context[Any, Any] | None = None,
    ) -> dict[str, Any]:
        async def operation(grant: ActiveGrant) -> dict[str, Any]:
            return await platform.get_task(grant, task_id)

        return await _audited_call(
            ctx, grants, "get_task", operation
        )

    return server


async def _audited_call(
    ctx: Context[Any, Any] | None,
    grants: McpGrantService,
    tool_name: str,
    operation: Callable[[ActiveGrant], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    if ctx is None:
        raise ToolError("AUTH_GRANT_INVALID")
    grant = await _grant_from_headers(grants, ctx.headers)
    if grant is None:
        raise ToolError("AUTH_GRANT_INVALID")
    if tool_name not in grant.allowed_tools:
        grants.audit(
            grant,
            tool_name=tool_name,
            result_category="denied",
            draft_id=grant.draft_id,
        )
        raise ToolError("TOOL_NOT_ALLOWED")
    try:
        with principal_context(
            user_id=grant.owner_identity,
            company_id=grant.company_id,
        ):
            result = await operation(grant)
    except (
        AgentServiceError,
        TaskServiceError,
        DraftServiceError,
    ) as exc:
        grants.audit(
            grant,
            tool_name=tool_name,
            result_category="error",
            draft_id=grant.draft_id,
        )
        raise ToolError(f"{exc.code}: {exc.message}") from exc
    except ToolError:
        grants.audit(
            grant,
            tool_name=tool_name,
            result_category="error",
            draft_id=grant.draft_id,
        )
        raise
    except Exception as exc:
        grants.audit(
            grant,
            tool_name=tool_name,
            result_category="error",
            draft_id=grant.draft_id,
        )
        raise ToolError("INTERNAL_TOOL_ERROR") from exc
    grants.audit(
        grant,
        tool_name=tool_name,
        result_category="success",
        draft_id=result.get("draft_id") or grant.draft_id,
        task_id=result.get("task_id"),
    )
    return result


async def _grant_from_headers(
    grants: McpGrantService,
    headers: Any,
) -> ActiveGrant | None:
    if headers is None:
        return None
    authorization = None
    for key, value in headers.items():
        if str(key).lower() == "authorization":
            authorization = str(value)
            break
    if not authorization or not authorization.lower().startswith(
        "bearer "
    ):
        return None
    token = authorization[7:].strip()
    if not token:
        return None
    access_token = await grants.verify_token(token)
    return grants.grant_for_access_token(access_token)


def mcp_transport_security(settings: Settings) -> TransportSecuritySettings:
    return TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_csv(settings.mcp_allowed_hosts),
        allowed_origins=_csv(settings.mcp_allowed_origins),
    )


def configure_mcp_http(
    server: MCPServer[Any], settings: Settings
) -> tuple[Any, StreamableHTTPSessionManager]:
    http_app = server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        json_response=False,
        max_request_body_size=settings.mcp_max_request_body_bytes,
        transport_security=mcp_transport_security(settings),
    )
    return http_app, server.session_manager


__all__ = [
    "ALL_TOOLS",
    "McpPlatform",
    "configure_mcp_http",
    "create_mcp_server",
]
