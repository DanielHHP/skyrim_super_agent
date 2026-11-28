from __future__ import annotations

import asyncio
import json
from collections import deque
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ChatStreamEvent:
    type: str
    session_id: str
    run_id: str
    sequence: int
    data: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "session_id": self.session_id,
            "run_id": self.run_id,
            "sequence": self.sequence,
            "data": self.data,
        }

    def to_sse(self) -> str:
        payload = json.dumps(
            self.to_dict(),
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return f"event: {self.type}\ndata: {payload}\n\n"


class ChatDisplayQueue:
    """A bounded, single-subscriber display queue owned by one Chat Run.

    The background reader never waits for the browser. If the subscriber is
    slow enough to overflow this queue, only the display connection is closed;
    the background task continues consuming Runtime events and persisting the
    final reply.
    """

    def __init__(
        self,
        *,
        max_events: int,
        max_bytes: int,
    ) -> None:
        self._max_bytes = max_bytes
        self._events: deque[ChatStreamEvent] = deque()
        self._bytes = 0
        self._event_limit = max_events
        self._closed = False
        self._overflowed = False
        self._claimed = False
        self._changed = asyncio.Event()

    @property
    def overflowed(self) -> bool:
        return self._overflowed

    def claim_subscriber(self) -> None:
        if self._claimed:
            raise RuntimeError("chat display queue already has a subscriber")
        self._claimed = True

    def publish(self, event: ChatStreamEvent) -> bool:
        if self._closed:
            return False
        size = len(event.to_sse().encode("utf-8"))
        if (
            len(self._events) >= self._event_limit
            or self._bytes + size > self._max_bytes
        ):
            self._overflowed = True
            self._events.clear()
            self._bytes = 0
            self._closed = True
            self._changed.set()
            return False
        self._events.append(event)
        self._bytes += size
        self._changed.set()
        return True

    def close(self) -> None:
        self._closed = True
        self._changed.set()

    async def next_event(self) -> ChatStreamEvent | None:
        while not self._events and not self._closed:
            self._changed.clear()
            await self._changed.wait()
        if not self._events:
            return None
        event = self._events.popleft()
        self._bytes -= len(event.to_sse().encode("utf-8"))
        return event
