"""High-confidence credential recognition and output redaction.

This module intentionally recognises only well-known credential formats. It
does not use entropy heuristics: a random-looking string in a .env file is not
enough evidence to call it a leaked secret.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_PLACEHOLDER_MARKERS = (
    "your",
    "example",
    "sample",
    "placeholder",
    "replace",
    "changeme",
    "change_me",
    "dummy",
    "fake",
    "notreal",
    "xxxx",
    "***",
    "...",
    "<",
    ">",
    "${",
    "$(",
    "{{",
)

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "Anthropic API 密钥",
        re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"),
    ),
    (
        "OpenAI API 密钥",
        re.compile(r"\bsk-(?!ant-)(?:proj-|svcacct-|admin-)?[A-Za-z0-9_-]{32,}\b"),
    ),
    (
        "GitHub 令牌",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    ),
    (
        "AWS 访问密钥 ID",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    (
        "Slack 令牌",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
    ),
    (
        "Google API 密钥",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ),
    (
        "Stripe 线上密钥",
        re.compile(r"\b(?:sk|rk)_live_[A-Za-z0-9]{20,}\b"),
    ),
    (
        "私钥",
        re.compile(
            r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----"
            r"[\s\S]{20,}?"
            r"-----END (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----"
        ),
    ),
)


@dataclass(slots=True, frozen=True)
class SecretMatch:
    provider: str
    pattern: re.Pattern[str]


def looks_like_placeholder(value: str) -> bool:
    lowered = value.strip().lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def find_secret(value: str) -> SecretMatch | None:
    if not value or looks_like_placeholder(value):
        return None
    for provider, pattern in _PATTERNS:
        if pattern.search(value):
            return SecretMatch(provider=provider, pattern=pattern)
    return None


def redact_secrets(text: str) -> str:
    if not text:
        return text
    result = text
    for _provider, pattern in _PATTERNS:
        result = pattern.sub("[已脱敏凭据]", result)
    return result
