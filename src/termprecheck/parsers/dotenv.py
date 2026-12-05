"""Small, non-executing dotenv parser.

The parser never expands variables, executes substitutions, or evaluates
commands. It reads only the literal value written in the file. Multi-line
quoted values are intentionally treated as a parse issue instead of guessed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_KEY_RE = re.compile(r"^(?P<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?P<value>.*)$")
_UNQUOTED_COMMENT_RE = re.compile(r"\s+#.*$")
_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    '"': '"',
    "\\": "\\",
}


@dataclass(slots=True, frozen=True)
class EnvEntry:
    key: str
    value: str
    line: int
    column: int


@dataclass(slots=True, frozen=True)
class DotenvIssue:
    line: int
    message: str


@dataclass(slots=True)
class DotenvDocument:
    entries: list[EnvEntry]
    issues: list[DotenvIssue]


def _parse_double_quoted(value: str) -> tuple[str | None, str | None]:
    result: list[str] = []
    index = 1
    while index < len(value):
        char = value[index]
        if char == '"':
            trailing = value[index + 1 :].strip()
            if trailing and not trailing.startswith("#"):
                return None, "双引号值之后存在无法识别的内容"
            return "".join(result), None
        if char == "\\":
            if index + 1 >= len(value):
                return None, "双引号值以孤立的反斜杠结束"
            escaped = value[index + 1]
            if escaped not in _ESCAPES:
                return None, f"不支持的转义字符 \\{escaped}"
            result.append(_ESCAPES[escaped])
            index += 2
            continue
        result.append(char)
        index += 1
    return None, "双引号值缺少结束引号"


def _parse_single_quoted(value: str) -> tuple[str | None, str | None]:
    end = value.find("'", 1)
    if end < 0:
        return None, "单引号值缺少结束引号"
    trailing = value[end + 1 :].strip()
    if trailing and not trailing.startswith("#"):
        return None, "单引号值之后存在无法识别的内容"
    return value[1:end], None


def parse_dotenv(text: str) -> DotenvDocument:
    if text.startswith("\ufeff"):
        text = text[1:]
    entries: list[EnvEntry] = []
    issues: list[DotenvIssue] = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue

        candidate = stripped
        if candidate.startswith("export"):
            rest = candidate[len("export") :]
            if rest == "" or rest[0] in " \t":
                candidate = rest.lstrip()

        match = _KEY_RE.match(candidate)
        if not match:
            issues.append(
                DotenvIssue(
                    line=line_number,
                    message="无法解析为 KEY=VALUE，已跳过这一行",
                )
            )
            continue

        key = match.group("key")
        raw_value = match.group("value").strip()
        column = raw_line.find(key) + 1
        if column < 1:
            column = 1

        value: str | None
        error: str | None
        if raw_value.startswith('"'):
            value, error = _parse_double_quoted(raw_value)
        elif raw_value.startswith("'"):
            value, error = _parse_single_quoted(raw_value)
        else:
            value = _UNQUOTED_COMMENT_RE.sub("", raw_value).strip()
            error = None

        if error is not None or value is None:
            issues.append(DotenvIssue(line=line_number, message=error or "值解析失败，已跳过"))
            continue

        entries.append(EnvEntry(key=key, value=value, line=line_number, column=column))

    return DotenvDocument(entries=entries, issues=issues)
