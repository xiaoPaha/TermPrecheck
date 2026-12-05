"""Checks for commands that download or decode code and execute it directly."""

from __future__ import annotations

from ..adapters import Document
from ..adapters.types import CommandFact
from ..models import Severity
from ..operations import detect_dangerous_command
from .common import make_finding


def _finding(document: Document, command: CommandFact, label: str):
    return make_finding(
        rule_id="TPC-EXEC-001",
        title="下载或解码后立即执行",
        category="命令执行",
        severity=Severity.HIGH,
        config=document.config,
        line=command.line,
        column=command.column,
        pointer=command.pointer,
        what_it_does=(
            f"{command.source} 的命令包含“{label}”。"
            "配置被触发时，它会执行来自网络或编码载荷的内容，而不是运行本地已审阅的可执行文件。"
        ),
        consequence=(
            "下载源或载荷被控制时，任意代码会以你的用户权限运行，可能读取项目文件、SSH 密钥、"
            "环境变量中的令牌，或在系统上建立持久化。"
        ),
        recommendation=(
            "移除远程管道或解码后执行的写法。将工具固定版本，先下载并校验哈希/签名，"
            "或改用仓库内已经审阅过的本地脚本。"
        ),
    )


def check_execution(document: Document) -> list:
    findings = []
    for command in document.commands:
        label = detect_dangerous_command(command.command)
        if label is not None:
            findings.append(_finding(document, command, label))
    return findings
