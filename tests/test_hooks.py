"""Exercise the JSON-stdin hook contract with real, short-lived child processes."""

import json
import math
import os
from pathlib import Path
import sys
import tempfile
import unittest

from skill_trials.checks import Invalid
from skill_trials.hooks import run_hook


PY = [sys.executable, "-I", "-c"]
HOOK = """
import json, os, sys
from pathlib import Path
event = json.load(sys.stdin)
pending = Path("state/pending")
if event["action"] == "review":
    print("private-hook-stderr", file=sys.stderr)
    print(json.dumps({"continue": pending.read_text(encoding="utf-8") == "검토",
                      "project": os.path.samefile(os.environ["CLAUDE_PROJECT_DIR"], "."),
                      "message": event["message"], "optional": None}))
elif event["action"] == "stop":
    pending.unlink()
    print("검토 완료")
    sys.exit(7)
else:
    print(json.dumps({"pending": pending.exists()}))
"""


def event(name, *, checks=(), files=None, code=0, **data):
    return {
        "id": name,
        "input": data,
        "expect": {"exit": code, "checks": list(checks), "files": files or {}},
    }


def check(pointer, equals):
    return {"pointer": pointer, "equals": equals}


def plan(*events, files=None):
    return {"version": 1, "files": files or {}, "events": list(events)}


