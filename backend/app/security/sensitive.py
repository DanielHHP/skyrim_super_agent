from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable

SENSITIVE_RULE_VERSION = "sensitive-v1"
DEFAULT_SENSITIVE_RULES: dict[str, str] = {
    "credential_assignment": (
        r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|"
        r"access[_-]?key|authorization)\b\s*[:=]\s*"
        r"(?!\[REDACTED\]|redacted|null|none|example|示例)"
        r"[\"']?(?!\s*(?:<|\[|your[-_ ]?))([^\s\"']{4,})"
    ),
    "openai_key": r"(?i)\bsk-[a-z0-9_-]{16,}\b",
    "github_token": r"(?i)\bgh[pousr]_[a-z0-9]{20,}\b",
    "aws_access_key": r"\bAKIA[0-9A-Z]{16}\b",
    "slack_token": r"(?i)\bxox[baprs]-[a-z0-9-]{10,}\b",
}
DEFAULT_MAX_SEGMENT_BYTES = 64 * 1024


class SensitiveInputError(Exception):
    def __init__(
        self,
        *,
        code: str,
        rule_names: tuple[str, ...],
        rule_version: str,
    ) -> None:
        super().__init__("sensitive input was blocked")
        self.code = code
        self.rule_names = rule_names
        self.rule_version = rule_version


@dataclass(frozen=True)
class SensitiveDetection:
    rule_names: tuple[str, ...]
    rule_version: str

    @property
    def blocked(self) -> bool:
        return bool(self.rule_names)


def _compiled_rules(
    rules: dict[str, str] | None,
) -> list[tuple[str, re.Pattern[str]]]:
    source = rules if rules is not None else DEFAULT_SENSITIVE_RULES
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for name, pattern in source.items():
        if not isinstance(name, str) or not isinstance(pattern, str):
            continue
        try:
            compiled.append((name[:64], re.compile(pattern)))
        except re.error:
            continue
    return compiled


def scan_sensitive(
    text: str,
    *,
    rules: dict[str, str] | None = None,
    rule_version: str = SENSITIVE_RULE_VERSION,
) -> SensitiveDetection:
    matched: list[str] = []
    for name, pattern in _compiled_rules(rules):
        if pattern.search(text):
            matched.append(name)
    return SensitiveDetection(
        rule_names=tuple(sorted(set(matched))),
        rule_version=rule_version,
    )


def require_safe_text(
    text: str,
    *,
    code: str = "SENSITIVE_INPUT",
    rules: dict[str, str] | None = None,
    rule_version: str = SENSITIVE_RULE_VERSION,
) -> None:
    detection = scan_sensitive(
        text, rules=rules, rule_version=rule_version
    )
    if detection.blocked:
        raise SensitiveInputError(
            code=code,
            rule_names=detection.rule_names,
            rule_version=detection.rule_version,
        )


def require_safe_texts(
    values: Iterable[str],
    *,
    code: str = "SENSITIVE_RUNTIME_INPUT",
    rules: dict[str, str] | None = None,
    rule_version: str = SENSITIVE_RULE_VERSION,
) -> None:
    require_safe_text(
        "\n".join(value for value in values if value),
        code=code,
        rules=rules,
        rule_version=rule_version,
    )


def redact_text(
    text: str,
    *,
    rules: dict[str, str] | None = None,
    limit: int | None = None,
) -> str:
    sanitized = text.replace("\x00", "")
    for _name, pattern in _compiled_rules(rules):
        sanitized = pattern.sub("[REDACTED]", sanitized)
    sanitized = re.sub(
        r"(?<![A-Za-z0-9])/(?:Users|home|tmp|private|var|opt|app|root)"
        r"(?:/[^\s:;,'\"\]\[(){}]+)*",
        "[PATH]",
        sanitized,
    )
    if limit is not None and len(sanitized) > limit:
        return sanitized[:limit]
    return sanitized


def safe_metadata(
    metadata: dict[str, Any] | None,
    *,
    rules: dict[str, str] | None = None,
    limit: int = 500,
) -> dict[str, str | int | float | bool]:
    result: dict[str, str | int | float | bool] = {}
    for raw_key, raw_value in (metadata or {}).items():
        key = redact_text(str(raw_key), rules=rules, limit=64)
        if isinstance(raw_value, (int, float, bool)):
            result[key] = raw_value
        elif isinstance(raw_value, str):
            result[key] = redact_text(
                raw_value, rules=rules, limit=limit
            )
    return result


class SensitiveSegmentBuffer:
    """Buffer output until a newline or final flush.

    This prevents a secret split across Runtime chunks from being emitted
    before the complete logical segment can be checked.
    """

    def __init__(
        self,
        *,
        rules: dict[str, str] | None = None,
        max_bytes: int = DEFAULT_MAX_SEGMENT_BYTES,
    ) -> None:
        self.rules = rules
        self.max_bytes = max_bytes
        self._pending = ""
        self._hidden = False
        self._placeholder_sent = False

    @property
    def hidden(self) -> bool:
        return self._hidden

    def feed(self, text: str) -> list[str]:
        if self._hidden:
            return []
        if not text:
            return []
        self._pending += text
        if len(self._pending.encode("utf-8")) > self.max_bytes:
            self._pending = ""
            self._hidden = True
            if not self._placeholder_sent:
                self._placeholder_sent = True
                return ["[输出已隐藏：单个文本段超过安全缓冲上限]"]
            return []
        if "\n" not in self._pending:
            return []
        parts = self._pending.splitlines(keepends=True)
        completed: list[str] = []
        if parts and not parts[-1].endswith(("\n", "\r")):
            self._pending = parts.pop()
        else:
            self._pending = ""
        for part in parts:
            completed.append(
                redact_text(part, rules=self.rules)
            )
        return completed

    def flush(self) -> list[str]:
        if self._hidden:
            self._pending = ""
            return []
        if not self._pending:
            return []
        text = redact_text(self._pending, rules=self.rules)
        self._pending = ""
        return [text]
