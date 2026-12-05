"""Literal credential checks for dotenv and agent/MCP configuration values."""

from __future__ import annotations

from ..adapters import Document
from ..adapters.types import ValueFact
from ..models import ConfigKind, Severity
from ..redact import find_secret
from .common import make_finding


def _finding(document: Document, fact: ValueFact, provider: str):
    is_dotenv = document.config.kind is ConfigKind.DOTENV
    if is_dotenv:
        what = (
            f"`{fact.source}` 中的 `{fact.key}` 直接包含一个匹配 {provider} 格式的字面值。"
            "本工具没有验证它是否仍然有效，也不会在报告中显示原值。"
        )
        consequence = (
            "`.env` 一旦被提交、打包、备份，或由 Agent 读取后外传，凭据就会以明文暴露。"
            "拿到它的人可以用你的身份调用对应服务、消耗额度或访问数据。"
        )
        recommendation = (
            "确认 `.env` 已在 `.gitignore` 中且从未进入版本历史；不要把值贴进聊天、日志或截图。"
            "如果它已经离开本机或被提交过，立即轮换密钥。"
        )
        severity = Severity.MEDIUM
    else:
        what = (
            f"`{fact.source}` 中的 `{fact.key}` 直接包含一个匹配 {provider} 格式的字面值。"
            "本工具没有验证它是否仍然有效，也不会在报告中显示原值。"
        )
        consequence = (
            "这类 Agent/MCP 配置通常会被复制、同步或分享；任何拿到配置文件的人都能获得该凭据，"
            "并以你的身份调用服务或访问数据。"
        )
        recommendation = (
            "不要把字面密钥写进配置文件；改为从环境变量或本机 secret store 注入。"
            "如果该值曾进入版本控制、备份或被第三方读取，立即轮换。"
        )
        severity = Severity.HIGH

    return make_finding(
        rule_id="TPC-SECRET-001",
        title="明文凭据",
        category="凭据暴露",
        severity=severity,
        config=document.config,
        line=fact.line,
        column=fact.column,
        pointer=fact.pointer,
        what_it_does=what,
        consequence=consequence,
        recommendation=recommendation,
    )


def check_secrets(document: Document) -> list:
    findings = []
    for fact in document.values:
        match = find_secret(fact.value)
        if match is None:
            continue
        findings.append(_finding(document, fact, match.provider))
    return findings
