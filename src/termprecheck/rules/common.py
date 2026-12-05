from __future__ import annotations

from ..models import ConfigFile, Finding, Location, Severity


def make_finding(
    *,
    rule_id: str,
    title: str,
    category: str,
    severity: Severity,
    config: ConfigFile,
    line: int | None,
    column: int | None,
    pointer: str | None,
    what_it_does: str,
    consequence: str,
    recommendation: str,
) -> Finding:
    return Finding(
        rule_id=rule_id,
        title=title,
        category=category,
        severity=severity,
        location=Location(
            path=config.display_path,
            line=line,
            column=column,
            pointer=pointer,
        ),
        what_it_does=what_it_does,
        consequence=consequence,
        recommendation=recommendation,
    )
