import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.agents.service import AgentService
from app.api.errors import register_error_handlers
from app.api.router import api_router
from app.automation.service import AutomationService
from app.chat.service import ChatService
from app.collaboration.service import CollaborationService
from app.connectors.service import ConnectorService
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.middleware import RequestContextMiddleware
from app.cost_audit.service import CostAuditService
from app.db.session import get_session_factory
from app.inbox.service import InboxService
from app.mcp.grants import McpGrantService
from app.mcp.server import (
    McpPlatform,
    configure_mcp_http,
    create_mcp_server,
)
from app.runtime.manager import RuntimeManager
from app.security.service import AuthService
from app.skills.service import SkillService
from app.tasks.service import TaskService

mcp_log = logging.getLogger("superagent.mcp")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    runtime = RuntimeManager.from_settings(settings)
    try:
        await asyncio.to_thread(
            app.state.auth_service.bootstrap_from_settings
        )
    except Exception as exc:
        mcp_log.warning(
            "controlled administrator bootstrap deferred",
            extra={"error_type": type(exc).__name__},
        )
    mcp_platform: McpPlatform = app.state.mcp_platform
    connector_service = ConnectorService(
        settings=settings,
        session_factory=get_session_factory(),
    )
    cost_audit_service = CostAuditService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
    )
    agent_service = AgentService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
    )
    try:
        await asyncio.to_thread(mcp_platform.grants.revoke_all)
    except Exception as exc:
        mcp_log.warning(
            "stale MCP grant cleanup deferred",
            extra={"error_type": type(exc).__name__},
        )
    chat_service = ChatService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
        mcp_platform=mcp_platform,
        connectors=connector_service,
        agents=agent_service,
        cost_audit=cost_audit_service,
    )
    task_service = TaskService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
        connectors=connector_service,
        agents=agent_service,
        cost_audit=cost_audit_service,
    )
    mcp_platform.bind(task_service, agent_service)
    task_draft_service = mcp_platform.task_drafts
    if task_draft_service is None:
        raise RuntimeError("task draft service is not available")
    skill_service = SkillService(
        settings=settings,
        session_factory=get_session_factory(),
    )
    automation_service = AutomationService(
        settings=settings,
        session_factory=get_session_factory(),
        task_service=task_service,
    )
    inbox_service = InboxService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
        task_service=task_service,
        agent_service=agent_service,
        task_drafts=task_draft_service,
        cost_audit=cost_audit_service,
    )
    collaboration_service = CollaborationService(
        settings=settings,
        session_factory=get_session_factory(),
        agents=agent_service,
        tasks=task_service,
        workspace_root=runtime.config.allowed_workspace_roots[0],
        mcp_grants=mcp_platform.grants,
        chat_service=chat_service,
    )
    app.state.runtime_manager = runtime
    app.state.chat_service = chat_service
    app.state.task_service = task_service
    app.state.automation_service = automation_service
    app.state.skill_service = skill_service
    app.state.connector_service = connector_service
    app.state.agent_service = agent_service
    app.state.task_draft_service = task_draft_service
    app.state.inbox_service = inbox_service
    app.state.collaboration_service = collaboration_service
    app.state.cost_audit_service = cost_audit_service
    try:
        await asyncio.to_thread(
            cost_audit_service.recovery_mark_unfinished_unknown
        )
    except Exception as exc:
        mcp_log.warning(
            "cost reservation recovery deferred",
            extra={"error_type": type(exc).__name__},
        )
    try:
        await agent_service.ensure_super_agent()
    except Exception as exc:
        mcp_log.warning(
            "SuperAgent initialization deferred",
            extra={"error_type": type(exc).__name__},
        )
    await task_service.start()
    await automation_service.start()
    await inbox_service.start()
    async with app.state.mcp_session_manager.run():
        try:
            yield
        finally:
            await inbox_service.shutdown()
            await automation_service.shutdown()
            await task_service.shutdown()
            await chat_service.shutdown()
            try:
                await app.state.mcp_platform.grants.revoke_all()
            except Exception:
                pass


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level, settings.service_name)
    session_factory = get_session_factory()
    mcp_grants = McpGrantService(
        settings=settings,
        session_factory=session_factory,
    )
    mcp_platform = McpPlatform(settings=settings, grants=mcp_grants)
    mcp_server = create_mcp_server(settings, mcp_platform)
    mcp_http_app, mcp_session_manager = configure_mcp_http(
        mcp_server, settings
    )
    auth_service = AuthService(
        settings=settings,
        session_factory=session_factory,
    )

    app = FastAPI(
        title="SuperAgent API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.include_router(api_router)
    app.state.mcp_platform = mcp_platform
    app.state.mcp_server = mcp_server
    app.state.mcp_session_manager = mcp_session_manager
    app.state.mcp_http_app = mcp_http_app
    app.state.auth_service = auth_service
    app.mount("/mcp", mcp_http_app)
    app.add_middleware(RequestContextMiddleware)
    return app


app = create_app()
