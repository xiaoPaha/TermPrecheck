"""Conservative checks for Claude Code permission settings."""

from __future__ import annotations

import re

from ..adapters import Document
from ..adapters.types import NodeRef
from ..models import Severity
from .common import make_finding

_BROAD_BASH = re.compile(r"^Bash\(\s*\*+(?:\s*:\s*\*+)?\s*\)$")


def _is_broad_allow(value: str) -> bool:
    # Tool names are case-sensitive. Do not turn "bash" (which is not the
    # Claude Code Bash tool name) into a finding.
    normalized = " ".join(value.strip().split())
    if normalized in {"*", "Bash", "Bash(*)", "Bash(**:*)"}:
        return True
    return bool(_BROAD_BASH.fullmatch(normalized))


def _bypass_finding(document: Document, ref: NodeRef):
    return make_finding(
        rule_id="TPC-PERM-001",
        title="权限绕过模式已开启",
        category="权限",
        severity=Severity.CRITICAL,
        config=document.config,
        line=ref.node.line,
        column=ref.node.column,
        pointer=ref.pointer,
        what_it_does=(
            "`permissions.defaultMode` 被设为 `bypassPermissions`。"
            "它让 Agent 对工具调用（包括执行 shell 命令和修改文件）跳过逐次确认。"
        ),
        consequence=(
            "仓库内容、网页/MCP 返回的文本或提示注入一旦影响 Agent，恶意动作会在你的用户权限下直接执行。"
            "没有最后一道人工确认，可能读写敏感文件、执行任意命令或外传数据。"
        ),
        recommendation=(
            "删除该键或改为 `default`。自动化场景应使用精确的 `permissions.allow` 规则放行必要命令，"
            "并把高风险命令放进 `permissions.deny`。"
        ),
    )


def _broad_allow_finding(document: Document, ref: NodeRef):
    pattern = ref.node.value
    all_tools = pattern.strip() == "*"
    if all_tools:
        title = "所有工具免确认"
        what = (
            "`permissions.allow` 包含 `*`，这会让 Agent 无需逐次确认就使用所有受支持的工具。"
        )
    else:
        title = "Bash 权限过宽"
        what = (
            f"`permissions.allow` 中的 `{pattern}` 让 Agent 无需逐次确认就能执行任意 Bash 命令。"
        )
    return make_finding(
        rule_id="TPC-PERM-002",
        title=title,
        category="权限",
        severity=Severity.HIGH,
        config=document.config,
        line=ref.node.line,
        column=ref.node.column,
        pointer=ref.pointer,
        what_it_does=what,
        consequence=(
            "一条被污染的模型输入即可让 Agent 删除或覆盖文件、读取凭据、执行任意命令或向外发送数据；"
            "交互确认这一层保护被绕过。"
        ),
        recommendation=(
            "删除这条宽泛规则，收窄为最小命令前缀（例如 `Bash(git status:*)`）。"
            "不要在日常或生产项目中保留通配 shell 权限。"
        ),
    )


def check_permissions(document: Document) -> list:
    facts = document.claude
    default_mode = facts.default_mode
    if default_mode is not None and default_mode.node.value == "bypassPermissions":
        # The bypass mode already supersedes per-tool allows. Report one clear
        # root cause instead of adding duplicate broad-allow findings.
        return [_bypass_finding(document, default_mode)]

    findings = []
    for ref in facts.allow:
        if _is_broad_allow(ref.node.value):
            findings.append(_broad_allow_finding(document, ref))
    return findings
