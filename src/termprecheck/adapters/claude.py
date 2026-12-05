"""Extract the security-relevant parts of Claude Code JSON settings."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..parsers.jsonc import JsonNode, make_pointer
from .types import CommandFact, NodeRef, ValueFact

_HELPER_COMMAND_KEYS = (
    "apiKeyHelper",
    "awsAuthRefresh",
    "awsCredentialExport",
    "otelHeadersHelper",
)


@dataclass(slots=True)
class ClaudeFacts:
    default_mode: NodeRef | None = None
    allow: list[NodeRef] = field(default_factory=list)
    enable_all_project_mcp_servers: NodeRef | None = None
    env: list[ValueFact] = field(default_factory=list)
    commands: list[CommandFact] = field(default_factory=list)


def _string_ref(node: JsonNode | None, pointer: str) -> NodeRef | None:
    if node is not None and node.kind == "string":
        return NodeRef(node=node, pointer=pointer)
    return None


def _collect_hook_commands(
    node: JsonNode,
    pointer_parts: tuple[str | int, ...],
    event_name: str | None,
    output: list[CommandFact],
    seen: set[str],
) -> None:
    if node.kind == "object":
        for key, child in node.items():
            child_parts = pointer_parts + (key,)
            if key == "command" and child.kind == "string":
                pointer = make_pointer(child_parts)
                if pointer in seen:
                    continue
                source = "Claude Code hook"
                if event_name:
                    source += f" · {event_name}"
                output.append(
                    CommandFact(
                        command=child.value,
                        source=source,
                        line=child.line,
                        column=child.column,
                        pointer=pointer,
                    )
                )
                seen.add(pointer)
            else:
                _collect_hook_commands(child, child_parts, event_name, output, seen)
    elif node.kind == "array":
        for index, child in enumerate(node.elements()):
            _collect_hook_commands(
                child,
                pointer_parts + (index,),
                event_name,
                output,
                seen,
            )


def read_claude_facts(root: JsonNode) -> ClaudeFacts:
    facts = ClaudeFacts()
    if root.kind != "object":
        return facts

    permissions = root.child("permissions")
    if permissions is not None and permissions.kind == "object":
        default_mode = permissions.child("defaultMode")
        facts.default_mode = _string_ref(
            default_mode,
            make_pointer(("permissions", "defaultMode")),
        )
        allow = permissions.child("allow")
        if allow is not None and allow.kind == "array":
            for index, item in enumerate(allow.elements()):
                if item.kind == "string":
                    facts.allow.append(
                        NodeRef(
                            node=item,
                            pointer=make_pointer(("permissions", "allow", index)),
                        )
                    )

    enable_all = root.child("enableAllProjectMcpServers")
    if enable_all is not None and enable_all.kind == "boolean" and enable_all.value is True:
        facts.enable_all_project_mcp_servers = NodeRef(
            node=enable_all,
            pointer=make_pointer(("enableAllProjectMcpServers",)),
        )

    env = root.child("env")
    if env is not None and env.kind == "object":
        for key, child in env.items():
            if child.kind != "string":
                continue
            facts.env.append(
                ValueFact(
                    key=key,
                    value=child.value,
                    line=child.line,
                    column=child.column,
                    pointer=make_pointer(("env", key)),
                    source="Claude Code settings 的 env",
                    kind="env",
                )
            )

    for key in _HELPER_COMMAND_KEYS:
        child = root.child(key)
        if child is not None and child.kind == "string":
            facts.commands.append(
                CommandFact(
                    command=child.value,
                    source=f"Claude Code {key}",
                    line=child.line,
                    column=child.column,
                    pointer=make_pointer((key,)),
                )
            )

    status_line = root.child("statusLine")
    if status_line is not None and status_line.kind == "object":
        command = status_line.child("command")
        if command is not None and command.kind == "string":
            facts.commands.append(
                CommandFact(
                    command=command.value,
                    source="Claude Code statusLine",
                    line=command.line,
                    column=command.column,
                    pointer=make_pointer(("statusLine", "command")),
                )
            )

    hooks = root.child("hooks")
    if hooks is not None:
        seen: set[str] = set()
        if hooks.kind == "object":
            for event_name, event_value in hooks.items():
                _collect_hook_commands(
                    event_value,
                    ("hooks", event_name),
                    event_name,
                    facts.commands,
                    seen,
                )
        else:
            _collect_hook_commands(hooks, ("hooks",), None, facts.commands, seen)

    facts.commands.sort(key=lambda item: item.pointer)
    return facts
