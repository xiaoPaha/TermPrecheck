"""Small project-scoped learning store.

Learning is intentionally narrow: it only remembers explicit human approvals
for exact command fingerprints. It cannot override dangerous-command detection
and cannot grant anything beyond TPC's "preclear" presentation. No raw command
or argument text is stored.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import threading
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .app_paths import default_learning_path

SCHEMA_VERSION = 1
MAX_STORE_BYTES = 2 * 1024 * 1024
MAX_SAFE_PER_PROJECT = 500
_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")
_CLEAN_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


class LearningError(ValueError):
    pass


def project_key(project_root: str | Path) -> str:
    canonical = os.path.normcase(os.path.abspath(str(Path(project_root).resolve())))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _clean_label(label: str) -> str:
    text = _CLEAN_RE.sub(" ", str(label)).strip()
    return (text or "未命名命令")[:180]


class LearningStore:
    """A local, project-scoped ledger of explicit safe-command decisions."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path).expanduser() if path else default_learning_path()
        self._lock = threading.RLock()
        self.load_error: str | None = None
        self._data: dict[str, Any] = self._empty_data()
        self._load()

    @staticmethod
    def _empty_data() -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "projects": {}}

    def _load(self) -> None:
        with self._lock:
            try:
                if not self.path.exists():
                    self._data = self._empty_data()
                    return
                if self.path.stat().st_size > MAX_STORE_BYTES:
                    self.load_error = "learning.json 超过大小上限，已忽略。"
                    return
                raw = self.path.read_text(encoding="utf-8")
                data = json.loads(raw)
                if (
                    not isinstance(data, dict)
                    or data.get("schema_version") != SCHEMA_VERSION
                    or not isinstance(data.get("projects"), dict)
                ):
                    self.load_error = "learning.json 格式无效，已忽略。"
                    return
                self._data = data
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                self.load_error = f"learning.json 无法读取或解析，已忽略（{type(exc).__name__}）。"
                self._data = self._empty_data()

    def _project(self, root: str | Path, *, create: bool = False) -> dict[str, Any] | None:
        key = project_key(root)
        projects = self._data["projects"]
        entry = projects.get(key)
        if entry is None and create:
            entry = {
                "label": Path(root).name or str(root),
                "safe": {},
            }
            projects[key] = entry
        return entry if isinstance(entry, dict) else None

    def safe_fingerprints(self, project_root: str | Path) -> frozenset[str]:
        with self._lock:
            entry = self._project(project_root)
            if entry is None:
                return frozenset()
            safe = entry.get("safe")
            if not isinstance(safe, dict):
                return frozenset()
            return frozenset(
                fingerprint
                for fingerprint in safe
                if isinstance(fingerprint, str) and _FINGERPRINT_RE.fullmatch(fingerprint)
            )

    def has_safe(self, project_root: str | Path) -> bool:
        return bool(self.safe_fingerprints(project_root))

    def learned_count(self, project_root: str | Path) -> int:
        return len(self.safe_fingerprints(project_root))

    def _write(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex}.tmp")
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                json.dump(self._data, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            os.replace(temporary, self.path)
        finally:
            try:
                if temporary.exists():
                    temporary.unlink()
            except OSError:
                pass

    def learn_safe(
        self,
        project_root: str | Path,
        fingerprint: str,
        label: str,
    ) -> None:
        if not _FINGERPRINT_RE.fullmatch(fingerprint):
            raise LearningError("命令指纹格式无效，未写入学习记录。")
        with self._lock:
            entry = self._project(project_root, create=True)
            assert entry is not None
            safe = entry.setdefault("safe", {})
            if not isinstance(safe, dict):
                raise LearningError("学习记录结构损坏，未写入。")
            if fingerprint not in safe and len(safe) >= MAX_SAFE_PER_PROJECT:
                raise LearningError("本项目学习记录已达上限，请先清除旧记录。")
            safe[fingerprint] = {
                "label": _clean_label(label),
                "learned_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            self._write()

    def forget_safe(self, project_root: str | Path, fingerprint: str) -> None:
        with self._lock:
            entry = self._project(project_root)
            if entry is None:
                return
            safe = entry.get("safe")
            if isinstance(safe, dict):
                safe.pop(fingerprint, None)
            self._write()

    def clear_project(self, project_root: str | Path) -> None:
        with self._lock:
            key = project_key(project_root)
            self._data["projects"].pop(key, None)
            self._write()
