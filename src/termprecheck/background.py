"""Silent background scanning and its local report files.

Background mode is opt-in. It writes only a background report (never agent
configuration) into the app data directory, so it can be scheduled or watched.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from . import __version__
from .app_paths import app_data_dir, default_background_report_path
from .engine import ScanTargetError, scan
from .models import ScanReport

__all__ = [
    "BackgroundEvent",
    "BackgroundMonitor",
    "app_data_dir",
    "default_background_report_path",
    "run_silent",
    "save_background_report",
    "write_error_report",
]


def _report_payload(report: ScanReport, source: str = "background") -> dict[str, Any]:
    payload = report.to_dict()
    payload["captured_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    payload["source"] = source
    return payload


def _write_json_atomic(target: Path, payload: dict[str, Any]) -> Path:
    target = target.expanduser().resolve(strict=False)
    target.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp name: a GUI background monitor and a Task Scheduler silent
    # scan may write the same report destination concurrently.
    temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with temporary.open("w", encoding="utf-8", newline="\n") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary, target)
    finally:
        try:
            if temporary.exists():
                temporary.unlink()
        except OSError:
            pass
    return target


def save_background_report(
    report: ScanReport,
    path: Path | None = None,
    *,
    source: str = "background",
) -> Path:
    return _write_json_atomic(
        path or default_background_report_path(),
        _report_payload(report, source),
    )


def write_error_report(
    message: str,
    path: Path | None = None,
    *,
    target: str | None = None,
    source: str = "silent",
) -> Path | None:
    """Best-effort persisted error for a windowless/scheduled scan.

    Windowed exes have no console. Callers and Task Scheduler can still inspect
    the exit code and this JSON file to learn why no scan report appeared.
    """

    payload: dict[str, Any] = {
        "schema_version": 1,
        "tool": "termprecheck",
        "tool_version": __version__,
        "source": source,
        "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "target": target,
        "error": message,
        "exit_code": 2,
    }
    try:
        return _write_json_atomic(path or default_background_report_path(), payload)
    except OSError:
        return None


@dataclass(slots=True, frozen=True)
class BackgroundEvent:
    report: ScanReport | None
    report_path: Path | None
    error: str | None
    finished_at: str


class BackgroundMonitor:
    """A tiny periodic scanner safe to run while a Tk main loop is active.

    Tk widgets are never touched from the worker thread. Results are delivered
    through ``events`` and consumed by the caller's main loop.
    """

    def __init__(
        self,
        target: str,
        *,
        include_user: bool,
        interval_seconds: int,
        report_path: Path | None = None,
    ) -> None:
        self.target = target
        self.include_user = include_user
        self.interval_seconds = max(10, int(interval_seconds))
        self.report_path = report_path or default_background_report_path()
        self.events: queue.Queue[BackgroundEvent] = queue.Queue()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run,
            name="tpc-background-monitor",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 2.0) -> None:
        self._stop.set()
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=timeout)
        self._thread = None

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def _run(self) -> None:
        while not self._stop.is_set():
            report = None
            saved_path = None
            error = None
            try:
                report = scan(self.target, include_user=self.include_user)
                try:
                    saved_path = save_background_report(report, self.report_path)
                except OSError as exc:
                    error = f"后台报告保存失败：{exc}"
            except ScanTargetError as exc:
                error = str(exc)
                write_error_report(
                    error,
                    self.report_path,
                    target=self.target,
                    source="background",
                )
            except Exception as exc:  # noqa: BLE001 - background must keep running
                error = f"后台扫描内部错误：{type(exc).__name__}"
                write_error_report(
                    error,
                    self.report_path,
                    target=self.target,
                    source="background",
                )
            self.events.put(
                BackgroundEvent(
                    report=report,
                    report_path=saved_path,
                    error=error,
                    finished_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                )
            )
            if self._stop.wait(self.interval_seconds):
                return


def run_silent(argv: list[str]) -> int:
    """One-shot, no-window scan used by the packaged exe and Task Scheduler."""

    target = "."
    include_user = False
    output: Path | None = None
    index = 0
    try:
        while index < len(argv):
            arg = argv[index]
            if arg == "--user":
                include_user = True
                index += 1
                continue
            if arg == "--path" and index + 1 < len(argv):
                target = argv[index + 1]
                index += 2
                continue
            if arg == "--output" and index + 1 < len(argv):
                output = Path(argv[index + 1])
                index += 2
                continue
            # A lone positional argument is the scan directory.
            if not arg.startswith("-") and target == ".":
                target = arg
                index += 1
                continue
            write_error_report(
                "静默检测参数无效。",
                output,
                target=target,
                source="silent",
            )
            return 2
    except Exception:  # noqa: BLE001 - never show a window in silent mode
        write_error_report(
            "静默检测参数解析失败。",
            output,
            target=target,
            source="silent",
        )
        return 2

    try:
        report = scan(target, include_user=include_user)
    except ScanTargetError as exc:
        write_error_report(str(exc), output, target=target, source="silent")
        return 2
    except Exception as exc:  # noqa: BLE001 - silent mode must never raise
        write_error_report(
            f"扫描过程中发生内部错误（{type(exc).__name__}）。",
            output,
            target=target,
            source="silent",
        )
        return 2
    try:
        save_background_report(report, output, source="silent")
    except OSError as exc:
        # The scan produced a result, but if the caller asked for a report and
        # it could not be written, the operation is incomplete.
        write_error_report(
            f"报告写入失败：{exc.strerror or exc}",
            None,
            target=target,
            source="silent",
        )
        return 2
    return report.exit_code
