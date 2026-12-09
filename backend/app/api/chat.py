from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

from fastapi import APIRouter, Body, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict

from app.api.response import ok, request_id_of, respond
from app.chat.errors import ChatServiceError
from app.chat.service import ChatService
from app.chat.stream import ChatDisplayQueue

router = APIRouter(prefix="/chat")


class CreateSessionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")


class SendMessageRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    content: str


class EmptyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _chat_service(request: Request) -> ChatService:
    return request.app.state.chat_service


def _sse_response(
    request: Request,
    queue: ChatDisplayQueue,
) -> StreamingResponse:
    async def generate() -> AsyncIterator[str]:
        queue.claim_subscriber()
        try:
            while not await request.is_disconnected():
                try:
                    event = await asyncio.wait_for(
                        queue.next_event(), timeout=15
                    )
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                if event is None:
                    return
                token = getattr(request.state, "auth_token", None)
                if token:
                    principal = await asyncio.to_thread(
                        request.app.state.auth_service.validate_session,
                        token,
                        touch=False,
                    )
                    if principal is None:
                        return
                if not await request.app.state.chat_service.session_access_available(
                    event.session_id
                ):
                    return
                yield event.to_sse()
        except asyncio.CancelledError:
            # Losing this display subscriber must never cancel the Chat
            # background task or its Runtime event consumer.
            return

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "X-Request-ID": request_id_of(request),
        },
    )


@router.post("/sessions")
async def create_session(
    request: Request,
    _payload: CreateSessionRequest | None = Body(default=None),
) -> JSONResponse:
    data = await _chat_service(request).create_session()
    return ok(request, data)


@router.get("/sessions")
async def list_sessions(request: Request) -> JSONResponse:
    data = await _chat_service(request).list_sessions()
    return ok(request, data)


@router.get("/sessions/{session_id}/messages")
async def list_messages(
    request: Request, session_id: str
) -> JSONResponse:
    data = await _chat_service(request).messages(session_id)
    return ok(request, data)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=None,
)
async def send_message(
    request: Request,
    session_id: str,
    payload: SendMessageRequest,
) -> Response:
    try:
        queue = await _chat_service(request).send_message(
            session_id,
            payload.content,
            request_id_of(request),
        )
    except ChatServiceError as exc:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )
    return _sse_response(request, queue)


@router.post("/sessions/{session_id}/stop")
async def stop_run(
    request: Request,
    session_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    data = await _chat_service(request).stop(session_id)
    return ok(request, data)


@router.get("/sessions/{session_id}/task-drafts")
async def list_task_drafts(
    request: Request, session_id: str
) -> JSONResponse:
    data = await _chat_service(request).task_drafts(session_id)
    return ok(request, data)


@router.get("/sessions/{session_id}/agent-drafts")
async def list_agent_drafts(
    request: Request, session_id: str
) -> JSONResponse:
    data = await _chat_service(request).agent_drafts(session_id)
    return ok(request, data)


@router.post(
    "/sessions/{session_id}/agent-drafts/{draft_id}/confirm"
)
async def confirm_agent_draft(
    request: Request,
    session_id: str,
    draft_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    data = await _chat_service(request).confirm_agent_draft(
        session_id, draft_id
    )
    return ok(request, data)


@router.post(
    "/sessions/{session_id}/agent-drafts/{draft_id}/cancel"
)
async def cancel_agent_draft(
    request: Request,
    session_id: str,
    draft_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    data = await _chat_service(request).cancel_agent_draft(
        session_id, draft_id
    )
    return ok(request, data)


@router.post(
    "/sessions/{session_id}/agent-drafts/{draft_id}/continue",
    response_model=None,
)
async def continue_agent_draft(
    request: Request,
    session_id: str,
    draft_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> Response:
    try:
        queue = await _chat_service(request).continue_agent_draft(
            session_id,
            draft_id,
            request_id_of(request),
        )
    except ChatServiceError as exc:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )
    return _sse_response(request, queue)


@router.post("/sessions/{session_id}/task-drafts/{draft_id}/confirm")
async def confirm_task_draft(
    request: Request,
    session_id: str,
    draft_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    data = await _chat_service(request).confirm_task_draft(
        session_id, draft_id
    )
    return ok(request, data)


@router.post("/sessions/{session_id}/task-drafts/{draft_id}/cancel")
async def cancel_task_draft(
    request: Request,
    session_id: str,
    draft_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> JSONResponse:
    data = await _chat_service(request).cancel_task_draft(
        session_id, draft_id
    )
    return ok(request, data)


@router.post(
    "/sessions/{session_id}/task-drafts/{draft_id}/continue",
    response_model=None,
)
async def continue_task_draft(
    request: Request,
    session_id: str,
    draft_id: str,
    _payload: EmptyRequest | None = Body(default=None),
) -> Response:
    try:
        queue = await _chat_service(request).continue_task_draft(
            session_id,
            draft_id,
            request_id_of(request),
        )
    except ChatServiceError as exc:
        return respond(
            request,
            exc.status_code,
            exc.code,
            exc.message,
        )
    return _sse_response(request, queue)
