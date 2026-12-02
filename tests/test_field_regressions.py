"""Regressions identified by comparing real CLI outcomes with isolated product variants."""

import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skill_trials.checks import Invalid, grade
from skill_trials.export import asset, export_bundle
from skill_trials.hooks import run_hook
from skill_trials.runtime import ToolReply
from skill_trials.trials import compare, run


# The first call fails at the JSON-RPC layer. The second returns one ordinary
# structured result on the same connection to exercise default receipt redaction.
RECEIPT_SERVER = """
import json, sys
for line in sys.stdin:
    request = json.loads(line)
    if "id" not in request:
        continue
    method = request["method"]
    params = request["params"]
    response = {"jsonrpc": "2.0", "id": request["id"]}
    if method == "initialize":
        response["result"] = {"protocolVersion": params["protocolVersion"], "capabilities": {"tools": {}},
                              "serverInfo": {"name": "field-check", "version": "1"}}
    elif method == "tools/list":
        response["result"] = {"tools": [{"name": "read", "inputSchema": {"type": "object"}}]}
    elif params["arguments"].get("reject"):
        response["error"] = {"code": -32603, "message": "fixture error"}
    else:
        response["result"] = {"content": [], "structuredContent": {"value": "synthetic-actual-marker"}}
    print(json.dumps(response), flush=True)
"""


class FieldRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        plan = {
            "version": 1,
            "cases": [
                {
                    "id": "wrong-code",
                    "tool": "read",
                    "arguments": {"reject": True},
                    "expect": {"rpc_error": -32602},
                },
                {
                    "id": "private",
                    "tool": "read",
                    "arguments": {},
                    "expect": {
                        "is_error": False,
                        "checks": [
                            {"pointer": "/value", "equals": "synthetic-expected-marker"}
                        ],
                    },
                },
            ],
        }
        # One stdio server supplies both observed outcomes.
        with TemporaryDirectory() as cwd:
            cls.receipt = asyncio.run(
                run(
                    plan,
                    "0" * 64,
                    [sys.executable, "-I", "-c", RECEIPT_SERVER],
                    cwd=Path(cwd),
                )
            )

    def test_pointer_escape_decodes_literal_tilde_one_once(self):
        reply = ToolReply(
            False, "structured", (), {"~1": "literal tilde-one", "/": "slash"}
        )
        spec = {
            "is_error": False,
            "checks": [{"pointer": "/~01", "equals": "literal tilde-one"}],
        }
        self.assertEqual(grade(spec, reply), [])

    def test_leading_zero_is_invalid_for_two_digit_array_lengths(self):
        reply = ToolReply(False, "structured", (), {"items": list(range(12))})
        spec = {"is_error": False, "checks": [{"pointer": "/items/01", "equals": 1}]}
        self.assertEqual(grade(spec, reply), [{"code": "missing_pointer", "check": 1}])

    def test_other_supported_rpc_error_does_not_meet_expectation(self):
        row = self.receipt["cases"][0]
        self.assertEqual(row["rpc_error"], -32603)
        self.assertEqual(row["status"], "fail")
        self.assertEqual(row["problems"], [{"code": "unexpected_rpc_error"}])

    def test_default_failure_receipt_excludes_both_value_markers(self):
        row = self.receipt["cases"][1]
        self.assertEqual(row["status"], "fail")
        self.assertEqual(row["problems"][0]["code"], "value_mismatch")
        self.assertFalse(self.receipt["includes_failure_values"])
        serialized = json.dumps(self.receipt)
        self.assertNotIn("synthetic-expected-marker", serialized)
        self.assertNotIn("synthetic-actual-marker", serialized)

    def test_existing_empty_export_directory_is_preserved(self):
        with TemporaryDirectory() as empty:
            destination = Path(empty)
            with self.assertRaises(Invalid):
                export_bundle(destination)
            self.assertEqual(list(destination.iterdir()), [])

    def test_incomplete_source_export_identifies_the_missing_asset(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "checkout"
            source.mkdir()
            (source / "pyproject.toml").touch()
            (source / "README.md").write_text("local draft")
            module = source / "src/skill_trials/export.py"
            destination = Path(tmp) / "marketplace"
            with patch("skill_trials.export.__file__", str(module)):
                with self.assertRaisesRegex(Invalid, r"README\.ko\.md"):
                    export_bundle(destination)
            self.assertFalse(destination.exists())

    def test_shipped_count_example_detects_both_under_and_overcounting(self):
        plan = json.loads(asset("examples/plan.json"))
        case = next(row for row in plan["cases"] if row["id"] == "count-checks")
        value = {"cases": 1, "tools": ["count_records"], "expected_errors": 0}
        for count in (0, 1, 2):
            with self.subTest(count=count):
                reply = ToolReply(False, "structured", (), {**value, "value_checks": count})
                problems = grade(case["expect"], reply)
                self.assertEqual(
                    [problem["code"] for problem in problems],
                    [] if count == 1 else ["value_mismatch"],
                )

    def test_expected_nonzero_exit_still_needs_a_hook_observation(self):
        plan = {
            "version": 1,
            "files": {},
            "events": [
                {
                    "id": "stop",
                    "input": {},
                    "expect": {"exit": 7, "checks": [], "files": {}},
                }
            ],
        }
        with self.assertRaises(Invalid):
            run_hook(plan, [sys.executable, "-I", "-c", "raise SystemExit(7)"])

    def test_comparison_keeps_skipped_id_after_start_failure(self):
        spec = {"is_error": False, "checks": [{"pointer": "", "equals": "ready"}]}
        plan = {
            "version": 1,
            "cases": [
                {"id": "unexecuted", "tool": "read", "arguments": {}, "expect": spec}
            ],
        }
        with TemporaryDirectory() as cwd:
            receipt = asyncio.run(
                run(plan, "1" * 64, [str(Path(cwd) / "missing-server")], cwd=Path(cwd))
            )
        self.assertEqual(receipt["cases"][0]["status"], "skipped")
        self.assertEqual(compare(receipt, receipt)["still_unverified"], ["unexecuted"])
