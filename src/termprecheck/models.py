from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

SCHEMA_VERSION = 1


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"

    @property
    def label(self) -> str:
        return {
            "critical": "严重",
            "high": "高",
            "medium": "中",
            "low": "低",
        }[self.value]

    @property
    def rank(self) -> int:
        return {
            "critical": 0,
            "high": 1,
            "medium": 2,
            "low": 3,
        }[self.value]


SEVERITIES: tuple[Severity, ...] = (
    Severity.CRITICAL,
    Severity.HIGH,
    Severity.MEDIUM,
    Severity.LOW,
)
BLOCKING_SEVERITIES = frozenset({Severity.CRITICAL, Severity.HIGH})


class ConfigKind(str, Enum):
    DOTENV = "dotenv"
    CLAUDE_SETTINGS = "claude-settings"
    CLAUDE_GLOBAL = "claude-global"
    MCP = "mcp"


@dataclass(slots=True, frozen=True)
class ConfigFile:
    """A discovered local config file.

    ``path`` is absolute and is only used by the scanner. UI and reports use
    ``display_path``, which keeps project files relative to the scan root.
    """

    path: str
    display_path: str
    kind: ConfigKind
    is_user: bool = False


@dataclass(slots=True, frozen=True)
class Location:
    path: str
    line: int | None = None
    column: int | None = None
    pointer: str | None = None

    def display(self) -> str:
        text = self.path
        if self.line is not None:
            text += f":{self.line}"
            if self.column is not None:
                text += f":{self.column}"
        if self.pointer:
            text += f"  →  {self.pointer}"
        return text

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "pointer": self.pointer,
        }


@dataclass(slots=True, frozen=True)
class Finding:
    rule_id: str
    title: str
    category: str
    severity: Severity
    location: Location
    what_it_does: str
    consequence: str
    recommendation: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "title": self.title,
            "category": self.category,
            "severity": self.severity.value,
            "severity_label": self.severity.label,
            "location": self.location.to_dict(),
            "what_it_does": self.what_it_does,
            "consequence": self.consequence,
            "recommendation": self.recommendation,
        }


@dataclass(slots=True, frozen=True)
class ScanIssue:
    path: str
    message: str
    kind: str = "incomplete"
    line: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "message": self.message,
            "kind": self.kind,
            "line": self.line,
        }


class OperationState(str, Enum):
    PRECLEARED = "precleared"
    LEARNED = "learned"
    REVIEW = "review"
    FLAGGED = "flagged"

    @property
    def label(self) -> str:
        return {
            "precleared": "预放行",
            "learned": "已学习放行",
            "review": "待确认",
            "flagged": "已标记",
        }[self.value]

    @property
    def rank(self) -> int:
        return {
            "flagged": 0,
            "review": 1,
            "learned": 2,
            "precleared": 3,
        }[self.value]


@dataclass(slots=True, frozen=True)
class Operation:
    """A terminal command observed in agent configuration.

    Commands are never executed. ``label`` is a deliberately sanitized,
    display-only description (never arbitrary arguments); the exact source is
    available through ``location``.
    """

    state: OperationState
    source: str
    location: Location
    label: str
    reason: str
    rule_id: str | None = None
    command: str = ""
    fingerprint: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "state_label": self.state.label,
            "source": self.source,
            "location": self.location.to_dict(),
            "label": self.label,
            "reason": self.reason,
            "rule_id": self.rule_id,
            "command": self.command,
            "fingerprint": self.fingerprint,
        }


@dataclass(slots=True, frozen=True)
class KnowledgeNote:
    key: str
    note: str
    source: str
    trusted: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "note": self.note,
            "source": self.source,
            "trusted": self.trusted,
        }


@dataclass(slots=True, frozen=True)
class KnowledgeLesson:
    title: str
    body: str
    source: str
    trusted: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "body": self.body,
            "source": self.source,
            "trusted": self.trusted,
        }


@dataclass(slots=True)
class KnowledgeSnapshot:
    """Read-only knowledge used to enrich triage and later command guides."""

    files: list[str] = field(default_factory=list)
    notes: list[KnowledgeNote] = field(default_factory=list)
    lessons: list[KnowledgeLesson] = field(default_factory=list)
    personal_safe_commands: list[str] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "files": list(self.files),
            "notes": [note.to_dict() for note in self.notes],
            "lessons": [lesson.to_dict() for lesson in self.lessons],
        }


@dataclass(slots=True)
class ScannedFile:
    path: str
    kind: ConfigKind
    findings: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "kind": self.kind.value,
            "findings": self.findings,
        }


@dataclass(slots=True)
class ScanReport:
    schema_version: int
    tool_version: str
    root: str
    include_user: bool
    findings: list[Finding] = field(default_factory=list)
    issues: list[ScanIssue] = field(default_factory=list)
    files: list[ScannedFile] = field(default_factory=list)
    operations: list[Operation] = field(default_factory=list)
    knowledge: KnowledgeSnapshot = field(default_factory=KnowledgeSnapshot)
    duration_ms: float = 0.0

    @property
    def complete(self) -> bool:
        return not self.issues

    @property
    def has_blocking_findings(self) -> bool:
        return any(item.severity in BLOCKING_SEVERITIES for item in self.findings)

    @property
    def exit_code(self) -> int:
        # An incomplete scan wins over a clean/finding verdict: the result cannot
        # be presented as a trustworthy complete result. Findings are still shown.
        if self.issues:
            return 2
        if self.has_blocking_findings:
            return 1
        return 0

    def severity_counts(self) -> dict[str, int]:
        counts = {severity.value: 0 for severity in SEVERITIES}
        for finding in self.findings:
            counts[finding.severity.value] += 1
        return counts

    def operation_counts(self) -> dict[str, int]:
        counts = {state.value: 0 for state in OperationState}
        for operation in self.operations:
            counts[operation.state.value] += 1
        counts["total"] = len(self.operations)
        return counts

    def summary(self) -> dict[str, Any]:
        counts = self.severity_counts()
        return {
            **counts,
            "total": len(self.findings),
            "files_scanned": len(self.files),
            "issues": len(self.issues),
            "operations": self.operation_counts(),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "tool": "termprecheck",
            "tool_version": self.tool_version,
            "root": self.root,
            "include_user": self.include_user,
            "complete": self.complete,
            "exit_code": self.exit_code,
            "duration_ms": round(self.duration_ms, 2),
            "summary": self.summary(),
            "findings": [finding.to_dict() for finding in self.findings],
            "issues": [issue.to_dict() for issue in self.issues],
            "files": [scanned_file.to_dict() for scanned_file in self.files],
            "operations": [operation.to_dict() for operation in self.operations],
            "knowledge": self.knowledge.to_dict(),
        }
