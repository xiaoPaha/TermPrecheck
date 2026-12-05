"""Bounded, read-only discovery of supported agent configuration files."""

from __future__ import annotations

import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

from .models import ConfigFile, ConfigKind, ScanIssue

MAX_FILE_BYTES = 2 * 1024 * 1024

ENV_FILENAMES = (
    ".env",
    ".env.local",
    ".env.development",
    ".env.development.local",
    ".env.production",
    ".env.production.local",
    ".env.test",
    ".env.test.local",
    ".env.staging",
    ".env.staging.local",
)


class ScanTargetError(ValueError):
    """The requested scan root cannot be used."""


@dataclass(slots=True, frozen=True)
class _Candidate:
    path: Path
    kind: ConfigKind
    is_user: bool


@dataclass(slots=True)
class DiscoveryResult:
    files: list[ConfigFile]
    issues: list[ScanIssue]


def resolve_target(target: str | Path) -> Path:
    raw = str(target).strip()
    if not raw:
        raw = "."
    if "\x00" in raw:
        raise ScanTargetError("扫描路径包含无法处理的字符")
    try:
        path = Path(raw).expanduser().resolve(strict=False)
    except (OSError, RuntimeError) as exc:
        raise ScanTargetError(f"无法解析扫描路径：{exc}") from exc
    if not path.exists():
        raise ScanTargetError(f"扫描路径不存在：{path}")
    if not path.is_dir():
        raise ScanTargetError(f"扫描路径不是目录：{path}")
    try:
        with os.scandir(path) as entries:
            next(entries, None)
    except OSError as exc:
        raise ScanTargetError(f"无法读取扫描目录：{exc}") from exc
    return path


def _display_project_path(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _display_user_path(path: Path) -> str:
    try:
        relative = path.relative_to(Path.home())
        return "~/" + relative.as_posix()
    except (OSError, ValueError):
        return str(path)


def _project_candidates(root: Path) -> list[_Candidate]:
    result = [
        _Candidate(root / name, ConfigKind.DOTENV, False) for name in ENV_FILENAMES
    ]
    result.extend(
        [
            _Candidate(root / ".claude" / "settings.json", ConfigKind.CLAUDE_SETTINGS, False),
            _Candidate(
                root / ".claude" / "settings.local.json",
                ConfigKind.CLAUDE_SETTINGS,
                False,
            ),
            _Candidate(root / ".mcp.json", ConfigKind.MCP, False),
            _Candidate(root / ".vscode" / "mcp.json", ConfigKind.MCP, False),
        ]
    )
    return result


def _desktop_config_candidates() -> list[Path]:
    paths: list[Path] = []
    if sys.platform.startswith("win"):
        appdata = os.environ.get("APPDATA")
        if appdata:
            paths.append(Path(appdata) / "Claude" / "claude_desktop_config.json")
    elif sys.platform == "darwin":
        paths.append(
            Path.home()
            / "Library"
            / "Application Support"
            / "Claude"
            / "claude_desktop_config.json"
        )
    else:
        config_home = os.environ.get("XDG_CONFIG_HOME")
        base = Path(config_home) if config_home else Path.home() / ".config"
        paths.append(base / "Claude" / "claude_desktop_config.json")
    return paths


def _user_candidates() -> tuple[list[_Candidate], list[ScanIssue]]:
    issues: list[ScanIssue] = []
    candidates: list[_Candidate] = []
    try:
        home = Path.home()
    except (OSError, RuntimeError) as exc:
        return [], [ScanIssue(path="~", message=f"无法确定用户目录：{exc}")]

    candidates.append(_Candidate(home / ".claude" / "settings.json", ConfigKind.CLAUDE_SETTINGS, True))
    candidates.append(_Candidate(home / ".claude.json", ConfigKind.CLAUDE_GLOBAL, True))
    try:
        desktop = _desktop_config_candidates()
    except (OSError, RuntimeError) as exc:
        issues.append(ScanIssue(path="~", message=f"无法定位 Claude Desktop 配置：{exc}"))
        desktop = []
    candidates.extend(_Candidate(path, ConfigKind.MCP, True) for path in desktop)
    return candidates, issues


def discover(root: Path, include_user: bool = False) -> DiscoveryResult:
    root = root.resolve(strict=False)
    candidates = _project_candidates(root)
    extra_issues: list[ScanIssue] = []
    if include_user:
        user_candidates, user_issues = _user_candidates()
        candidates.extend(user_candidates)
        extra_issues.extend(user_issues)

    files: list[ConfigFile] = []
    issues: list[ScanIssue] = list(extra_issues)
    seen: set[str] = set()

    for candidate in candidates:
        if candidate.is_user:
            display_path = _display_user_path(candidate.path)
        else:
            display_path = _display_project_path(candidate.path, root)

        try:
            file_stat = candidate.path.lstat()
        except FileNotFoundError:
            continue
        except OSError as exc:
            issues.append(
                ScanIssue(
                    path=display_path,
                    message=f"无法检查路径状态，已跳过：{exc.strerror or exc}",
                    kind="unreadable",
                )
            )
            continue

        if stat.S_ISLNK(file_stat.st_mode):
            issues.append(
                ScanIssue(
                    path=display_path,
                    message="这是符号链接；为避免越界读取，扫描器没有跟随它。",
                    kind="symlink",
                )
            )
            continue
        if not stat.S_ISREG(file_stat.st_mode):
            issues.append(
                ScanIssue(
                    path=display_path,
                    message="候选配置路径不是普通文件，已跳过。",
                    kind="not-a-file",
                )
            )
            continue

        if not candidate.is_user:
            try:
                resolved = candidate.path.resolve(strict=True)
                resolved.relative_to(root)
            except (OSError, RuntimeError, ValueError):
                issues.append(
                    ScanIssue(
                        path=display_path,
                        message="配置解析后位于扫描目录之外，未读取。",
                        kind="outside-root",
                    )
                )
                continue

        normalized = os.path.normcase(os.path.abspath(candidate.path))
        if normalized in seen:
            continue
        seen.add(normalized)

        files.append(
            ConfigFile(
                path=str(candidate.path),
                display_path=display_path,
                kind=candidate.kind,
                is_user=candidate.is_user,
            )
        )

    files.sort(key=lambda item: (item.display_path, item.path))
    issues.sort(key=lambda item: (item.path, item.line or 0, item.message))
    return DiscoveryResult(files=files, issues=issues)
