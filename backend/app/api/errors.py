from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.response import respond
from app.agents.errors import AgentServiceError
from app.automation.errors import AutomationServiceError
from app.chat.errors import ChatServiceError
from app.connectors.errors import ConnectorServiceError
from app.collaboration.errors import CollaborationError
from app.cost_audit.errors import CostAuditError
from app.inbox.errors import InboxServiceError
from app.skills.errors import SkillServiceError
from app.security.errors import AuthServiceError
from app.tasks.errors import TaskServiceError


def register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(CostAuditError)
    async def cost_audit_error(
        request: Request, exc: CostAuditError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(CollaborationError)
    async def collaboration_error(
        request: Request, exc: CollaborationError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(AuthServiceError)
    async def auth_error(
        request: Request, exc: AuthServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(AgentServiceError)
    async def agent_error(
        request: Request, exc: AgentServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(ChatServiceError)
    async def chat_error(
        request: Request, exc: ChatServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(TaskServiceError)
    async def task_error(
        request: Request, exc: TaskServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(AutomationServiceError)
    async def automation_error(
        request: Request, exc: AutomationServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(SkillServiceError)
    async def skill_error(
        request: Request, exc: SkillServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(ConnectorServiceError)
    async def connector_error(
        request: Request, exc: ConnectorServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(InboxServiceError)
    async def inbox_error(
        request: Request, exc: InboxServiceError
    ) -> JSONResponse:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error(
        request: Request, _exc: RequestValidationError
    ) -> JSONResponse:
        return respond(
            request,
            422,
            "VALIDATION_ERROR",
            "request validation failed",
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(
        request: Request, exc: StarletteHTTPException
    ) -> JSONResponse:
        if exc.status_code == 404:
            return respond(request, 404, "NOT_FOUND", "resource not found")
        if exc.status_code == 405:
            return respond(
                request,
                405,
                "METHOD_NOT_ALLOWED",
                "method not allowed",
            )
        return respond(request, exc.status_code, "HTTP_ERROR", "request failed")
