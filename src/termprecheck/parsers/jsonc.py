"""A small JSONC parser that keeps source positions.

We deliberately do not use ``json.loads`` alone: findings need a trustworthy
``file:line`` location. Comments and trailing commas are accepted because
several agent/editor configuration formats use JSONC.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable

MAX_DEPTH = 64
MAX_NODES = 100_000
_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")


class JsoncError(ValueError):
    def __init__(self, message: str, line: int, column: int) -> None:
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column

    def __str__(self) -> str:
        return f"第 {self.line} 行第 {self.column} 列：{self.message}"


@dataclass(slots=True)
class JsonNode:
    kind: str
    value: Any
    line: int
    column: int

    def child(self, key: str) -> "JsonNode | None":
        if self.kind == "object":
            value = self.value.get(key)
            if isinstance(value, JsonNode):
                return value
        return None

    def items(self) -> list[tuple[str, "JsonNode"]]:
        if self.kind != "object":
            return []
        return list(self.value.items())

    def elements(self) -> list["JsonNode"]:
        if self.kind != "array":
            return []
        return list(self.value)


def make_pointer(parts: Iterable[str | int]) -> str:
    """Build an RFC 6901 JSON pointer from path segments."""

    encoded: list[str] = []
    for part in parts:
        text = str(part).replace("~", "~0").replace("/", "~1")
        encoded.append("/" + text)
    return "".join(encoded) or "/"


class _Parser:
    def __init__(self, text: str) -> None:
        if text.startswith("\ufeff"):
            text = text[1:]
        self.text = text
        self.length = len(text)
        self.index = 0
        self.line = 1
        self.column = 1
        self.nodes = 0

    def parse(self) -> JsonNode:
        self._skip_trivia()
        if self._at_end():
            raise self._error("文件为空，没有可解析的 JSON 内容")
        root = self._parse_value(depth=0)
        self._skip_trivia()
        if not self._at_end():
            raise self._error("根值之后仍有多余内容")
        return root

    def _error(self, message: str) -> JsoncError:
        return JsoncError(message, self.line, self.column)

    def _at_end(self) -> bool:
        return self.index >= self.length

    def _peek(self, offset: int = 0) -> str:
        position = self.index + offset
        if position >= self.length:
            return ""
        return self.text[position]

    def _starts_with(self, text: str) -> bool:
        return self.text.startswith(text, self.index)

    def _advance(self, amount: int = 1) -> None:
        for _ in range(amount):
            if self.index >= self.length:
                return
            char = self.text[self.index]
            self.index += 1
            if char == "\n":
                self.line += 1
                self.column = 1
            else:
                self.column += 1

    def _skip_trivia(self) -> None:
        while not self._at_end():
            char = self._peek()
            if char in " \t\r\n":
                self._advance()
                continue
            if self._starts_with("//"):
                self._advance(2)
                while not self._at_end() and self._peek() != "\n":
                    self._advance()
                continue
            if self._starts_with("/*"):
                start_line, start_column = self.line, self.column
                self._advance(2)
                while not self._at_end() and not self._starts_with("*/"):
                    self._advance()
                if self._at_end():
                    raise JsoncError("块注释没有结束标记 */", start_line, start_column)
                self._advance(2)
                continue
            break

    def _account_node(self) -> None:
        self.nodes += 1
        if self.nodes > MAX_NODES:
            raise self._error("配置结构过大，超过解析节点上限")

    def _parse_value(self, depth: int) -> JsonNode:
        if self._at_end():
            raise self._error("值意外结束")
        line, column = self.line, self.column
        char = self._peek()
        if char == "{":
            return self._parse_object(line, column, depth)
        if char == "[":
            return self._parse_array(line, column, depth)
        if char == '"':
            self._account_node()
            return self._parse_string()
        if char == "-" or char.isdigit():
            self._account_node()
            return self._parse_number(line, column)
        for literal, value, kind in (
            ("true", True, "boolean"),
            ("false", False, "boolean"),
            ("null", None, "null"),
        ):
            if self._starts_with(literal):
                self._advance(len(literal))
                return JsonNode(kind=kind, value=value, line=line, column=column)
        raise self._error("无法识别的 JSON 值")

    def _parse_object(self, line: int, column: int, depth: int) -> JsonNode:
        if depth >= MAX_DEPTH:
            raise self._error("嵌套层级过深")
        self._account_node()
        self._advance()  # {
        result: dict[str, JsonNode] = {}
        self._skip_trivia()
        if self._peek() == "}":
            self._advance()
            return JsonNode("object", result, line, column)
        while True:
            self._skip_trivia()
            if self._peek() != '"':
                raise self._error("对象的键必须是字符串")
            key_node = self._parse_string()
            key = key_node.value
            if key in result:
                # Different JSON implementations disagree on first-vs-last
                # duplicate keys. Silently keeping either value can hide a
                # dangerous effective setting, so treat it as incomplete.
                raise JsoncError(
                    "对象中出现重复键；为避免不同工具的解释歧义，未继续解析",
                    key_node.line,
                    key_node.column,
                )
            self._skip_trivia()
            if self._peek() != ":":
                raise self._error("字符串键之后缺少冒号")
            self._advance()
            self._skip_trivia()
            value = self._parse_value(depth + 1)
            result[key] = value
            self._skip_trivia()
            if self._peek() == ",":
                self._advance()
                self._skip_trivia()
                if self._peek() == "}":
                    self._advance()
                    return JsonNode("object", result, line, column)
                continue
            if self._peek() == "}":
                self._advance()
                return JsonNode("object", result, line, column)
            raise self._error("对象成员之后缺少逗号或右花括号")

    def _parse_array(self, line: int, column: int, depth: int) -> JsonNode:
        if depth >= MAX_DEPTH:
            raise self._error("嵌套层级过深")
        self._account_node()
        self._advance()  # [
        result: list[JsonNode] = []
        self._skip_trivia()
        if self._peek() == "]":
            self._advance()
            return JsonNode("array", result, line, column)
        while True:
            self._skip_trivia()
            result.append(self._parse_value(depth + 1))
            self._skip_trivia()
            if self._peek() == ",":
                self._advance()
                self._skip_trivia()
                if self._peek() == "]":
                    self._advance()
                    return JsonNode("array", result, line, column)
                continue
            if self._peek() == "]":
                self._advance()
                return JsonNode("array", result, line, column)
            raise self._error("数组元素之后缺少逗号或右方括号")

    def _parse_string(self) -> JsonNode:
        line, column = self.line, self.column
        start = self.index
        self._advance()  # opening quote
        while not self._at_end():
            char = self._peek()
            if char == '"':
                self._advance()
                raw = self.text[start : self.index]
                try:
                    value = json.loads(raw)
                except json.JSONDecodeError as exc:
                    raise JsoncError("字符串转义无效", line, column) from exc
                return JsonNode("string", value, line, column)
            if char == "\\":
                self._advance()
                if self._at_end():
                    break
                if self._peek() in "\r\n":
                    raise self._error("字符串中出现未转义的换行")
                self._advance()
                continue
            if char in "\r\n":
                raise self._error("字符串中出现未转义的换行")
            self._advance()
        raise JsoncError("字符串没有结束引号", line, column)

    def _parse_number(self, line: int, column: int) -> JsonNode:
        match = _NUMBER_RE.match(self.text, self.index)
        if not match:
            raise self._error("数字格式无效")
        raw = match.group(0)
        self._advance(len(raw))
        if "." in raw or "e" in raw.lower():
            value: int | float = float(raw)
        else:
            value = int(raw)
        return JsonNode("number", value, line, column)


def parse_jsonc(text: str) -> JsonNode:
    return _Parser(text).parse()
