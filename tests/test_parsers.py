from __future__ import annotations

import unittest

from termprecheck.parsers.dotenv import parse_dotenv
from termprecheck.parsers.jsonc import JsoncError, make_pointer, parse_jsonc


class JsoncParserTests(unittest.TestCase):
    def test_comments_trailing_commas_and_source_lines(self) -> None:
        root = parse_jsonc(
            """{
  // a line comment
  "permissions": {
    "defaultMode": "bypassPermissions",
  },
  /* block
     comment */
  "enabled": true,
}
"""
        )
        permissions = root.child("permissions")
        self.assertIsNotNone(permissions)
        mode = permissions.child("defaultMode")
        self.assertIsNotNone(mode)
        self.assertEqual(mode.value, "bypassPermissions")
        self.assertEqual(mode.line, 4)
        self.assertEqual(mode.column, 20)

    def test_json_pointer_escaping(self) -> None:
        self.assertEqual(make_pointer(("a/b", "c~d")), "/a~1b/c~0d")
        self.assertEqual(make_pointer(()), "/")

    def test_parse_error_reports_line(self) -> None:
        with self.assertRaises(JsoncError) as context:
            parse_jsonc('{\n  "a": 1,\n  "b":\n}')
        self.assertEqual(context.exception.line, 4)

    def test_non_object_root_is_valid_json(self) -> None:
        root = parse_jsonc("[true, null, 1]")
        self.assertEqual(root.kind, "array")
        self.assertEqual(len(root.elements()), 3)

    def test_escaped_strings(self) -> None:
        root = parse_jsonc(r'{"message": "quote: \" and slash: \\"}')
        self.assertEqual(root.child("message").value, 'quote: " and slash: \\')

    def test_duplicate_object_keys_are_rejected(self) -> None:
        with self.assertRaises(JsoncError) as context:
            parse_jsonc('{"permissions": {}, "permissions": {"allow": ["Bash"]}}')
        self.assertEqual(context.exception.line, 1)
        self.assertIn("重复键", context.exception.message)

    def test_duplicate_nested_key_is_rejected(self) -> None:
        with self.assertRaises(JsoncError) as context:
            parse_jsonc(
                '{\n  "permissions": {\n'
                '    "defaultMode": "default",\n'
                '    "defaultMode": "bypassPermissions"\n'
                "  }\n}"
            )
        self.assertEqual(context.exception.line, 4)


class DotenvParserTests(unittest.TestCase):
    def test_quotes_comments_and_export(self) -> None:
        doc = parse_dotenv(
            """# comment
export KEY="hello world" # trailing
PLAIN=abc # tail
QUOTED='a # b'
EMPTY=
BAD LINE
"""
        )
        values = {entry.key: entry.value for entry in doc.entries}
        self.assertEqual(values["KEY"], "hello world")
        self.assertEqual(values["PLAIN"], "abc")
        self.assertEqual(values["QUOTED"], "a # b")
        self.assertEqual(values["EMPTY"], "")
        self.assertEqual(len(doc.issues), 1)
        self.assertEqual(doc.issues[0].line, 6)

    def test_does_not_expand_variables(self) -> None:
        doc = parse_dotenv("TOKEN=${OPENAI_API_KEY}\n")
        self.assertEqual(doc.entries[0].value, "${OPENAI_API_KEY}")
        self.assertEqual(doc.issues, [])

    def test_multiline_quote_is_an_issue_not_guessed(self) -> None:
        doc = parse_dotenv('VALUE="first\nsecond"\n')
        self.assertEqual(doc.entries, [])
        self.assertGreaterEqual(len(doc.issues), 1)


if __name__ == "__main__":
    unittest.main()
