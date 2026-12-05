"""Conservative, non-executing triage for commands found in agent configs.

A "precleared" command only means: within this static, deliberately narrow
allowlist it has no detected ability to modify the system, exfiltrate data, or
execute remote/decoded payloads. It is not a runtime guarantee, and it never
suppresses a finding.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Container

from .adapters.types import CommandFact
from .models import ConfigFile, Location, Operation, OperationState
from .redact import redact_secrets

MAX_COMMAND_CHARS = 8000
MAX_DISPLAY_COMMAND_CHARS = 600
_SAFE_LABELS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^pwd$"), "查看当前目录"),
    (
        re.compile(
            r"^(?:python|python3|node|npm|git|pip|uv) --version$"
        ),
        "查看工具版本",
    ),
    (
        re.compile(r"^python -m pip --version$"),
        "查看 pip 版本",
    ),
    (
        re.compile(r"^ls(?: -[alh]{1,3})?$"),
        "列出当前目录",
    ),
    (
        re.compile(r"^Get-Location$"),
        "查看当前位置",
    ),
    (
        re.compile(r"^Get-ChildItem$"),
        "列出当前目录",
    ),
    (
        re.compile(r"^git status(?: (?:--short|--porcelain|-s|-b|--branch))*$"),
        "查看 Git 工作区状态",
    ),
    (
        re.compile(
            r"^git (?:diff(?: (?:--stat|--name-only|--name-status|--cached|--staged))*"
            r"|branch --show-current|rev-parse --show-toplevel)$"
        ),
        "只读 Git 检查",
    ),
    (
        re.compile(r"^git log(?: --oneline)?(?: -n [1-9]\d{0,2})?(?: -[1-9]\d{0,2})?$"),
        "查看 Git 历史",
    ),
)

_SHELL_META_RE = re.compile(r"[;&|<>`$]")
_EXECUTABLE_RE = re.compile(r"^[A-Za-z0-9._+\-/\\]{1,80}$")
_MUTATING_FIRST = frozenset(
    {
        "rm",
        "rmdir",
        "mv",
        "cp",
        "mkdir",
        "touch",
        "chmod",
        "chown",
        "kill",
        "pkill",
        "taskkill",
        "remove-item",
        "del",
        "erase",
        "move",
        "copy",
        "ren",
        "format",
        "diskpart",
        "reg",
        "sc",
        "schtasks",
        "shutdown",
        "reboot",
        "sudo",
        "doas",
        "runas",
    }
)
_MUTATING_GIT_SUBCOMMANDS = frozenset(
    {
        "add",
        "commit",
        "reset",
        "clean",
        "checkout",
        "restore",
        "switch",
        "merge",
        "rebase",
        "pull",
        "push",
        "fetch",
        "stash",
        "config",
        "init",
        "clone",
    }
)

_DANGEROUS_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(
            r"(?is)\b(?:curl|wget)\b[^\n|;]*\|\s*(?:sudo\s+)?"
            r"(?:(?:ba|z|k|da|fi)?sh|python(?:3(?:\.\d+)?)?|node|perl|ruby)\b"
        ),
        "从网络下载内容后直接交给解释器/shell 执行",
    ),
    (
        re.compile(
            r"(?is)\b(?:iwr|irm|invoke-webrequest|invoke-restmethod|curl|wget)"
            r"\b[^\n|]*\|\s*(?:iex|invoke-expression)\b"
        ),
        "用 PowerShell 下载内容后交给 Invoke-Expression 执行",
    ),
    (
        re.compile(
            r"(?is)\b(?:iex|invoke-expression)\b[^\n]*"
            r"(?:downloadstring|invoke-webrequest|net\.webclient)\b"
        ),
        "用 PowerShell 下载并执行字符串",
    ),
    (
        re.compile(
            r"(?is)\b(?:base64\s+(?:--decode|-d)|openssl\s+base64\s+-d)"
            r"\b[^\n|]*\|\s*(?:sudo\s+)?(?:(?:ba|z|k|da|fi)?sh)\b"
        ),
        "解码 base64 内容后直接交给 shell 执行",
    ),
    (
        re.compile(
            r"(?is)\beval\b[^\n]*(?:\$\(\s*(?:curl|wget)\b|<\s*\(\s*(?:curl|wget)\b)"
        ),
        "用 eval 执行远程下载得到的内容",
    ),
    (
        re.compile(r"(?is)\b(?:source|\.)\s*<\(\s*(?:curl|wget)\b"),
        "直接 source 远程下载得到的 shell 内容",
    ),
)


@dataclass(slots=True, frozen=True)
class CommandAssessment:
    state: OperationState
    label: str
    reason: str
    rule_id: str | None = None


def detect_dangerous_command(command: str) -> str | None:
    for pattern, label in _DANGEROUS_PATTERNS:
        if pattern.search(command):
            return label
    return None


def normalize_command(command: str) -> str:
    return " ".join(command.strip().split())


def command_fingerprint(command: str) -> str:
    return hashlib.sha256(normalize_command(command).encode("utf-8")).hexdigest()


def _command_display(command: str) -> str:
    # The command report intentionally shows command text, but never the
    # literal value of a recognized credential and never unbounded config data.
    text = re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]+", " ", command)
    text = redact_secrets(text).strip()
    if len(text) > MAX_DISPLAY_COMMAND_CHARS:
        text = text[:MAX_DISPLAY_COMMAND_CHARS] + "…"
    return text


def _normalize(command: str) -> str:
    return normalize_command(command)


def _program_label(command: str) -> str:
    first = command.strip().split(None, 1)[0] if command.strip() else ""
    first = first.strip("\"'")
    first = first.replace("\\", "/").rsplit("/", 1)[-1]
    if first.lower().endswith(".exe"):
        first = first[:-4]
    if not first or not _EXECUTABLE_RE.fullmatch(first):
        return "未识别的程序"
    return first[:60]


def _has_shell_meta(command: str) -> bool:
    return bool(_SHELL_META_RE.search(command)) or "\n" in command or "\r" in command


def _is_clearly_mutating(command: str) -> bool:
    tokens = command.lower().split()
    if not tokens:
        return False
    first = tokens[0].replace("\\", "/").rsplit("/", 1)[-1]
    if first.lower().endswith(".exe"):
        first = first[:-4]
    if first in _MUTATING_FIRST:
        return True
    return first == "git" and len(tokens) > 1 and tokens[1] in _MUTATING_GIT_SUBCOMMANDS


def classify_command(
    command: str,
    personal_safe_commands: list[str] | tuple[str, ...] = (),
    learned_safe_fingerprints: Container[str] = frozenset(),
) -> CommandAssessment:
    normalized = _normalize(command)
    if not normalized:
        return CommandAssessment(
            state=OperationState.REVIEW,
            label="空命令",
            reason="命令为空，无法判断。",
        )
    if len(normalized) > MAX_COMMAND_CHARS:
        return CommandAssessment(
            state=OperationState.REVIEW,
            label="超长命令",
            reason="命令长度超过分析上限，未尝试判断。",
        )

    dangerous = detect_dangerous_command(normalized)
    if dangerous is not None:
        return CommandAssessment(
            state=OperationState.FLAGGED,
            label="下载或解码后执行",
            reason=dangerous,
            rule_id="TPC-EXEC-001",
        )

    if command_fingerprint(normalized) in learned_safe_fingerprints:
        # Learned decisions are explicit human review results. They still never
        # override the deterministic dangerous-command checks above.
        return CommandAssessment(
            state=OperationState.LEARNED,
            label=f"{_program_label(normalized)}（已学习放行）",
            reason="这是本项目上一次人工复核后记住的命令；只影响预检分级，不覆盖任何 finding。",
        )

    if _has_shell_meta(normalized):
        return CommandAssessment(
            state=OperationState.REVIEW,
            label=f"{_program_label(normalized)}（含 shell 组合）",
            reason="包含管道、重定向、变量替换或命令串联，无法静态证明只读。",
        )

    if _is_clearly_mutating(normalized):
        return CommandAssessment(
            state=OperationState.REVIEW,
            label=f"{_program_label(normalized)}（修改性命令）",
            reason="包含明显的写入、删除、权限或仓库修改动作，不进入自动预放行。",
        )

    for pattern, safe_label in _SAFE_LABELS:
        if pattern.fullmatch(normalized):
            return CommandAssessment(
                state=OperationState.PRECLEARED,
                label=normalized,
                reason=f"保守预放行：{safe_label}。",
            )

    personal_safe = {
        _normalize(item) for item in personal_safe_commands if item.strip()
    }
    if normalized in personal_safe:
        return CommandAssessment(
            state=OperationState.PRECLEARED,
            label=f"{_program_label(normalized)}（个人知识库预放行）",
            reason="精确匹配个人知识库中的 safe_commands 条目。",
        )

    return CommandAssessment(
        state=OperationState.REVIEW,
        label=_program_label(normalized),
        reason="未命中保守预放行规则，也没有个人知识库的精确预放行条目；建议人工确认。",
    )


def build_operations(
    config: ConfigFile,
    commands: list[CommandFact],
    personal_safe_commands: list[str] | tuple[str, ...] = (),
    learned_safe_fingerprints: Container[str] = frozenset(),
) -> list[Operation]:
    operations: list[Operation] = []
    seen: set[tuple[str, int, int]] = set()
    for command in commands:
        location = Location(
            path=config.display_path,
            line=command.line,
            column=command.column,
            pointer=command.pointer,
        )
        key = (location.path, location.line or 0, location.column or 0)
        if key in seen:
            continue
        seen.add(key)
        assessment = classify_command(
            command.command,
            personal_safe_commands,
            learned_safe_fingerprints,
        )
        operations.append(
            Operation(
                state=assessment.state,
                source=command.source,
                location=location,
                label=assessment.label,
                reason=assessment.reason,
                rule_id=assessment.rule_id,
                command=_command_display(command.command),
                fingerprint=command_fingerprint(command.command),
            )
        )
    return operations
