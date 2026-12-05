"""Checks for environment switches that disable TLS verification."""

from __future__ import annotations

from ..adapters import Document
from ..adapters.types import ValueFact
from ..models import Severity
from .common import make_finding

_TLS_DISABLING_VALUES: dict[str, frozenset[str]] = {
    "NODE_TLS_REJECT_UNAUTHORIZED": frozenset({"0"}),
    "PYTHONHTTPSVERIFY": frozenset({"0"}),
    "GIT_SSL_NO_VERIFY": frozenset({"true", "1", "yes", "on"}),
    "NPM_CONFIG_STRICT_SSL": frozenset({"false", "0", "no"}),
}


def _finding(document: Document, fact: ValueFact):
    return make_finding(
        rule_id="TPC-ENV-001",
        title="关闭 TLS 证书校验",
        category="环境变量",
        severity=Severity.HIGH,
        config=document.config,
        line=fact.line,
        column=fact.column,
        pointer=fact.pointer,
        what_it_does=(
            f"`{fact.source}` 设置了 `{fact.key}={fact.value}`，"
            "让受影响的进程关闭对 HTTPS/TLS 证书的校验。"
        ),
        consequence=(
            "该进程无法识别伪造证书；同一网络路径上的攻击者或恶意代理可以拦截、读取或篡改 HTTPS 流量，"
            "包括 API 密钥、工具调用参数和返回内容。"
        ),
        recommendation=(
            "删除该环境变量。需要信任企业或自签 CA 时，使用 `NODE_EXTRA_CA_CERTS` 等专用 CA 配置，"
            "而不是整体关闭证书校验。"
        ),
    )


def check_environment(document: Document) -> list:
    findings = []
    for fact in document.values:
        if fact.kind != "env":
            continue
        allowed = _TLS_DISABLING_VALUES.get(fact.key)
        if allowed is None:
            continue
        if fact.value.strip().lower() in allowed:
            findings.append(_finding(document, fact))
    return findings
