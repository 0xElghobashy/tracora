from __future__ import annotations

import json
import re
from typing import Iterable


DEFAULT_PATTERNS = [
    r"(?i)(password|passwd|token|secret|api[_-]?key)(\s*[=:]\s*)([^\s,;]+)",
    r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
]


def redact_text(value: str, patterns: Iterable[str] | None = None, replacement: str = "[REDACTED]") -> str:
    result = value
    for pattern in patterns if patterns is not None else DEFAULT_PATTERNS:
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"invalid redaction regex: {exc}") from exc
        result = regex.sub(lambda match: _preserve_prefix(match, replacement), result)
    return result


def _preserve_prefix(match: re.Match[str], replacement: str) -> str:
    if match.lastindex and match.lastindex >= 3:
        return f"{match.group(1)}{match.group(2)}{replacement}"
    return replacement


def configured_patterns(raw: str | None) -> list[str]:
    if not raw:
        return DEFAULT_PATTERNS
    try:
        patterns = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError("redaction_patterns must be a JSON array") from exc
    if not isinstance(patterns, list) or not all(isinstance(item, str) for item in patterns):
        raise ValueError("redaction_patterns must be a JSON array of regex strings")
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise ValueError(f"invalid redaction regex: {exc}") from exc
    return patterns
