"""Read-only scan orchestration."""

from __future__ import annotations

import time
from dataclasses import replace
from pathlib import Path

from . import __version__
from .adapters import build_document
from .discovery import MAX_FILE_BYTES, ScanTargetError, discover, resolve_target
from .knowledge import load_knowledge
from .learning import LearningStore
from .models import (
    SCHEMA_VERSION,
    ConfigFile,
    ConfigKind,
    Finding,
    Operation,
    ScanIssue,
    ScanReport,
    ScannedFile,
)
from .operations import build_operations
from .parsers.dotenv import parse_dotenv
from .parsers.jsonc import JsoncError, parse_jsonc
from .redact import redact_secrets
from .rules import collect

__all__ = ["ScanTargetError", "scan"]


def _read_config_text(path: Path) -> tuple[str | None, ScanIssue | None]:
    try:
        file_size = path.stat().st_size
        if file_size > MAX_FILE_BYTES:
            return None, ScanIssue(
                path="",
                message=f"文件超过 {MAX_FILE_BYTES // 1024} KiB 上限，未完整扫描。",
                kind="too-large",
            )
        with path.open("rb") as handle:
            data = handle.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError:
        return None, ScanIssue(
            path="",
            message="配置文件在扫描期间消失，未读取。",
            kind="unreadable",
        )
    except OSError as exc:
        return None, ScanIssue(
            path="",
            message=f"无法读取文件：{exc.strerror or exc}",
            kind="unreadable",
        )

    if len(data) > MAX_FILE_BYTES:
        return None, ScanIssue(
            path="",
            message=f"文件超过 {MAX_FILE_BYTES // 1024} KiB 上限，未完整扫描。",
            kind="too-large",
        )
    try:
        return data.decode("utf-8-sig"), None
    except UnicodeDecodeError as exc:
        return None, ScanIssue(
            path="",
            message=f"不是有效的 UTF-8 文本（字节偏移 {exc.start}），未扫描。",
            kind="encoding",
        )


def _redact_finding(finding: Finding) -> Finding:
    return replace(
        finding,
        title=redact_secrets(finding.title),
        what_it_does=redact_secrets(finding.what_it_does),
        consequence=redact_secrets(finding.consequence),
        recommendation=redact_secrets(finding.recommendation),
    )


def _dedupe(findings: list[Finding]) -> list[Finding]:
    result: list[Finding] = []
    seen: set[tuple[str, str, int, int, str]] = set()
    for finding in findings:
        location = finding.location
        key = (
            finding.rule_id,
            location.path,
            location.line or 0,
            location.column or 0,
            location.pointer or "",
        )
        if key in seen:
            continue
        seen.add(key)
        result.append(finding)
    return result


def _sort_findings(findings: list[Finding]) -> list[Finding]:
    return sorted(
        findings,
        key=lambda item: (
            item.severity.rank,
            item.location.path,
            item.location.line or 0,
            item.location.column or 0,
            item.rule_id,
        ),
    )


def _redact_operation(operation: Operation) -> Operation:
    return replace(
        operation,
        source=redact_secrets(operation.source),
        label=redact_secrets(operation.label),
        reason=redact_secrets(operation.reason),
    )


def _sort_operations(operations: list[Operation]) -> list[Operation]:
    return sorted(
        operations,
        key=lambda item: (
            item.state.rank,
            item.location.path,
            item.location.line or 0,
            item.location.column or 0,
            item.source,
        ),
    )


def _process_file(
    config: ConfigFile,
    personal_safe_commands: list[str],
    learned_safe_fingerprints: frozenset[str],
) -> tuple[list[Finding], list[ScanIssue], list[Operation], bool]:
    findings: list[Finding] = []
    issues: list[ScanIssue] = []
    text, read_issue = _read_config_text(Path(config.path))
    if read_issue is not None:
        return [], [replace(read_issue, path=config.display_path)], [], False
    assert text is not None

    try:
        if config.kind is ConfigKind.DOTENV:
            parsed = parse_dotenv(text)
            for issue in parsed.issues:
                issues.append(
                    ScanIssue(
                        path=config.display_path,
                        line=issue.line,
                        message=f"dotenv 解析不完整：{issue.message}",
                        kind="parse",
                    )
                )
            document = build_document(config, dotenv=parsed)
        else:
            root = parse_jsonc(text)
            if root.kind != "object":
                issues.append(
                    ScanIssue(
                        path=config.display_path,
                        line=root.line,
                        message="JSON 顶层不是对象，无法检查预期配置字段。",
                        kind="schema",
                    )
                )
            document = build_document(config, json_root=root)
    except JsoncError as exc:
        return (
            [],
            [
                ScanIssue(
                    path=config.display_path,
                    line=exc.line,
                    message=f"JSON/JSONC 解析失败：{exc.message}",
                    kind="parse",
                )
            ],
            [],
            False,
        )

    file_findings, rule_errors = collect(document)
    for error in rule_errors:
        issues.append(
            ScanIssue(path=config.display_path, message=error, kind="rule")
        )
    findings.extend(file_findings)
    operations = build_operations(
        config,
        document.commands,
        personal_safe_commands,
        learned_safe_fingerprints,
    )
    return findings, issues, operations, True


def scan(
    target: str | Path,
    include_user: bool = False,
    *,
    learned_safe_fingerprints: set[str] | frozenset[str] | None = None,
) -> ScanReport:
    started = time.perf_counter()
    root = resolve_target(target)
    knowledge = load_knowledge(root, include_user=include_user)
    result = discover(root, include_user=include_user)
    if learned_safe_fingerprints is None:
        learned_safe_fingerprints = LearningStore().safe_fingerprints(root)

    findings: list[Finding] = []
    issues: list[ScanIssue] = [*knowledge.issues, *result.issues]
    files: list[ScannedFile] = []
    operations: list[Operation] = []
    personal_safe = knowledge.snapshot.personal_safe_commands

    for config in result.files:
        file_findings, file_issues, file_operations, parsed = _process_file(
            config,
            personal_safe,
            frozenset(learned_safe_fingerprints),
        )
        findings.extend(file_findings)
        issues.extend(file_issues)
        operations.extend(file_operations)
        if parsed:
            files.append(
                ScannedFile(
                    path=config.display_path,
                    kind=config.kind,
                    findings=len(file_findings),
                )
            )

    findings = _sort_findings(_dedupe([_redact_finding(item) for item in findings]))
    operations = _sort_operations(
        [_redact_operation(operation) for operation in operations]
    )
    # Commands that were precleared are informational only. They are never
    # allowed to change findings, issues, or the process exit code.
    per_file_counts: dict[str, int] = {}
    for finding in findings:
        per_file_counts[finding.location.path] = per_file_counts.get(finding.location.path, 0) + 1
    for scanned in files:
        scanned.findings = per_file_counts.get(scanned.path, 0)
    issues.sort(key=lambda item: (item.path, item.line or 0, item.message))
    files.sort(key=lambda item: (item.path, item.kind.value))
    report = ScanReport(
        schema_version=SCHEMA_VERSION,
        tool_version=__version__,
        root=str(root),
        include_user=include_user,
        findings=findings,
        issues=issues,
        files=files,
        operations=operations,
        knowledge=knowledge.snapshot,
    )
    report.duration_ms = (time.perf_counter() - started) * 1000
    return report
