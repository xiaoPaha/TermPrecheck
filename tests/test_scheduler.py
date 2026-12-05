from __future__ import annotations

import os
import subprocess
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

os.environ["TPC_STATE_DIR"] = str(Path(__file__).resolve().parent / ".state" / "scheduler-state")

from termprecheck.scheduler import (
    SchedulerError,
    build_runner_script,
    build_task_command,
    query_background_task,
    register_background_task,
    remove_background_task,
    task_name_for_project,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures"
STATE = Path(__file__).resolve().parent / ".state"


class SchedulerTests(unittest.TestCase):
    def test_runner_script_sets_temp_and_quotes_target(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        fake_exe = STATE / f"fake-{uuid.uuid4().hex}.exe"
        spaced_target = STATE / "target with spaces"
        spaced_target.mkdir(exist_ok=True)
        try:
            fake_exe.write_bytes(b"not a real exe")
            script = build_runner_script(
                fake_exe,
                spaced_target,
                include_user=True,
                temp_dir=STATE / "runtime-temp",
            )
            self.assertIn("Scripting.FileSystemObject", script)
            self.assertIn("env(\"TEMP\")", script)
            self.assertIn("Chr(34)", script)
            self.assertIn(str(fake_exe.resolve()), script)
            self.assertIn(str(spaced_target.resolve()), script)
            self.assertIn("--silent", script)
            self.assertIn("--path", script)
            self.assertIn("--user", script)
            self.assertIn("shell.Run command, 0, False", script)
        finally:
            fake_exe.unlink(missing_ok=True)
            try:
                spaced_target.rmdir()
            except OSError:
                pass

    def test_task_command_invokes_hidden_wscript(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        runner = STATE / "background-test.vbs"
        try:
            runner.write_text("' test", encoding="utf-16")
            command = build_task_command(runner)
            self.assertIn("wscript.exe", command)
            self.assertIn("//B", command)
            self.assertIn("//Nologo", command)
            self.assertIn(str(runner.resolve()), command)
            self.assertNotIn('"', command)
        finally:
            runner.unlink(missing_ok=True)

    def test_task_name_is_project_scoped(self) -> None:
        first = task_name_for_project(FIXTURES / "clean")
        second = task_name_for_project(FIXTURES / "clean")
        other = task_name_for_project(FIXTURES / "demo")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)
        self.assertTrue(first.startswith("TermPrecheck Background "))

    def test_register_rejects_invalid_interval(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        fake_exe = STATE / f"fake-{uuid.uuid4().hex}.exe"
        try:
            fake_exe.write_bytes(b"not a real exe")
            with self.assertRaises(SchedulerError):
                register_background_task(
                    fake_exe,
                    FIXTURES / "clean",
                    include_user=False,
                    interval_minutes=1,
                )
        finally:
            fake_exe.unlink(missing_ok=True)

    @patch("termprecheck.scheduler._run_schtasks")
    def test_register_writes_launcher_and_uses_fixed_arguments(self, run) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        fake_exe = STATE / f"fake-{uuid.uuid4().hex}.exe"
        try:
            fake_exe.write_bytes(b"not a real exe")
            run.return_value = subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout="SUCCESS",
                stderr="",
            )
            result = register_background_task(
                fake_exe,
                FIXTURES / "clean",
                include_user=False,
                interval_minutes=15,
            )
            self.assertTrue(result.ok)
            called = run.call_args.args[0]
            self.assertIn("/Create", called)
            self.assertIn("/SC", called)
            self.assertIn("MINUTE", called)
            self.assertIn("15", called)
            self.assertIn("/IT", called)
            self.assertIn("/F", called)
            self.assertNotIn("/XML", called)
            self.assertNotIn("/RU", called)
            transaction = called[called.index("/TR") + 1]
            self.assertIn("wscript.exe", transaction)
            self.assertIn(".vbs", transaction)
            runner = Path(transaction.split()[-1])
            self.assertTrue(runner.exists())
            self.assertIn("Chr(34)", runner.read_text(encoding="utf-16"))
        finally:
            fake_exe.unlink(missing_ok=True)
            for runner in STATE.glob("background-*.vbs"):
                runner.unlink(missing_ok=True)

    @patch("termprecheck.scheduler._run_schtasks")
    def test_remove_and_query(self, run) -> None:
        run.return_value = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout="TaskName: TermPrecheck Background test",
            stderr="",
        )
        queried = query_background_task(FIXTURES / "clean")
        self.assertTrue(queried.ok)
        removed = remove_background_task(FIXTURES / "clean")
        self.assertTrue(removed.ok)
        self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
