from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.errors import register_error_handlers
from app.api.router import api_router
from app.automation.service import AutomationService
from app.chat.service import ChatService
from app.core.config import get_settings
from app.core.logging import setup_logging
from app.core.middleware import RequestContextMiddleware
from app.db.session import get_session_factory
from app.runtime.manager import RuntimeManager
from app.tasks.service import TaskService


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    runtime = RuntimeManager.from_settings(settings)
    chat_service = ChatService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
    )
    task_service = TaskService(
        settings=settings,
        runtime=runtime,
        session_factory=get_session_factory(),
    )
    automation_service = AutomationService(
        settings=settings,
        session_factory=get_session_factory(),
        task_service=task_service,
    )
    app.state.runtime_manager = runtime
    app.state.chat_service = chat_service
    app.state.task_service = task_service
    app.state.automation_service = automation_service
    await task_service.start()
    await automation_service.start()
    try:
        yield
    finally:
        await automation_service.shutdown()
        await task_service.shutdown()
        await chat_service.shutdown()


def create_app() -> FastAPI:
    settings = get_settings()
    setup_logging(settings.log_level, settings.service_name)

    app = FastAPI(
        title="SuperAgent API",
        version="0.1.0",
        docs_url="/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    register_error_handlers(app)
    app.include_router(api_router)
    app.add_middleware(RequestContextMiddleware)
    return app


app = create_app()
