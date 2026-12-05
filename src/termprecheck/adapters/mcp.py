"""Extract MCP server definitions from common Claude/VS Code schemas."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..parsers.jsonc import JsonNode, make_pointer
from .types import NodeRef, ValueFact


@dataclass(slots=True)
class McpServer:
    name: str
    node: JsonNode
    pointer: str
    command: NodeRef | None = None
    command_line: str | None = None
    url: NodeRef | None = None
    transport: str | None = None
    env_values: list[ValueFact] = field(default_factory=list)
    header_values: list[ValueFact] = field(default_factory=list)


def _read_string_map(
    node: JsonNode | None,
    base_parts: tuple[str | int, ...],
    source: str,
    kind: str,
) -> list[ValueFact]:
    if node is None or node.kind != "object":
        return []
    result: list[ValueFact] = []
    for key, child in node.items():
        if child.kind != "string":
            continue
        result.append(
            ValueFact(
                key=key,
                value=child.value,
                line=child.line,
                column=child.column,
                pointer=make_pointer(base_parts + (key,)),
                source=source,
                kind=kind,
            )
        )
    return result


def _read_server(
    name: str,
    node: JsonNode,
    base_parts: tuple[str | int, ...],
) -> McpServer:
    server = McpServer(name=name, node=node, pointer=make_pointer(base_parts))
    if node.kind != "object":
        return server

    command_node = node.child("command")
    if command_node is not None and command_node.kind == "string":
        server.command = NodeRef(
            node=command_node,
            pointer=make_pointer(base_parts + ("command",)),
        )
        pieces = [command_node.value]
        args = node.child("args")
        if args is not None and args.kind == "array":
            for argument in args.elements():
                if argument.kind == "string":
                    pieces.append(argument.value)
        server.command_line = " ".join(pieces)

    url_node = node.child("url")
    if url_node is not None and url_node.kind == "string":
        server.url = NodeRef(
            node=url_node,
            pointer=make_pointer(base_parts + ("url",)),
        )

    transport_node = node.child("type")
    if transport_node is not None and transport_node.kind == "string":
        server.transport = transport_node.value

    server.env_values = _read_string_map(
        node.child("env"),
        base_parts + ("env",),
        f"MCP server `{name}` 的 env",
        "env",
    )
    server.header_values = _read_string_map(
        node.child("headers"),
        base_parts + ("headers",),
        f"MCP server `{name}` 的 headers",
        "header",
    )
    return server


def read_mcp_servers(root: JsonNode) -> list[McpServer]:
    if root.kind != "object":
        return []
    result: list[McpServer] = []
    for map_key in ("mcpServers", "servers"):
        servers = root.child(map_key)
        if servers is None or servers.kind != "object":
            continue
        for name, node in servers.items():
            result.append(_read_server(name, node, (map_key, name)))
    return result
