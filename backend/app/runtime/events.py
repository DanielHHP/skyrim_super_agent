from __future__ import annotations

import asyncio
import json
from collections import deque
from collections.abc import AsyncIterator
from dataclasses import replace
from datetime import datetime
from typing import Any, Mapping

from app.runtime.models import EventConsumerError, RunEvent, RunEventType, utc_now


class EventStream(AsyncIterator[RunEvent]):
    def __init__(self, channel: EventChannel) -> None:
        self._channel = channel

    def __aiter__(self) -> EventStream:
        return self

    async def __anext__(self) -> RunEvent:
        return await self._channel.next_event()


class EventChannel:
    """A single-consumer, replayable event channel with a hard memory budget.

    Output is discarded when the budget is full, without blocking the process
    readers. Error, started and finished events are control records; older
    display output may be evicted to make room for them.
    """

    def __init__(self, run_id: str, max_bytes: int) -> None:
        self._run_id = run_id
        self._max_bytes = max_bytes
        self._events: deque[RunEvent] = deque()
        self._bytes = 0
        self._last_delivered_sequence = 0
        self._closed = False
        self._consumer_claimed = False
        self._changed = asyncio.Event()
        self._dropped_output = 0
        self._truncation_marked = False

    @property
    def buffered_bytes(self) -> int:
        return self._bytes

    @property
    def dropped_output_events(self) -> int:
        return self._dropped_output

    def claim_consumer(self) -> EventStream:
        if self._consumer_claimed:
            raise EventConsumerError(
                "this run already has an event consumer; replay and broadcast "
                "are not supported in this version"
            )
        self._consumer_claimed = True
        return EventStream(self)

    def emit(
        self,
        event_type: RunEventType,
        *,
        content: str | None = None,
        data: Mapping[str, Any] | None = None,
        timestamp: datetime | None = None,
    ) -> RunEvent | None:
        event = self._make_event(
            event_type,
            content=content,
            data=data or {},
            timestamp=timestamp,
        )
        critical = event_type in {
            RunEventType.STARTED,
            RunEventType.ERROR,
            RunEventType.FINISHED,
        }

        if critical:
            self._make_room_for(event)
            self._append(event)
            self._changed.set()
            return event

        if self._bytes + self._size(event) > self._max_bytes:
            if event_type == RunEventType.OUTPUT:
                self._dropped_output += 1
            return None
        self._append(event)
        self._changed.set()
        return event

    def finish(
        self,
        *,
        status: str,
        content: str | None,
        data: Mapping[str, Any],
    ) -> RunEvent:
        if self._closed:
            raise RuntimeError("event channel is already finished")
        if self._dropped_output and not self._truncation_marked:
            self._append_truncation_marker()
        finished = self._make_event(
            RunEventType.FINISHED,
            content=content,
            data={
                **dict(data),
                "status": status,
                "buffer_truncated": bool(self._dropped_output),
            },
            timestamp=utc_now(),
        )
        self._make_room_for(finished)
        self._append(finished)
        self._closed = True
        self._changed.set()
        return finished

    async def next_event(self) -> RunEvent:
        while not self._events and not self._closed:
            self._changed.clear()
            await self._changed.wait()
        if not self._events:
            raise StopAsyncIteration
        event = self._events.popleft()
        self._bytes -= self._size(event)
        self._last_delivered_sequence += 1
        return replace(
            event, sequence=self._last_delivered_sequence
        )

    async def wait_closed(self) -> None:
        while not self._closed:
            self._changed.clear()
            await self._changed.wait()

    def _make_event(
        self,
        event_type: RunEventType,
        *,
        content: str | None,
        data: Mapping[str, Any],
        timestamp: datetime,
    ) -> RunEvent:
        event = RunEvent(
            run_id=self._run_id,
            sequence=0,
            type=event_type,
            timestamp=timestamp or utc_now(),
            content=content,
            data=dict(data),
        )
        return event

    def _append_truncation_marker(self) -> None:
        marker = self._make_event(
            RunEventType.OUTPUT,
            content="[runtime output truncated: event buffer limit reached]",
            data={"truncated": True},
            timestamp=utc_now(),
        )
        self._make_room_for(marker)
        self._append(marker)
        self._truncation_marked = True

    def _make_room_for(self, event: RunEvent) -> None:
        needed = self._size(event)
        while self._events and self._bytes + needed > self._max_bytes:
            output_index = next(
                (
                    index
                    for index, queued in enumerate(self._events)
                    if queued.type == RunEventType.OUTPUT
                ),
                None,
            )
            if output_index is None:
                break
            removed = self._events[output_index]
            del self._events[output_index]
            self._bytes -= self._size(removed)
            self._dropped_output += 1

    def _append(self, event: RunEvent) -> None:
        self._events.append(event)
        self._bytes += self._size(event)

    @staticmethod
    def _size(event: RunEvent) -> int:
        encoded = json.dumps(
            event.to_dict(),
            ensure_ascii=False,
            separators=(",", ":"),
            default=str,
        ).encode("utf-8")
        # The consumer-facing sequence is assigned on delivery; reserve a few
        # bytes so buffer accounting remains conservative.
        return len(encoded) + 16


class BufferMetrics:
    """Small test/diagnostic view without exposing mutable channel state."""

    def __init__(self, channel: EventChannel) -> None:
        self._channel = channel

    @property
    def bytes(self) -> int:
        return self._channel.buffered_bytes

    @property
    def dropped_output_events(self) -> int:
        return self._channel.dropped_output_events
