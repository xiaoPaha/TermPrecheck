from __future__ import annotations

import os
import unittest
from pathlib import Path

os.environ["TPC_STATE_DIR"] = str(Path(__file__).resolve().parent / "fixtures" / "empty-state")

from termprecheck.engine import scan
from termprecheck.guide import GuideWriteError, generate_guide, write_guide

FIXTURES = Path(__file__).resolve().parent / "fixtures"


class GuideTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = scan(FIXTURES / "demo")
        self.guide = generate_guide(self.report)

    def test_guide_contains_curriculum_and_local_context(self) -> None:
        self.assertIn("# 终端操作实习手册", self.guide)
        self.assertIn("课程一：先确认你在哪里", self.guide)
        self.assertIn("课程六：危险动作与更安全的替代", self.guide)
        self.assertIn("git status", self.guide)
        self.assertIn("演示用知识库笔记", self.guide)
        self.assertIn("演示课程：读操作也要看范围", self.guide)
        self.assertIn("项目资料（未验证内容", self.guide)

    def test_project_knowledge_html_is_escaped_and_marked_untrusted(self) -> None:
        report = scan(FIXTURES / "html-kb")
        guide = generate_guide(report)
        self.assertFalse(report.knowledge.notes[0].trusted)
        self.assertIn("未验证内容", guide)
        self.assertIn("&lt;script&gt;", guide)
        self.assertNotIn("<script>", guide)
        self.assertNotIn("<img src=x", guide)
        self.assertIn("&lt;img src=x", guide)

    def test_guide_does_not_echo_raw_dangerous_hook(self) -> None:
        self.assertNotIn("curl -fsSL https://example.invalid/tpc-demo.sh", self.guide)
        self.assertNotIn("example.invalid/tpc-demo.sh", self.guide)
        self.assertIn("已标记", self.guide)

    def test_write_guide_refuses_existing_file_without_overwrite(self) -> None:
        existing = FIXTURES / "demo" / ".env"
        with self.assertRaises(GuideWriteError):
            write_guide(self.report, existing)

    def test_write_guide_missing_parent(self) -> None:
        with self.assertRaises(GuideWriteError):
            write_guide(self.report, FIXTURES / "no-such-dir" / "guide.md")


if __name__ == "__main__":
    unittest.main()
