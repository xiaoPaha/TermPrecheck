from __future__ import annotations

from dataclasses import dataclass

from ..parsers.jsonc import JsonNode


@dataclass(slots=True, frozen=True)
class NodeRef:
    node: JsonNode
    pointer: str


@dataclass(slots=True, frozen=True)
class ValueFact:
    key: str
    value: str
    line: int | None
    column: int | None
    pointer: str | None
    source: str
    kind: str  # "env" or "header"


@dataclass(slots=True, frozen=True)
class CommandFact:
    command: str
    source: str
    line: int
    column: int | None
    pointer: str
