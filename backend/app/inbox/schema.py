from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from app.inbox.errors import InboxServiceError

DISPOSITIONS = {
    "ignore",
    "summary",
    "notify",
    "human_todo",
    "existing_task",
    "task_candidate",
}
COMMON_PROPOSAL_FIELDS = {
    "proposal_key",
    "disposition",
    "source_event_ids",
    "explanation",
}
BRANCH_FIELDS = {
    "ignore": set(),
    "summary": set(),
    "notify": {"title"},
    "human_todo": {"title", "detail"},
    "existing_task": {"existing_task_id"},
    "task_candidate": {
        "title",
        "goal",
        "acceptance_criteria",
    },
}


@dataclass(frozen=True)
class ProposalResult:
    proposal_key: str
    disposition: str
    source_event_ids: tuple[str, ...]
    explanation: str
    title: str | None = None
    detail: str | None = None
    goal: str | None = None
    acceptance_criteria: str | None = None
    existing_task_id: str | None = None

    @property
    def payload(self) -> dict[str, Any]:
        values = {
            "title": self.title,
            "detail": self.detail,
            "goal": self.goal,
            "acceptance_criteria": self.acceptance_criteria,
            "existing_task_id": self.existing_task_id,
        }
        return {
            key: value
            for key, value in values.items()
            if value is not None
        }


@dataclass(frozen=True)
class AnalysisResult:
    batch_id: str
    summary: str
    proposals: tuple[ProposalResult, ...]


def _fail(message: str) -> None:
    raise InboxServiceError(
        422, "INBOX_ANALYSIS_INVALID", message
    )


def _blank(value: Any) -> bool:
    return not isinstance(value, str) or not value.strip()


def _text(
    value: Any,
    *,
    field: str,
    max_chars: int | None = None,
    max_bytes: int | None = None,
) -> str:
    if _blank(value):
        _fail(f"{field} must not be blank")
    normalized = value.strip()
    if max_chars is not None and len(normalized) > max_chars:
        _fail(f"{field} exceeds its character limit")
    if (
        max_bytes is not None
        and len(normalized.encode("utf-8")) > max_bytes
    ):
        _fail(f"{field} exceeds its byte limit")
    return normalized


def validate_analysis_result(
    raw_text: str | None,
    *,
    batch_id: str,
    source_event_ids: set[str],
    visible_task_ids: set[str],
    result_max_bytes: int,
    summary_max_bytes: int,
    explanation_max_bytes: int,
    title_max_chars: int,
    detail_max_bytes: int,
    goal_max_bytes: int,
    acceptance_max_bytes: int,
) -> AnalysisResult:
    if raw_text is None:
        _fail("analysis result is missing")
    encoded = raw_text.encode("utf-8")
    if len(encoded) > result_max_bytes:
        _fail("analysis result exceeds the byte limit")
    try:
        value = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise InboxServiceError(
            422,
            "INBOX_ANALYSIS_INVALID_JSON",
            "analysis result is not valid JSON",
        ) from exc
    if not isinstance(value, dict) or set(value) != {
        "batch_id",
        "summary",
        "proposals",
    }:
        _fail("analysis result fields do not match the schema")
    if value.get("batch_id") != batch_id:
        _fail("analysis result references a different batch")
    summary = _text(
        value.get("summary"),
        field="summary",
        max_bytes=summary_max_bytes,
    )
    raw_proposals = value.get("proposals")
    if not isinstance(raw_proposals, list) or len(raw_proposals) > 10:
        _fail("proposals must be an array with at most 10 items")
    proposals: list[ProposalResult] = []
    keys: set[str] = set()
    for raw in raw_proposals:
        if not isinstance(raw, dict):
            _fail("each proposal must be an object")
        disposition = raw.get("disposition")
        if disposition not in DISPOSITIONS:
            _fail("proposal disposition is not supported")
        expected = COMMON_PROPOSAL_FIELDS | BRANCH_FIELDS[disposition]
        if set(raw) != expected:
            _fail(
                "proposal fields do not match the selected disposition"
            )
        key = _text(
            raw.get("proposal_key"),
            field="proposal_key",
            max_chars=100,
        )
        if key in keys:
            _fail("proposal_key must be unique inside the result")
        keys.add(key)
        refs = raw.get("source_event_ids")
        if not isinstance(refs, list) or not refs:
            _fail("source_event_ids must not be empty")
        normalized_refs: list[str] = []
        for item in refs:
            if not isinstance(item, str) or not item:
                _fail("source_event_ids must contain strings")
            if item not in source_event_ids:
                _fail("proposal references an event outside this batch")
            if item in normalized_refs:
                _fail("source_event_ids must be unique")
            normalized_refs.append(item)
        explanation = _text(
            raw.get("explanation"),
            field="explanation",
            max_bytes=explanation_max_bytes,
        )
        title = detail = goal = acceptance = None
        existing_task_id = None
        if disposition in {"notify", "human_todo", "task_candidate"}:
            title = _text(
                raw.get("title"),
                field="title",
                max_chars=title_max_chars,
            )
        if disposition == "human_todo":
            detail = _text(
                raw.get("detail"),
                field="detail",
                max_bytes=detail_max_bytes,
            )
        if disposition == "existing_task":
            candidate = raw.get("existing_task_id")
            if not isinstance(candidate, str) or not candidate:
                _fail("existing_task_id is required")
            if candidate not in visible_task_ids:
                _fail("existing_task_id is not a visible candidate")
            existing_task_id = candidate
        if disposition == "task_candidate":
            goal = _text(
                raw.get("goal"),
                field="goal",
                max_bytes=goal_max_bytes,
            )
            acceptance = _text(
                raw.get("acceptance_criteria"),
                field="acceptance_criteria",
                max_bytes=acceptance_max_bytes,
            )
        proposals.append(
            ProposalResult(
                proposal_key=key,
                disposition=str(disposition),
                source_event_ids=tuple(normalized_refs),
                explanation=explanation,
                title=title,
                detail=detail,
                goal=goal,
                acceptance_criteria=acceptance,
                existing_task_id=existing_task_id,
            )
        )
    return AnalysisResult(
        batch_id=batch_id,
        summary=summary,
        proposals=tuple(proposals),
    )


