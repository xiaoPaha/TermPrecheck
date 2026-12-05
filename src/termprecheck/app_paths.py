"""Local mutable application state locations.

Only explicit background/learning/export features write here; scanned agent
configuration is never modified. ``TPC_STATE_DIR`` is a test-only override so
the test suite never reads or writes a real user's learning state.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIR_NAME = "TermPrecheck"


def app_data_dir() -> Path:
    override = os.environ.get("TPC_STATE_DIR")
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        # This is a portable single-file app. Keeping its small state next to
        # the exe avoids depending on AppData writability and keeps the
        # scheduled-task command/report paths self-contained.
        return Path(sys.executable).resolve().parent / ".termprecheck"
    if sys.platform.startswith("win"):
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / APP_DIR_NAME
        return Path.home() / "AppData" / "Local" / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    base = os.environ.get("XDG_STATE_HOME")
    return (Path(base) if base else Path.home() / ".local" / "state") / APP_DIR_NAME


def default_background_report_path() -> Path:
    return app_data_dir() / "last-background-report.json"


def default_learning_path() -> Path:
    return app_data_dir() / "learning.json"
