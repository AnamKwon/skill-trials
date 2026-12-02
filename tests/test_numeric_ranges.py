import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator

from skill_trials.checks import Invalid, check_plan, value_problems
from skill_trials.cli import main
from skill_trials.server import make_server


def interval(pointer, **bounds):
    return {"pointer": pointer, "range": bounds}


def trial(checks):
    return {
        "version": 1,
        "cases": [
            {
                "id": "check-output",
                "tool": "measure",
                "arguments": {},
                "expect": {"is_error": False, "checks": checks},
            }
        ],
    }


def hook(checks):
    return {
        "version": 1,
        "files": {},
        "events": [
            {
                "id": "check-output",
                "input": {},
                "expect": {"exit": 0, "checks": checks, "files": {}},
            }
        ],
    }


MEASURE_SERVER = """
from mcp.server import MCPServer
server = MCPServer("range-test")
@server.tool()
def measure() -> dict[str, object]:
    return {"iou": 0.95, "limit": 1, "huge": 10**500 + 1, "secret": "synthetic-private-value"}
server.run(transport="stdio")
"""


class NumericRanges(unittest.TestCase):
    def inspect_check(self, clause):
        trial_plan = trial([clause])
        resources = list(
            asyncio.run(
                make_server().read_resource("skill-trials://formats/trial-plan-v1")
            )
        )
        return trial_plan, Draft202012Validator(json.loads(resources[0].content))

    def test_resource_and_runtime_agree_on_shapes(self):
        base, validator = self.inspect_check(interval("/x", min=0))
        Draft202012Validator.check_schema(validator.schema)
        valid = [
            interval("", min=0),
            interval("/x", max=-1),
            interval("/0", min=1, max=1),
            {"pointer": "", "equals": None},
        ]
        for clause in valid:
            with self.subTest(clause=clause):
                plan = trial([clause])
                validator.validate(plan)
                self.assertIs(check_plan(plan), plan)
        for clause in [
            interval("/x"),
            interval("/x", min=False),
            interval("/x", max="1"),
            interval("/x", max=None),
            interval("/x", minimum=0),
            {"range": {"min": 0}},
            {"pointer": "/x", "range": 7},
            {"pointer": "/x", "range": {"max": 1}, "equals": 0},
        ]:
            with self.subTest(clause=clause):
                plan = trial([clause])
                self.assertFalse(validator.is_valid(plan))
                with self.assertRaises(Invalid):
                    check_plan(plan)
        # JSON Schema cannot compare two sibling values; runtime enforces the bound order.
        base["cases"][0]["expect"]["checks"] = [interval("/x", min=2, max=1)]
        self.assertTrue(validator.is_valid(base))
        with self.assertRaisesRegex(Invalid, "min cannot exceed max"):
            check_plan(base)

    def test_numeric_types_unbounded_integer_and_nonfinite_inputs(self):
        huge = 10**500
        value = {"v": huge}
        self.assertEqual(
            value_problems([interval("/v", min=huge, max=huge)], value), []
        )
        self.assertEqual(
            value_problems([interval("/v", min=huge + 1)], value),
            [{"code": "out_of_range", "check": 1}],
        )
        for bad in (
            True,
            False,
            None,
            "1",
            float("nan"),
            float("inf"),
            -float("inf"),
            {},
        ):
            with self.subTest(value=repr(bad)):
                with self.assertRaises(Invalid):
                    check_plan(trial([interval("", min=bad)]))
                self.assertEqual(
                    value_problems([interval("", min=0)], bad),
                    [{"code": "expected_number", "check": 1}],
                )

    def cli(self, args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(args)
        return code, json.loads(out.getvalue() or err.getvalue())

    def test_actual_mcp_and_hook_use_the_same_inclusive_checks_and_private_failures(
        self,
    ):
        success = [
            interval("/iou", min=0.95, max=1),
            interval("/limit", max=1),
            interval("/iou", min=0.95),
            interval("/huge", min=10**500 + 1, max=10**500 + 1),
            {"pointer": "/limit", "equals": 1},
        ]
        failed = [
            interval("/missing", min=0),
            interval("/secret", max=1),
            interval("/iou", min=0.99),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "plan.json"
            for mode, maker, cmd, label in [
                ("run", trial, [sys.executable, "-B", "-c", MEASURE_SERVER], "cases"),
                (
                    "hook",
                    hook,
                    [
                        sys.executable,
                        "-I",
                        "-c",
                        'import json;print(json.dumps({"iou":0.95,"limit":1,"huge":10**500+1,"secret":"synthetic-private-value"}))',
                    ],
                    "events",
                ),
            ]:
                with self.subTest(mode=mode):
                    args = [mode, str(p)]
                    p.write_text(json.dumps(maker(success)))
                    code, receipt = self.cli([*args, "--", *cmd])
                    self.assertEqual((code, receipt["status"]), (0, "pass"))
                    p.write_text(json.dumps(maker(failed)))
                    code, private = self.cli([*args, "--", *cmd])
                    self.assertEqual(code, 1)
                    issues = private[label][0]["problems"]
                    self.assertEqual(
                        issues,
                        [
                            {"code": "missing_pointer", "check": 1},
                            {"code": "expected_number", "check": 2},
                            {"code": "out_of_range", "check": 3},
                        ],
                    )
                    for marker in ("/secret", "synthetic-private-value"):
                        self.assertNotIn(marker, json.dumps(private))
                    code, explained = self.cli([*args, "--explain", "--", *cmd])
                    self.assertEqual(code, 1)
                    issues = explained[label][0]["problems"]
                    self.assertNotIn("actual", issues[0])
                    self.assertEqual(issues[1]["pointer"], "/secret")
                    self.assertEqual(
                        json.loads(issues[1]["actual"]["json"]),
                        "synthetic-private-value",
                    )
                    self.assertEqual(
                        json.loads(issues[2]["expected"]["json"]), {"min": 0.99}
                    )
                    self.assertEqual(json.loads(issues[2]["actual"]["json"]), 0.95)

    def test_hook_rejects_invalid_range_before_command_and_bounds_explanation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            destination = root / "called"
            plan = root / "hook.json"
            plan.write_text(json.dumps(hook([interval("", min=2, max=1)])))
            cmd = [
                sys.executable,
                "-I",
                "-c",
                "import pathlib,sys;pathlib.Path(sys.argv[1]).touch()",
                str(destination),
            ]
            code, _ = self.cli(["hook", str(plan), "--", *cmd])
            self.assertEqual(code, 2)
            self.assertFalse(destination.exists())
        (issue,) = value_problems([interval("", min=0)], "x" * 1000, explain=True)
        self.assertTrue(issue["actual"]["truncated"])
        self.assertEqual(len(issue["actual"]["json"]), 512)


if __name__ == "__main__":
    unittest.main()
