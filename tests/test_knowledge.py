from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ["TPC_STATE_DIR"] = str(Path(__file__).resolve().parent / "fixtures" / "empty-state")

from termprecheck.engine import scan
from termprecheck.knowledge import load_knowledge

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class KnowledgeTests(unittest.TestCase):
    def test_project_knowledge_is_read_but_cannot_preclear(self) -> None:
        loaded = load_knowledge(
            FIXTURES / "project-safe",
            include_user=False,
        )
        self.assertEqual(
            loaded.snapshot.files,
            [".termprecheck/knowledge.json"],
        )
        self.assertEqual(loaded.snapshot.personal_safe_commands, [])
        self.assertEqual(loaded.snapshot.notes[0].key, "npm test")
        self.assertFalse(loaded.snapshot.notes[0].trusted)
        self.assertEqual(loaded.issues, [])

    def test_personal_knowledge_is_only_read_when_included(self) -> None:
        path = FIXTURES / "personal-kb" / "knowledge.json"
        excluded = load_knowledge(FIXTURES / "empty", include_user=False)
        self.assertEqual(excluded.snapshot.files, [])
        self.assertEqual(excluded.snapshot.personal_safe_commands, [])

        included = load_knowledge(
            FIXTURES / "empty",
            include_user=True,
            personal_path=path,
        )
        self.assertEqual(included.snapshot.personal_safe_commands, ["npm run lint", "rm -rf build"])
        self.assertEqual(included.snapshot.notes[0].source, "个人知识库")
        self.assertTrue(included.snapshot.notes[0].trusted)
        self.assertTrue(included.snapshot.lessons[0].trusted)
        self.assertEqual(included.issues, [])

    def test_demo_scan_includes_knowledge(self) -> None:
        report = scan(FIXTURES / "demo")
        self.assertEqual(report.knowledge.files, [".termprecheck/knowledge.json"])
        self.assertGreaterEqual(len(report.knowledge.notes), 1)
        self.assertGreaterEqual(len(report.knowledge.lessons), 1)

    def test_invalid_knowledge_marks_scan_incomplete(self) -> None:
        report = scan(FIXTURES / "invalid-kb")
        self.assertFalse(report.complete)
        self.assertEqual(report.exit_code, 2)
        self.assertEqual(report.issues[0].kind, "knowledge")
        self.assertIn("知识库格式无效", report.issues[0].message)


if __name__ == "__main__":
    unittest.main()
