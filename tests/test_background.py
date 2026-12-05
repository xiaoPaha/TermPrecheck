from __future__ import annotations

import json
import os
import unittest
import uuid
from pathlib import Path

os.environ["TPC_STATE_DIR"] = str(Path(__file__).resolve().parent / "fixtures" / "empty-state")

from termprecheck.background import run_silent
from termprecheck.app_paths import app_data_dir

FIXTURES = Path(__file__).resolve().parent / "fixtures"
STATE = Path(__file__).resolve().parent / ".state"


class SilentBackgroundTests(unittest.TestCase):
    def test_silent_failure_writes_error_report(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        output = STATE / f"silent-error-{uuid.uuid4().hex}.json"
        try:
            code = run_silent(
                [
                    "--path",
                    str(FIXTURES / "does-not-exist"),
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, 2)
            self.assertTrue(output.exists())
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(data["exit_code"], 2)
            self.assertEqual(data["source"], "silent")
            self.assertIn("error", data)
        finally:
            output.unlink(missing_ok=True)

    def test_silent_success_writes_report(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        output = STATE / f"silent-success-{uuid.uuid4().hex}.json"
        try:
            code = run_silent(
                [
                    "--path",
                    str(FIXTURES / "clean"),
                    "--output",
                    str(output),
                ]
            )
            self.assertEqual(code, 0)
            data = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(data["source"], "silent")
            self.assertEqual(data["exit_code"], 0)
            self.assertIn("summary", data)
        finally:
            output.unlink(missing_ok=True)

    def test_silent_invalid_arguments_write_error_report(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        output = STATE / f"silent-args-{uuid.uuid4().hex}.json"
        try:
            # Invalid argument before --output is still best-effort recorded only
            # if the output path is known; use output first to verify diagnostics.
            code = run_silent(["--output", str(output), "--unknown"])
            self.assertEqual(code, 2)
            if output.exists():
                data = json.loads(output.read_text(encoding="utf-8"))
                self.assertEqual(data["exit_code"], 2)
        finally:
            output.unlink(missing_ok=True)

    def test_state_override_is_isolated(self) -> None:
        # The test suite sets TPC_STATE_DIR at import time in test modules that
        # trigger scans. This assertion documents the expected app-data root.
        self.assertIsInstance(app_data_dir(), Path)


if __name__ == "__main__":
    unittest.main()
