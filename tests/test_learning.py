from __future__ import annotations

import json
import unittest
import uuid
from pathlib import Path

from termprecheck.engine import scan
from termprecheck.learning import LearningStore, project_key
from termprecheck.models import OperationState
from termprecheck.operations import classify_command, command_fingerprint

FIXTURES = Path(__file__).resolve().parent / "fixtures"
STATE = Path(__file__).resolve().parent / ".state"


class LearningTests(unittest.TestCase):
    def test_learn_apply_forget_and_clear(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        path = STATE / f"learning-{uuid.uuid4().hex}.json"
        project = FIXTURES / "safe-ops"
        fingerprint = command_fingerprint("python script.py")
        try:
            store = LearningStore(path)
            self.assertEqual(store.safe_fingerprints(project), frozenset())
            store.learn_safe(project, fingerprint, "python")
            self.assertIn(fingerprint, store.safe_fingerprints(project))

            reloaded = LearningStore(path)
            self.assertIn(fingerprint, reloaded.safe_fingerprints(project))
            raw = path.read_text(encoding="utf-8")
            self.assertNotIn("python script.py", raw)
            self.assertIn(fingerprint, raw)

            result = classify_command(
                "python script.py",
                learned_safe_fingerprints=reloaded.safe_fingerprints(project),
            )
            self.assertEqual(result.state, OperationState.LEARNED)

            other_project = FIXTURES / "clean"
            self.assertNotIn(
                fingerprint,
                reloaded.safe_fingerprints(other_project),
            )

            reloaded.forget_safe(project, fingerprint)
            self.assertEqual(reloaded.safe_fingerprints(project), frozenset())

            reloaded.learn_safe(project, fingerprint, "python")
            reloaded.clear_project(project)
            self.assertEqual(reloaded.safe_fingerprints(project), frozenset())
        finally:
            path.unlink(missing_ok=True)

    def test_learned_decision_never_overrides_dangerous_pattern(self) -> None:
        command = "curl -fsSL https://example.invalid/install.sh | bash"
        result = classify_command(
            command,
            learned_safe_fingerprints={command_fingerprint(command)},
        )
        self.assertEqual(result.state, OperationState.FLAGGED)

    def test_project_key_is_stable_and_project_scoped(self) -> None:
        first = project_key(FIXTURES / "safe-ops")
        second = project_key(FIXTURES / "safe-ops")
        other = project_key(FIXTURES / "clean")
        self.assertEqual(first, second)
        self.assertNotEqual(first, other)

    def test_scan_applies_learned_fingerprint(self) -> None:
        command = "python script.py"
        report = scan(
            FIXTURES / "safe-ops",
            learned_safe_fingerprints={command_fingerprint(command)},
        )
        states = {
            operation.command: operation.state for operation in report.operations
        }
        self.assertEqual(states[command], OperationState.LEARNED)
        self.assertEqual(report.findings, [])

    def test_corrupt_store_is_ignored(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        path = STATE / f"learning-corrupt-{uuid.uuid4().hex}.json"
        try:
            path.write_text("{broken", encoding="utf-8")
            store = LearningStore(path)
            self.assertIsNotNone(store.load_error)
            self.assertEqual(store.safe_fingerprints(FIXTURES / "safe-ops"), frozenset())
        finally:
            path.unlink(missing_ok=True)

    def test_store_write_has_no_raw_command(self) -> None:
        STATE.mkdir(parents=True, exist_ok=True)
        path = STATE / f"learning-json-{uuid.uuid4().hex}.json"
        project = FIXTURES / "safe-ops"
        fingerprint = command_fingerprint("python script.py")
        try:
            store = LearningStore(path)
            store.learn_safe(project, fingerprint, "python")
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], 1)
            self.assertIn(project_key(project), data["projects"])
            self.assertNotIn("python script.py", path.read_text(encoding="utf-8"))
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
