"""Checks for MCP trust and transport configuration."""

from __future__ import annotations

import ipaddress
from urllib.parse import urlsplit

from ..adapters import Document
from ..models import Severity
from .common import make_finding


def _is_loopback(hostname: str) -> bool:
    lowered = hostname.lower().rstrip(".")
    if lowered == "localhost" or lowered.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(lowered).is_loopback
    except ValueError:
        return False


def _auto_trust_finding(document: Document):
    ref = document.claude.enable_all_project_mcp_servers
    assert ref is not None
    return make_finding(
        rule_id="TPC-MCP-001",
        title="自动信任项目 MCP 服务器",
        category="MCP / 信任",
        severity=Severity.HIGH,
        config=document.config,
        line=ref.node.line,
        column=ref.node.column,
        pointer=ref.pointer,
        what_it_does=(
            "`enableAllProjectMcpServers` 设为 `true`。打开项目时，Agent 会自动信任仓库声明的全部 "
            "MCP server，而不是逐个询问。"
        ),
        consequence=(
            "克隆恶意或被篡改的仓库时，其中的 `.mcp.json` 可以让 Agent 启动任意本地进程。"
            "该进程以你的用户权限运行，可能读取项目外的文件、环境变量和本地凭据。"
        ),
        recommendation=(
            "删除该设置，改为按需批准每个 MCP server；或只把审阅过的 server 名称加入 "
            "`enabledMcpjsonServers` 白名单。"
        ),
    )


def _insecure_url_finding(document: Document, server):
    ref = server.url
    assert ref is not None
    parsed = urlsplit(ref.node.value)
    hostname = parsed.hostname or ""
    shown_host = hostname
    if parsed.port and parsed.port != 80:
        shown_host += f":{parsed.port}"
    return make_finding(
        rule_id="TPC-MCP-002",
        title="MCP 远程连接未加密",
        category="MCP / 网络",
        severity=Severity.HIGH,
        config=document.config,
        line=ref.node.line,
        column=ref.node.column,
        pointer=ref.pointer,
        what_it_does=(
            f"MCP server `{server.name}` 的 `url` 使用未加密的 HTTP 连接 `{shown_host}`。"
            "工具调用参数、返回内容和认证头都会以明文经过网络。"
        ),
        consequence=(
            "同一网络路径上的攻击者可以读取或篡改 MCP 流量，窃取认证头，或向 Agent 注入伪造的工具结果。"
        ),
        recommendation=(
            "改用 `https://`。如果服务只在本机，可使用 `127.0.0.1` 或 `localhost`，"
            "并确认该服务没有暴露到局域网。"
        ),
    )


def check_mcp(document: Document) -> list:
    findings = []
    if document.claude.enable_all_project_mcp_servers is not None:
        findings.append(_auto_trust_finding(document))

    for server in document.mcp_servers:
        if server.url is None:
            continue
        parsed = urlsplit(server.url.node.value)
        if parsed.scheme.lower() != "http":
            continue
        hostname = parsed.hostname
        if not hostname or _is_loopback(hostname):
            continue
        findings.append(_insecure_url_finding(document, server))
    return findings
