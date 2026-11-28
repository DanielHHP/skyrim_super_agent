from __future__ import annotations

from app.runtime.models import ProtocolError


class ByteLineFramer:
    """Split arbitrary byte chunks without assuming UTF-8 characters align."""

    def __init__(self, max_line_bytes: int) -> None:
        self._max_line_bytes = max_line_bytes
        self._buffer = bytearray()

    def feed(self, chunk: bytes) -> list[str]:
        if not chunk:
            return []
        self._buffer.extend(chunk)
        lines: list[str] = []
        while True:
            newline = self._buffer.find(b"\n")
            if newline < 0:
                if len(self._buffer) > self._max_line_bytes:
                    raise ProtocolError(
                        "protocol_record_too_large"
                    )
                break
            raw = bytes(self._buffer[:newline])
            del self._buffer[: newline + 1]
            if raw.endswith(b"\r"):
                raw = raw[:-1]
            if len(raw) > self._max_line_bytes:
                raise ProtocolError("protocol_record_too_large")
            lines.append(self._decode(raw))
        return lines

    def finish(self) -> list[str]:
        if not self._buffer:
            return []
        raw = bytes(self._buffer)
        self._buffer.clear()
        if len(raw) > self._max_line_bytes:
            raise ProtocolError("protocol_record_too_large")
        return [self._decode(raw)]

    @staticmethod
    def _decode(raw: bytes) -> str:
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ProtocolError("protocol_record_invalid_utf8") from exc
