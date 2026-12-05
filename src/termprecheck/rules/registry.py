from __future__ import annotations

from collections.abc import Callable

from ..adapters import Document
from ..models import Finding
from .environment import check_environment
from .execution import check_execution
from .mcp import check_mcp
from .permissions import check_permissions
from .secrets import check_secrets

RuleFunction = Callable[[Document], list[Finding]]

RULE_GROUPS: tuple[tuple[str, RuleFunction], ...] = (
    ("permissions", check_permissions),
    ("mcp", check_mcp),
    ("execution", check_execution),
    ("secrets", check_secrets),
    ("environment", check_environment),
)


def collect(document: Document) -> tuple[list[Finding], list[str]]:
    """Run rule groups defensively.

    A rule failure marks the scan incomplete instead of crashing the whole
    scanner. The exception detail is intentionally not surfaced because it may
    contain fragments of the configuration file.
    """

    findings: list[Finding] = []
    errors: list[str] = []
    for name, rule in RULE_GROUPS:
        try:
            findings.extend(rule(document))
        except Exception:  # noqa: BLE001 - one bad rule must not kill the scan
            errors.append(f"规则组 `{name}` 执行失败，扫描结果可能不完整。")
    return findings, errors