class HookTrials(unittest.TestCase):
    def test_explicit_relative_executable_uses_callers_directory_and_literal_args(self):
        command = [
            os.path.relpath(sys.executable),
            "-I",
            "-c",
            "import sys;print(sys.argv[1])",
            "./literal.txt",
        ]
        original = list(command)
        request = plan(event("echo-path", checks=[check("", "./literal.txt")]))
        self.assertEqual(run_hook(request, command)["status"], "pass")
        self.assertEqual(command, original)

    def test_seed_state_nonzero_exit_unicode_and_recovery(self):
        request = plan(
            event(
                "review",
                action="review",
                message="private hook argument",
                files={"state/pending": "present"},
                checks=[
                    check("/continue", True),
                    check("/project", True),
                    check("/optional", None),
                    check("/message", "private hook argument"),
                ],
            ),
            event(
                "stop",
                action="stop",
                code=7,
                files={"state/pending": "absent"},
                checks=[check("", "검토 완료")],
            ),
            event(
                "again",
                action="peek",
                files={"state/pending": "absent"},
                checks=[check("/pending", False)],
            ),
            files={"state/pending": "검토"},
        )
        first = run_hook(request, PY + [HOOK])
        self.assertEqual(first, run_hook(request, PY + [HOOK]))
        self.assertEqual(first["status"], "pass")
        self.assertEqual([e["exit"] for e in first["events"]], [0, 7, 0])
        receipt = json.dumps(first, ensure_ascii=False)
        for private in (
            "private hook argument",
            "private-hook-stderr",
            "state/pending",
            "검토",
        ):
            self.assertNotIn(private, receipt)

    def test_completed_mismatches_leave_following_event_runnable(self):
        request = plan(
            event(
                "first",
                value=1,
                code=3,
                checks=[check("/x", True), check("/none", None)],
                files={"missing": "present"},
            ),
            event("second", value=2, checks=[check("/x", 2)]),
        )
        receipt = run_hook(
            request,
            PY
            + [
                "import json,sys;print(json.dumps({'x':json.load(sys.stdin)['value']}))"
            ],
        )
        first, second = receipt["events"]
        self.assertEqual(first["status"], "fail")
        self.assertEqual(
            [p["code"] for p in first["problems"]],
            ["exit_mismatch", "value_mismatch", "missing_pointer", "file_mismatch"],
        )
        self.assertEqual(second["status"], "pass")

    def test_unchanged_uses_initial_bytes_after_each_real_event(self):
        name = "자료/pending.txt"
        seed = "保留\r\n"
        mutations = ["preserve", "overwrite", "preserve", "extend", "restore", "remove"]
        request = plan(
            *(
                event(f"step-{i}", action=action, files={name: "unchanged"})
                for i, action in enumerate(mutations)
            ),
            files={name: seed},
        )
        command = PY + [
            """
import json, sys
from pathlib import Path
file = Path(sys.argv[1])
seed = sys.argv[2].encode("utf-8")
action = json.load(sys.stdin)["action"]
if action == "overwrite":
    file.write_bytes(b"!" * len(seed))
elif action == "extend":
    with file.open("wb") as output:
        output.write(seed)
        output.seek(32 * 1024 * 1024)
        output.write(b"x")
elif action == "restore":
    file.write_bytes(seed)
elif action == "remove":
    file.unlink()
""",
            name,
            seed,
        ]
        rows = run_hook(request, command, explain=True)["events"]
        self.assertEqual(
            [r["status"] for r in rows],
            ["pass", "fail", "fail", "fail", "pass", "fail"],
        )
        for i, actual in [
            (1, "changed"),
            (2, "changed"),
            (3, "changed"),
            (5, "absent"),
        ]:
            self.assertEqual(
                rows[i]["problems"],
                [
                    {
                        "code": "file_mismatch",
                        "check": 1,
                        "path": name,
                        "expected": "unchanged",
                        "actual": actual,
                    }
                ],
            )

    def test_explain_exposes_only_failed_checks_with_bounded_values(self):
        request = plan(
            event(
                "review",
                checks=[
                    check("/private-key", "expected-value"),
                    check("/missing-key", True),
                    check("/passing", "pass-secret"),
                ],
                files={"private-path": "unchanged", "present-path": "absent"},
            ),
            files={"private-path": "secret-seed", "present-path": "also-secret"},
        )
        command = PY + [
            """
import json
from pathlib import Path
Path("private-path").write_text("secret-replacement")
print(json.dumps({"private-key": "actual-value" * 100, "passing": "pass-secret"}))
"""
        ]
        compact = run_hook(request, command)
        detailed = run_hook(request, command, explain=True)
        for receipt in [compact, detailed]:
            self.assertEqual(receipt["status"], "fail")
            for raw in (
                "secret-seed",
                "also-secret",
                "secret-replacement",
                "pass-secret",
            ):
                self.assertNotIn(raw, json.dumps(receipt))
        for issue in compact["events"][0]["problems"]:
            self.assertEqual(set(issue), {"code", "check"})
        mismatch, missing, changed, present = detailed["events"][0]["problems"]
        self.assertEqual(mismatch["pointer"], "/private-key")
        self.assertEqual(
            mismatch["expected"], {"json": '"expected-value"', "truncated": False}
        )
        self.assertTrue(mismatch["actual"]["truncated"])
        self.assertEqual(len(mismatch["actual"]["json"]), 512)
        self.assertIn("actual-value", mismatch["actual"]["json"])
        self.assertEqual(missing["pointer"], "/missing-key")
        self.assertNotIn("actual", missing)
        self.assertEqual(changed["actual"], "changed")
        self.assertEqual(present["actual"], "present")
        with self.assertRaises(Invalid):
            run_hook(request, command, explain="false")

    def test_plan_rejected_before_first_child(self):
        good = event("valid", checks=[check("", None)])
        with tempfile.TemporaryDirectory() as name:
            marker = Path(name) / "unexpected-child"
            command = PY + [
                "from pathlib import Path;import sys;Path(sys.argv[1]).touch()",
                str(marker),
            ]
            for bad in [
                plan(good, event("invalid")),
                plan(good, good),
                plan(good, files={"p": "x", "p/q": "y"}),
                plan(good, files={"./p": "x"}),
                plan(good, files={"folder/../p": "x"}),
                plan(good, files={"C:/x": "x"}),
                plan(good, files={"folder\\file": "x"}),
                plan(good, files={"/private": "x"}),
                plan(good, files={"NUL": "value"}),
                plan(good, files={"p": None}),
                plan(event("bad", checks=[check("x", True)])),
                plan(event("bad", files={"../../outside": "absent"})),
                plan(event("bad", files={"x": "maybe"})),
                plan(good, event("unseeded", files={"x": "unchanged"})),
                plan(event("bad", code=True, checks=[check("", 0)])),
            ]:
                with self.subTest(bad=bad):
                    with self.assertRaises(Invalid):
                        run_hook(bad, command)
            self.assertFalse(marker.exists())

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_no_symlink_file_can_satisfy_absence_or_presence(self):
        command = PY + [
            "from pathlib import Path; Path('alias').symlink_to('data', target_is_directory=True);"
            "Path('leaf').symlink_to('data/value'); Path('dangling').symlink_to('missing')"
        ]
        request = plan(
            event(
                "links",
                files={
                    "alias/value": "present",
                    "alias/missing": "absent",
                    "leaf": "present",
                    "dangling": "absent",
                    "data": "present",
                    "data/value": "present",
                    "never/seed": "absent",
                },
            ),
            files={"data/value": "text"},
        )
        entry = run_hook(request, command)["events"][0]
        self.assertEqual(
            [p["code"] for p in entry["problems"]], ["unsupported_file"] * 5
        )
        self.assertEqual([p["check"] for p in entry["problems"]], list(range(1, 6)))

    @unittest.skipUnless(os.name == "posix", "POSIX symlink fixture")
    def test_identical_bytes_behind_symlink_do_not_satisfy_unchanged(self):
        command = PY + [
            """
from pathlib import Path
Path("leaf").unlink()
Path("leaf").symlink_to("mirror/record")
Path("nested").rename("renamed")
Path("nested").symlink_to("renamed", target_is_directory=True)
"""
        ]
        request = plan(
            event("links", files={"leaf": "unchanged", "nested/record": "unchanged"}),
            files={"leaf": "", "nested/record": "", "mirror/record": ""},
        )
        issues = run_hook(request, command, explain=True)["events"][0]["problems"]
        self.assertEqual([i["code"] for i in issues], ["unsupported_file"] * 2)
        self.assertEqual([i["actual"] for i in issues], ["unsupported"] * 2)

    def test_start_failure_and_timeout_stop_stateful_sequence(self):
        request = plan(
            event("one", files={"record": "absent"}),
            event("two", files={"record": "absent"}),
        )
        for code, command in [
            ("start_failed", ["/nonexistent-skill-trials-hook-example"]),
            ("timeout", PY + ["import time; time.sleep(10)"]),
        ]:
            with self.subTest(code=code):
                receipt = run_hook(request, command, timeout=0.15)
                self.assertEqual(receipt["events"][0]["problems"], [{"code": code}])
                self.assertEqual(
                    [e["status"] for e in receipt["events"]], ["error", "skipped"]
                )
                self.assertEqual(receipt["status"], "fail")

    def test_bad_or_large_output_reports_only_a_code(self):
        request = plan(
            event("read", checks=[check("", "x")]),
            event("state", files={"not-created": "absent"}),
        )
        for statement, error in [
            ("print('x' * (1024 * 1024 + 1))", "output_too_large"),
            ("import sys;sys.stdout.buffer.write(bytes([255]))", "invalid_utf8"),
        ]:
            with self.subTest(error=error):
                receipt = run_hook(request, PY + [statement])
                self.assertEqual(receipt["events"][0]["problems"], [{"code": error}])
                self.assertEqual(receipt["events"][1]["status"], "pass")

    def test_ambiguous_json_does_not_supply_a_semantic_field(self):
        request = plan(event("read", checks=[check("/done", True)]))
        for text in [
            '{"done":false,"done":true}',
            '{"done":true,"delay":Infinity}',
            '{"done":true,"delay":1e5000}',
        ]:
            entry = run_hook(request, PY + ["import sys;print(sys.argv[1])", text])[
                "events"
            ][0]
            self.assertEqual(
                entry["problems"], [{"code": "missing_pointer", "check": 1}]
            )

    def test_invalid_command_timeout_and_nonfinite_input(self):
        request = plan(event("a", checks=[check("", True)]))
        for command, timeout in [
            ([], 1),
            ([""], 1),
            (["cmd", 0], 1),
            (["cmd"], True),
            (["cmd"], math.nan),
        ]:
            with (
                self.subTest(command=command, timeout=timeout),
                self.assertRaises(Invalid),
            ):
                run_hook(request, command, timeout=timeout)
        with self.assertRaises(Invalid):
            run_hook(
                plan(event("a", value=math.inf, checks=[check("", True)])),
                PY + ["pass"],
            )


if __name__ == "__main__":
    unittest.main()
