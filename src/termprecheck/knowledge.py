"""Read-only local knowledge loading.

Knowledge is deliberately file-based and deterministic. It is never trained
into a model and never written by the scanner. Project knowledge cannot grant
safe-command preclearance; only a user-level knowledge file can do that, so a
repository cannot bless its own commands.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .models import KnowledgeLesson, KnowledgeNote, KnowledgeSnapshot, ScanIssue
from .parsers.jsonc import JsoncError, parse_jsonc

KNOWLEDGE_RELATIVE_PATH = Path(".termprecheck") / "knowledge.json"
MAX_KNOWLEDGE_BYTES = 512 * 1024
MAX_NOTES = 300
MAX_LESSONS = 100


class KnowledgeError(ValueError):
    pass


@dataclass(slots=True)
class LoadedKnowledge:
    snapshot: KnowledgeSnapshot
    issues: list[ScanIssue]


def _display_personal(path: Path) -> str:
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except (OSError, ValueError):
        return str(path)


def _read_text(path: Path, display_path: str) -> tuple[str | None, ScanIssue | None]:
    try:
        file_stat = path.lstat()
    except FileNotFoundError:
        return None, None
    except OSError as exc:
        return None, ScanIssue(
            path=display_path,
            message=f"无法检查知识库文件：{exc.strerror or exc}",
            kind="knowledge",
        )
    if path.is_symlink():
        return None, ScanIssue(
            path=display_path,
            message="知识库是符号链接；为避免越界读取，未跟随。",
            kind="knowledge",
        )
    if not path.is_file():
        return None, ScanIssue(
            path=display_path,
            message="知识库路径不是普通文件。",
            kind="knowledge",
        )
    try:
        if file_stat.st_size > MAX_KNOWLEDGE_BYTES:
            return None, ScanIssue(
                path=display_path,
                message=f"知识库超过 {MAX_KNOWLEDGE_BYTES // 1024} KiB 上限。",
                kind="knowledge",
            )
        data = path.read_bytes()
    except OSError as exc:
        return None, ScanIssue(
            path=display_path,
            message=f"无法读取知识库：{exc.strerror or exc}",
            kind="knowledge",
        )
    if len(data) > MAX_KNOWLEDGE_BYTES:
        return None, ScanIssue(
            path=display_path,
            message=f"知识库超过 {MAX_KNOWLEDGE_BYTES // 1024} KiB 上限。",
            kind="knowledge",
        )
    try:
        return data.decode("utf-8-sig"), None
    except UnicodeDecodeError:
        return None, ScanIssue(
            path=display_path,
            message="知识库不是有效的 UTF-8 文本。",
            kind="knowledge",
        )


def _read_notes(node, source: str, trusted: bool) -> list[KnowledgeNote]:
    if node is None:
        return []
    if node.kind != "object":
        raise KnowledgeError("notes 必须是对象")
    notes: list[KnowledgeNote] = []
    for key, child in node.items():
        if child.kind != "string":
            raise KnowledgeError(f"notes.{key} 必须是字符串")
        if not key.strip() or len(key) > 180:
            raise KnowledgeError("notes 中存在空的或过长的键")
        note = child.value.strip()
        if not note:
            continue
        notes.append(
            KnowledgeNote(
                key=key,
                note=note[:4000],
                source=source,
                trusted=trusted,
            )
        )
        if len(notes) > MAX_NOTES:
            raise KnowledgeError(f"notes 超过 {MAX_NOTES} 条上限")
    return notes


def _read_lessons(node, source: str, trusted: bool) -> list[KnowledgeLesson]:
    if node is None:
        return []
    if node.kind != "array":
        raise KnowledgeError("lessons 必须是数组")
    lessons: list[KnowledgeLesson] = []
    for index, child in enumerate(node.elements()):
        if child.kind != "object":
            raise KnowledgeError(f"lessons[{index}] 必须是对象")
        title_node = child.child("title")
        body_node = child.child("body")
        if (
            title_node is None
            or title_node.kind != "string"
            or body_node is None
            or body_node.kind != "string"
        ):
            raise KnowledgeError(f"lessons[{index}] 必须包含字符串 title 和 body")
        title = title_node.value.strip()
        body = body_node.value.strip()
        if not title or not body:
            raise KnowledgeError(f"lessons[{index}] 的 title/body 不能为空")
        lessons.append(
            KnowledgeLesson(
                title=title[:180],
                body=body[:8000],
                source=source,
                trusted=trusted,
            )
        )
        if len(lessons) > MAX_LESSONS:
            raise KnowledgeError(f"lessons 超过 {MAX_LESSONS} 条上限")
    return lessons


def _read_safe_commands(node) -> list[str]:
    if node is None:
        return []
    if node.kind != "array":
        raise KnowledgeError("safe_commands 必须是字符串数组")
    result: list[str] = []
    for index, child in enumerate(node.elements()):
        if child.kind != "string":
            raise KnowledgeError(f"safe_commands[{index}] 必须是字符串")
        command = " ".join(child.value.strip().split())
        if not command or len(command) > 500:
            raise KnowledgeError(f"safe_commands[{index}] 为空或过长")
        if command not in result:
            result.append(command)
    return result


def _load_one(
    path: Path,
    display_path: str,
    *,
    source_label: str,
    trusted_content: bool,
    allow_safe_commands: bool,
) -> tuple[KnowledgeSnapshot, list[ScanIssue]]:
    snapshot = KnowledgeSnapshot()
    text, issue = _read_text(path, display_path)
    if issue is not None:
        return snapshot, [issue]
    if text is None:
        return snapshot, []

    try:
        root = parse_jsonc(text)
        if root.kind != "object":
            raise KnowledgeError("顶层必须是对象")
        version = root.child("version")
        if version is not None:
            if version.kind != "number" or version.value != 1:
                raise KnowledgeError("只支持 version: 1")

        snapshot.notes = _read_notes(
            root.child("notes"),
            source_label,
            trusted_content,
        )
        snapshot.lessons = _read_lessons(
            root.child("lessons"),
            source_label,
            trusted_content,
        )
        if allow_safe_commands:
            snapshot.personal_safe_commands = _read_safe_commands(
                root.child("safe_commands")
            )
        snapshot.files.append(display_path)
        return snapshot, []
    except JsoncError as exc:
        return snapshot, [
            ScanIssue(
                path=display_path,
                line=exc.line,
                message=f"知识库解析失败：{exc.message}",
                kind="knowledge",
            )
        ]
    except KnowledgeError as exc:
        return snapshot, [
            ScanIssue(
                path=display_path,
                message=f"知识库格式无效：{exc}",
                kind="knowledge",
            )
        ]


def load_knowledge(
    root: Path,
    *,
    include_user: bool,
    personal_path: Path | None = None,
) -> LoadedKnowledge:
    snapshot = KnowledgeSnapshot()
    issues: list[ScanIssue] = []

    project_path = root / KNOWLEDGE_RELATIVE_PATH
    project_display = KNOWLEDGE_RELATIVE_PATH.as_posix()
    project_snapshot, project_issues = _load_one(
        project_path,
        project_display,
        source_label="项目知识库",
        trusted_content=False,
        allow_safe_commands=False,
    )
    snapshot.files.extend(project_snapshot.files)
    snapshot.notes.extend(project_snapshot.notes)
    snapshot.lessons.extend(project_snapshot.lessons)
    issues.extend(project_issues)

    if include_user:
        if personal_path is None:
            try:
                personal_path = Path.home() / KNOWLEDGE_RELATIVE_PATH
            except (OSError, RuntimeError) as exc:
                issues.append(
                    ScanIssue(
                        path="~/" + KNOWLEDGE_RELATIVE_PATH.as_posix(),
                        message=f"无法确定个人知识库路径：{exc}",
                        kind="knowledge",
                    )
                )
                personal_path = None
        if personal_path is not None:
            personal_display = _display_personal(personal_path)
            personal_snapshot, personal_issues = _load_one(
                personal_path,
                personal_display,
                source_label="个人知识库",
                trusted_content=True,
                allow_safe_commands=True,
            )
            snapshot.files.extend(personal_snapshot.files)
            snapshot.notes.extend(personal_snapshot.notes)
            snapshot.lessons.extend(personal_snapshot.lessons)
            snapshot.personal_safe_commands.extend(
                personal_snapshot.personal_safe_commands
            )
            issues.extend(personal_issues)

    return LoadedKnowledge(snapshot=snapshot, issues=issues)
