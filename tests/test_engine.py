from __future__ import annotations

import io
import json
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

os.environ["TPC_STATE_DIR"] = str(Path(__file__).resolve().parent / "fixtures" / "empty-state")

from termprecheck.cli import main
from termprecheck.engine import ScanTargetError, scan
from termprecheck.report import render_json, render_text

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SECRET_JSON_TOKEN = "sk-proj-9xQ2mN7vK4pR8sT1uW6yA3cE5gJ0bH2d"
SECRET_DOTENV_TOKEN = "sk-proj-4rT8yU2iO7pA5sD9fG3hJ6kL1zX0cV7b"


class ScanTests(unittest.TestCase):
    def test_demo_findings_are_complete_and_exit_one(self) -> None:
        report = scan(FIXTURES / "demo")
        self.assertTrue(report.complete)
        self.assertEqual(report.exit_code, 1)
        self.assertEqual(len(report.files), 3)
        self.assertEqual(report.severity_counts()["critical"], 1)
        self.assertEqual(report.severity_counts()["high"], 4)
        rule_ids = {finding.rule_id for finding in report.findings}
        self.assertEqual(
            rule_ids,
            {
                "TPC-PERM-001",
                "TPC-MCP-001",
                "TPC-EXEC-001",
                "TPC-MCP-002",
                "TPC-ENV-001",
            },
        )
        self.assertEqual(report.findings[0].severity.value, "critical")
        for finding in report.findings:
            self.assertTrue(finding.location.path)
            self.assertTrue(finding.location.line)
            self.assertTrue(finding.what_it_does)
            self.assertTrue(finding.consequence)
            self.assertTrue(finding.recommendation)
        self.assertEqual(
            report.operation_counts(),
            {"precleared": 1, "learned": 0, "review": 1, "flagged": 1, "total": 3},
        )
        self.assertEqual(report.knowledge.files, [".termprecheck/knowledge.json"])

    def test_local_http_is_not_flagged(self) -> None:
        report = scan(FIXTURES / "local-http")
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.findings, [])

    def test_clean_configuration_does_not_flag(self) -> None:
        report = scan(FIXTURES / "clean")
        self.assertTrue(report.complete)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.exit_code, 0)
        self.assertEqual(report.operation_counts()["review"], 2)

    def test_safe_operations_are_precleared_without_findings(self) -> None:
        report = scan(FIXTURES / "safe-ops")
        self.assertTrue(report.complete)
        self.assertEqual(report.findings, [])
        self.assertEqual(report.operation_counts()["precleared"], 2)
        self.assertEqual(report.operation_counts()["review"], 1)
        self.assertEqual(report.operation_counts()["flagged"], 0)

    def test_broad_bash_allow_is_high(self) -> None:
        report = scan(FIXTURES / "broad-bash")
        self.assertEqual(report.exit_code, 1)
        self.assertEqual([finding.rule_id for finding in report.findings], ["TPC-PERM-002"])
        self.assertEqual(report.findings[0].severity.value, "high")

    def test_lowercase_bash_is_not_the_same_tool(self) -> None:
        # "bash" is intentionally included in the clean fixture's allow list;
        # Claude Code tool names are case-sensitive, so this must not flag.
        report = scan(FIXTURES / "clean")
        self.assertEqual(report.findings, [])

    def test_powershell_download_pipe_is_detected(self) -> None:
        report = scan(FIXTURES / "powershell-hook")
        self.assertEqual(report.exit_code, 1)
        self.assertEqual([finding.rule_id for finding in report.findings], ["TPC-EXEC-001"])

    def test_literal_secret_is_redacted_and_high_in_json(self) -> None:
        report = scan(FIXTURES / "secret-json")
        self.assertEqual(report.exit_code, 1)
        finding = next(item for item in report.findings if item.rule_id == "TPC-SECRET-001")
        self.assertEqual(finding.severity.value, "high")
        serialized = render_json(report)
        terminal = render_text(report, color=False)
        self.assertNotIn(SECRET_JSON_TOKEN, serialized)
        self.assertNotIn(SECRET_JSON_TOKEN, terminal)
        self.assertIn("TPC-SECRET-001", serialized)
        self.assertIn("原值", terminal)

    def test_dotenv_secret_is_medium_and_does_not_fail_build(self) -> None:
        report = scan(FIXTURES / "secret-dotenv")
        self.assertEqual(report.exit_code, 0)
        finding = next(item for item in report.findings if item.rule_id == "TPC-SECRET-001")
        self.assertEqual(finding.severity.value, "medium")
        self.assertNotIn(SECRET_DOTENV_TOKEN, render_json(report))

    def test_placeholder_and_env_reference_are_not_secrets(self) -> None:
        report = scan(FIXTURES / "placeholder-env")
        self.assertEqual(report.findings, [])

    def test_malformed_config_marks_incomplete(self) -> None:
        report = scan(FIXTURES / "malformed")
        self.assertFalse(report.complete)
        self.assertEqual(report.exit_code, 2)
        self.assertEqual(len(report.issues), 1)
        self.assertEqual(report.issues[0].kind, "parse")
        self.assertEqual(report.issues[0].line, 2)

    def test_incomplete_wins_over_findings(self) -> None:
        report = scan(FIXTURES / "incomplete-with-findings")
        self.assertEqual(report.exit_code, 2)
        self.assertTrue(any(item.rule_id == "TPC-PERM-001" for item in report.findings))
        self.assertFalse(report.complete)

    def test_top_level_array_marks_incomplete(self) -> None:
        report = scan(FIXTURES / "top-level-array")
        self.assertEqual(report.exit_code, 2)
        self.assertFalse(report.complete)
        self.assertEqual(report.issues[0].kind, "schema")

    def test_duplicate_json_key_marks_incomplete(self) -> None:
        report = scan(FIXTURES / "duplicate-key")
        self.assertEqual(report.exit_code, 2)
        self.assertFalse(report.complete)
        self.assertEqual(report.issues[0].kind, "parse")
        self.assertIn("重复键", report.issues[0].message)

    def test_dotenv_parse_issue_marks_incomplete(self) -> None:
        report = scan(FIXTURES / "broken-dotenv")
        self.assertEqual(report.exit_code, 2)
        self.assertEqual(report.issues[0].line, 2)

    def test_empty_directory_is_a_complete_zero_file_scan(self) -> None:
        report = scan(FIXTURES / "empty")
        self.assertTrue(report.complete)
        self.assertEqual(report.files, [])
        self.assertEqual(report.findings, [])
        self.assertEqual(report.exit_code, 0)
        text = render_text(report, color=False)
        self.assertIn("0 个受支持配置", text)
        self.assertIn("未找到可扫描的配置", text)

    def test_invalid_target_raises(self) -> None:
        with self.assertRaises(ScanTargetError):
            scan(FIXTURES / "does-not-exist")

    def test_scan_does_not_modify_files(self) -> None:
        root = FIXTURES / "demo"
        before = {
            path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob("*")
            if path.is_file()
        }
        scan(root)
        after = {
            path.relative_to(root).as_posix(): (path.read_bytes(), path.stat().st_mtime_ns)
            for path in root.rglob("*")
            if path.is_file()
        }
        self.assertEqual(before, after)

    def test_scan_does_not_open_network_sockets(self) -> None:
        with patch("socket.socket", side_effect=AssertionError("network access attempted")):
            report = scan(FIXTURES / "demo")
        self.assertGreater(len(report.findings), 0)

    def test_cli_json_and_exit_code(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["scan", str(FIXTURES / "demo"), "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(stdout.getvalue())
        self.assertEqual(payload["exit_code"], 1)
        self.assertEqual(payload["tool"], "termprecheck")
        self.assertEqual(payload["schema_version"], 1)
        self.assertIn("findings", payload)
        self.assertEqual(stderr.getvalue(), "")

    def test_cli_invalid_target_exit_two(self) -> None:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["scan", str(FIXTURES / "missing"), "--json"])
        self.assertEqual(code, 2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("不存在", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
