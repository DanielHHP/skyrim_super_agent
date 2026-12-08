"""Backward-compatible import for the shared task draft service."""

from app.task_drafts.service import (
    DraftServiceError,
    TaskDraftService,
)

__all__ = ["DraftServiceError", "TaskDraftService"]