def validate_advancement_result(
    raw_text: str | None,
    *,
    request_id: str,
    allowed_evidence: set[str],
) -> dict[str, Any]:
    if raw_text is None:
        raise InboxServiceError(
            422,
            "INBOX_ADVANCEMENT_INVALID",
            "advancement result is missing",
        )
    if len(raw_text.encode("utf-8")) > 16 * 1024:
        raise InboxServiceError(
            422,
            "INBOX_ADVANCEMENT_INVALID",
            "advancement result exceeds the byte limit",
        )
    try:
        value = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise InboxServiceError(
            422,
            "INBOX_ADVANCEMENT_INVALID",
            "advancement result is not valid JSON",
        ) from exc
    if not isinstance(value, dict):
        raise InboxServiceError(
            422,
            "INBOX_ADVANCEMENT_INVALID",
            "advancement result must be an object",
        )
    action = value.get("action")
    if action == "answer":
        if set(value) != {
            "action",
            "request_id",
            "evidence_refs",
            "answer",
        }:
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_INVALID",
                "answer fields do not match the schema",
            )
        answer = value.get("answer")
        refs = value.get("evidence_refs")
        if value.get("request_id") != request_id:
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_REQUEST_MISMATCH",
                "advancement answered a different request",
            )
        if not isinstance(answer, str) or not answer.strip():
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_INVALID",
                "answer must not be blank",
            )
        if len(answer.encode("utf-8")) > 4096:
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_INVALID",
                "answer exceeds the byte limit",
            )
        if not isinstance(refs, list) or not refs:
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_INVALID",
                "answer requires evidence references",
            )
        normalized_refs: list[str] = []
        for ref in refs:
            if not isinstance(ref, str) or ref not in allowed_evidence:
                raise InboxServiceError(
                    422,
                    "INBOX_ADVANCEMENT_EVIDENCE_INVALID",
                    "evidence reference is not in the supplied materials",
                )
            if ref not in normalized_refs:
                normalized_refs.append(ref)
        return {
            "action": "answer",
            "request_id": request_id,
            "answer": answer.strip(),
            "evidence_refs": normalized_refs,
        }
    if action == "escalate":
        if set(value) != {
            "action",
            "request_id",
            "evidence_refs",
            "reason",
        }:
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_INVALID",
                "escalate fields do not match the schema",
            )
        reason = value.get("reason")
        refs = value.get("evidence_refs")
        if value.get("request_id") != request_id:
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_REQUEST_MISMATCH",
                "escalation named a different request",
            )
        if (
            not isinstance(reason, str)
            or not reason.strip()
            or not isinstance(refs, list)
        ):
            raise InboxServiceError(
                422,
                "INBOX_ADVANCEMENT_INVALID",
                "escalation requires a reason and evidence_refs",
            )
        return {
            "action": "escalate",
            "request_id": request_id,
            "reason": reason.strip()[:4096],
            "evidence_refs": [],
        }
    raise InboxServiceError(
        422,
        "INBOX_ADVANCEMENT_INVALID",
        "advancement action must be answer or escalate",
    )
