from fastapi import APIRouter

from app.api import (
    admin,
    agents,
    auth,
    automations,
    chat,
    collaboration,
    connectors,
    cost_audit,
    health,
    inbox,
    skills,
    tasks,
)

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(admin.router)
api_router.include_router(collaboration.router)
api_router.include_router(agents.router)
api_router.include_router(chat.router)
api_router.include_router(tasks.router)
api_router.include_router(automations.router)
api_router.include_router(skills.router)
api_router.include_router(connectors.router)
api_router.include_router(inbox.router)
api_router.include_router(cost_audit.router)
