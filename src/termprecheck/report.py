"""Human-readable and machine-readable report rendering."""

from __future__ import annotations

import json
import os
import re
import sys

from .models import OperationState, ScanReport

_RESET = "\033[0m"
_BOLD = "\033[1m"
_DIM = "\033[2m"
_COLORS = {
    "critical": "\033[1;31m",
    "high": "\033[1;33m",
    "medium": "\033[1;36m",
    "low": "\033[1;37m",
    "green": "\033[1;32m",
    "red": "\033[1;31m",
    "yellow": "\033[1;33m",
    "dim": _DIM,
}
_CONTROL_RE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]"
)


def should_color(stream, no_color: bool = False) -> bool:
    if no_color or os.environ.get("NO_COLOR"):
        return False
    return bool(getattr(stream, "isatty", lambda: False)())


def _clean(value: str) -> str:
    """Make config-derived text safe for terminal display."""

    return _CONTROL_RE.sub("�", value)


def _paint(value: str, color: str | None, enabled: bool) -> str:
    if not enabled or not color:
        return value
    return f"{_COLORS.get(color, color)}{value}{_RESET}"


def _heading(value: str, enabled: bool) -> str:
    return f"{_BOLD}{value}{_RESET}" if enabled else value


def render_json(report: ScanReport) -> str:
    return json.dumps(report.to_dict(), ensure_ascii=False, indent=2)


def render_text(report: ScanReport, color: bool | None = None) -> str:
    if color is None:
        color = should_color(sys.stdout)
    lines: list[str] = []
    counts = report.severity_counts()

    lines.append(_heading("TPC / 终端预检", color))
    lines.append(f"目标  {_clean(report.root)}")
    lines.append(
        f"文件  {len(report.files)} 个已扫描"
        f"   发现  {len(report.findings)} 条"
        f"   问题  {len(report.issues)} 项"
    )

    if report.issues:
        state = _paint("扫描不完整 · 结果不能视为完整", "red", color)
    elif not report.files:
        state = _paint("未找到可扫描的配置", "yellow", color)
    elif report.has_blocking_findings:
        state = _paint("需要处理 · 存在 critical/high", "red", color)
    else:
        state = _paint("未命中 critical/high", "green", color)
    lines.append(f"结论  {state}")
    lines.append(
        f"分布  critical {counts['critical']} · high {counts['high']} · "
        f"medium {counts['medium']} · low {counts['low']}"
    )
    if report.include_user:
        lines.append(_paint("范围  包含用户级配置", "dim", color))
    operation_counts = report.operation_counts()
    if operation_counts["total"]:
        lines.append(
            f"命令  {operation_counts['precleared']} 预放行 · "
            f"{operation_counts['learned']} 已学习 · "
            f"{operation_counts['review']} 待确认 · "
            f"{operation_counts['flagged']} 已标记"
        )
    if report.knowledge.files:
        lines.append("知识库  " + " · ".join(_clean(item) for item in report.knowledge.files))
    lines.append("")

    if report.issues:
        lines.append(_paint("扫描问题（导致退出码 2）", "yellow", color))
        for issue in report.issues:
            place = _clean(issue.path)
            if issue.line:
                place += f":{issue.line}"
            lines.append(f"  ! {place}  {_clean(issue.message)}")
        lines.append("")

    if not report.files:
        lines.append("本次扫描到 0 个受支持配置文件，没有内容可供判断。")
        lines.append("")

    for finding in report.findings:
        severity = finding.severity
        label = _paint(f"[{severity.value.upper()}]", severity.value, color)
        lines.append(f"{label} {_heading(_clean(finding.title), color)}")
        lines.append(
            f"  {_paint('规则', 'dim', color)}      {finding.rule_id}  ·  {_clean(finding.category)}"
        )
        lines.append(f"  {_paint('位置', 'dim', color)}      {_clean(finding.location.display())}")
        lines.append(f"  {_paint('在做什么', 'dim', color)}  {_clean(finding.what_it_does)}")
        lines.append(f"  {_paint('最坏后果', 'dim', color)}  {_clean(finding.consequence)}")
        lines.append(f"  {_paint('建议改法', 'dim', color)}  {_clean(finding.recommendation)}")
        lines.append("")

    if not report.findings and report.files:
        lines.append(_paint("未发现匹配当前规则集的风险项。", "green", color))
        lines.append("")

    if report.operations:
        operation_colors = {
            OperationState.PRECLEARED: "green",
            OperationState.LEARNED: "green",
            OperationState.REVIEW: "yellow",
            OperationState.FLAGGED: "red",
        }
        detailed = [
            operation
            for operation in report.operations
            if operation.state not in {OperationState.PRECLEARED, OperationState.LEARNED}
        ]
        if detailed:
            lines.append(_heading("命令报告（静态，不执行配置中的命令）", color))
            for operation in detailed:
                state = _paint(
                    f"[{operation.state.label}]",
                    operation_colors[operation.state],
                    color,
                )
                lines.append(
                    f"  {state} {_clean(operation.source)} · {_clean(operation.label)}"
                )
                lines.append(f"      {_clean(operation.location.display())}")
                lines.append(f"      {_clean(operation.reason)}")
            lines.append("")
        elif operation_counts["precleared"] or operation_counts["learned"]:
            lines.append(
                _paint(
                    "命令报告：本次观察到的命令全部命中只读预放行或已学习记录；"
                    "详情见 JSON 的 operations。",
                    "green",
                    color,
                )
            )
            lines.append("")

    lines.append(
        _paint(
            "只读 · 离线 · 从不执行配置中的命令。扫描干净不等于 Agent 运行时安全。",
            "dim",
            color,
        )
    )
    return "\n".join(lines).rstrip() + "\n"
