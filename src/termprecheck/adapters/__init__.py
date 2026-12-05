"""Normalize parsed configs into small, rule-friendly facts."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..models import ConfigFile, ConfigKind
from ..parsers.dotenv import DotenvDocument
from ..parsers.jsonc import JsonNode
from .claude import ClaudeFacts, read_claude_facts
from .mcp import McpServer, read_mcp_servers
from .types import CommandFact, ValueFact


@dataclass(slots=True)
class Document:
    config: ConfigFile
    json_root: JsonNode | None = None
    claude: ClaudeFacts = field(default_factory=ClaudeFacts)
    mcp_servers: list[McpServer] = field(default_factory=list)
    values: list[ValueFact] = field(default_factory=list)
    commands: list[CommandFact] = field(default_factory=list)


def _dotenv_value_facts(dotenv: DotenvDocument) -> list[ValueFact]:
    return [
        ValueFact(
            key=entry.key,
            value=entry.value,
            line=entry.line,
            column=entry.column,
            pointer=entry.key,
            source="dotenv 文件",
            kind="env",
        )
        for entry in dotenv.entries
    ]


def _command_from_mcp(server: McpServer) -> CommandFact | None:
    if server.command is None or not server.command_line:
        return None
    return CommandFact(
        command=server.command_line,
        source=f"MCP · {server.name}",
        line=server.command.node.line,
        column=server.command.node.column,
        pointer=server.command.pointer,
    )


def build_document(
    config: ConfigFile,
    *,
    json_root: JsonNode | None = None,
    dotenv: DotenvDocument | None = None,
) -> Document:
    if config.kind is ConfigKind.DOTENV:
        assert dotenv is not None
        return Document(config=config, values=_dotenv_value_facts(dotenv))
    assert json_root is not None

    claude = read_claude_facts(json_root)
    mcp_servers = read_mcp_servers(json_root)
    values: list[ValueFact] = list(claude.env)
    for server in mcp_servers:
        values.extend(server.env_values)
        values.extend(server.header_values)

    commands: list[CommandFact] = list(claude.commands)
    for server in mcp_servers:
        command = _command_from_mcp(server)
        if command is not None:
            commands.append(command)

    return Document(
        config=config,
        json_root=json_root,
        claude=claude,
        mcp_servers=mcp_servers,
        values=values,
        commands=commands,
    )
