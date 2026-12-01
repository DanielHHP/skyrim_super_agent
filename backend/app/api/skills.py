from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from app.api.response import ok
from app.skills.service import SkillService

router = APIRouter(prefix="/skills")


class SkillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str = ""
    content: str


def _service(request: Request) -> SkillService:
    return request.app.state.skill_service


@router.post("")
async def create_skill(
    request: Request, payload: SkillRequest
) -> JSONResponse:
    data = await _service(request).create(
        name=payload.name,
        description=payload.description,
        content=payload.content,
    )
    return ok(request, data)


@router.get("")
async def list_skills(request: Request) -> JSONResponse:
    return ok(request, await _service(request).list())


@router.get("/{skill_id}")
async def get_skill(request: Request, skill_id: str) -> JSONResponse:
    return ok(request, await _service(request).get(skill_id))


@router.put("/{skill_id}")
async def update_skill(
    request: Request, skill_id: str, payload: SkillRequest
) -> JSONResponse:
    data = await _service(request).update(
        skill_id,
        name=payload.name,
        description=payload.description,
        content=payload.content,
    )
    return ok(request, data)


@router.delete("/{skill_id}")
async def delete_skill(
    request: Request, skill_id: str
) -> JSONResponse:
    return ok(request, await _service(request).delete(skill_id))
