from contextlib import asynccontextmanager
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

from skill_trials import checks, trials
from skill_trials.export import REQUIRED, export_bundle
from skill_trials.fixtures import fixture_paths
from skill_trials.runtime import RuntimeFailure, ToolReply

DIGEST = "1" * 64


def case(name="first"):
    return {
        "id": name,
        "tool": "echo",
        "arguments": {"field": 1},
        "expect": {"is_error": False, "checks": [{"pointer": "", "equals": 1}]},
    }


class PlanTests(unittest.TestCase):
    def test_pointer_types_and_escape(self):
        obj = {"~/": [True, None, {"list": [False]}], "01": "object-key"}
        self.assertEqual(checks.lookup(obj, "/~0~1/0"), True)
        self.assertEqual(checks.lookup(obj, "/01"), "object-key")
        self.assertIs(checks.lookup(obj, ""), obj)
        spec = {
            "is_error": False,
            "checks": [
                {"pointer": "/~0~1/0", "equals": 1},
                {"pointer": "/~0~1/1", "equals": None},
                {"pointer": "/~0~1/2", "equals": {"list": [0]}},
                {"pointer": "/~0~1/01", "equals": None},
            ],
        }
        self.assertEqual(
            checks.grade(spec, ToolReply(False, "structured", (), obj)),
            [
                {"code": "value_mismatch", "check": 1},
                {"code": "value_mismatch", "check": 3},
                {"code": "missing_pointer", "check": 4},
            ],
        )
        for invalid in ("foo", "/a~", "/~2", None):
            with self.subTest(invalid=invalid), self.assertRaises(checks.Invalid):
                checks.parts(invalid)

    def test_plan_limits_and_shape(self):
        original = {"version": 1, "cases": [case()]}
        self.assertIs(checks.check_plan(original), original)
        for key, value in (
            ("version", True),
            ("cases", []),
            ("cases", [case()] * 2),
            ("command", ["ls"]),
            ("cases", [dict(case(), tool=None)]),
        ):
            with self.subTest(key=key, value=value), self.assertRaises(checks.Invalid):
                checks.check_plan(dict(original, **{key: value}))
        no_checks = deepcopy(original)
        no_checks["cases"][0]["expect"]["checks"] = []
        with self.assertRaises(checks.Invalid):
            checks.check_plan(no_checks)
        no_checks["cases"][0]["expect"]["is_error"] = True
        checks.check_plan(no_checks)

    def test_explain_is_opt_in_and_bounded(self):
        reply = ToolReply(False, "text", (), "private" * 100)
        self.assertNotIn("private", json.dumps(checks.grade(case()["expect"], reply)))
        details = checks.grade(case()["expect"], reply, explain=True)[0]
        self.assertEqual(details["expected"]["json"], "1")
        self.assertTrue(details["actual"]["truncated"])
        self.assertEqual(len(details["actual"]["json"]), 512)

    def test_rpc_codes_must_be_explicit_and_replies_do_not_match(self):
        for code in (-32602, -32603):
            spec = dict(case(), tool="_preview", expect={"rpc_error": code})
            checks.check_plan({"version": 1, "cases": [spec]})
            self.assertTrue(
                checks.grade(spec["expect"], ToolReply(True, "text", (), "rejected"))
            )
        for code in (-32000, True):
            with self.assertRaises(checks.Invalid):
                checks.check_plan(
                    {"version": 1, "cases": [dict(case(), expect={"rpc_error": code})]}
                )

    def test_json_duplicate_keys_nonfinite_and_limits(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp, "plan.json")
            for data in (
                b'{"x": 4, "x": 5}',
                b"1e999",
                b"NaN",
                b'"\xff"',
                b" " * (2**20 + 1),
            ):
                path.write_bytes(data)
                with self.assertRaises(checks.Invalid):
                    checks.read_json(path)

    def test_exclusive_export_and_two_relocated_skills(self):
        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "market place"
            self.assertEqual(set(export_bundle(dest)["files"]), set(REQUIRED))
            (dest / "examples/plan.json").write_text("owner content")
            with self.assertRaises(checks.Invalid):
                export_bundle(dest)
            self.assertEqual((dest / "examples/plan.json").read_text(), "owner content")

    def test_wheel_readers_can_follow_local_links_in_both_guides(self):
        import re
        from urllib.parse import urlsplit

        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "marketplace"
            export_bundle(dest)
            for guide in ["README.ko.md", "README.md"]:
                content = (dest / guide).read_text(encoding="utf-8")
                self.assertIn("cd ./trial-marketplace", content)
                for target in re.findall(r"\]\(([^)]+)\)", content):
                    link = urlsplit(target)
                    if not link.scheme and link.path:
                        self.assertTrue((dest / link.path).is_file(), target)

    def test_host_manifests_use_the_package_release_version(self):
        from skill_trials import __version__

        with TemporaryDirectory() as tmp:
            dest = Path(tmp) / "release"
            export_bundle(dest)
            for host in [".claude-plugin", ".codex-plugin"]:
                manifest = json.loads(
                    (dest / "plugin" / host / "plugin.json").read_bytes()
                )
                self.assertEqual(manifest["version"], __version__)

    def test_compare_can_read_large_explained_receipts(self):
        from skill_trials.cli import main

        observed = {"json": "x" * 512, "truncated": True}
        problems = [
            {
                "code": "value_mismatch",
                "check": i + 1,
                "expected": observed,
                "actual": observed,
            }
            for i in range(64)
        ]
        rows = [
            {
                "id": f"case-{i}",
                "status": "fail",
                "source": "text",
                "is_error": False,
                "problems": problems,
            }
            for i in range(18)
        ]
        receipt = {
            "format": trials.FORMAT,
            "plan_sha256": DIGEST,
            "cases": rows,
            "errors": [],
            "status": "fail",
        }
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "explained.json"
            path.write_text(json.dumps(receipt))
            self.assertGreater(path.stat().st_size, 1 << 20)
            with redirect_stdout(StringIO()) as output:
                self.assertEqual(main(["compare", str(path), str(path)]), 1)
            self.assertEqual(json.loads(output.getvalue())["after"], "fail")

    def test_duplicate_fixture_aliases(self):
        with self.assertRaises(checks.Invalid):
            fixture_paths(["input=one", "input=two"])


class FakeClient:
    tools = ("echo",)
    input_schemas = {"echo": {"properties": {"field": {"type": "integer"}}}}
    protocol_version = "p"
    server_name = "n"
    server_version = "v"

    def __init__(self, callback=None):
        self.calls = 0
        self.callback = callback

    async def call(self, name, arguments):
        self.calls += 1
        if self.callback:
            self.callback()
        if name != "echo":
            raise RuntimeFailure("tool_not_found", "call")
        return ToolReply(False, "structured", (), arguments["field"])


@asynccontextmanager
async def opened(client):
    yield client


class TrialTests(unittest.IsolatedAsyncioTestCase):
    async def replay(self, cases, client=None, **options):
        with patch.object(
            trials, "connect", return_value=opened(client or FakeClient())
        ):
            return await trials.run(
                {"version": 1, "cases": cases}, DIGEST, ["test"], **options
            )

    async def test_named_argument_checks_entire_plan_before_first_call(self):
        client = FakeClient()
        bad = dict(case("second"), arguments={"feild": 999})
        result = await self.replay([case(), bad], client, named_arguments=True)
        self.assertEqual(client.calls, 0)
        self.assertEqual(
            [row["status"] for row in result["cases"]], ["skipped", "error"]
        )
        self.assertNotIn("999", json.dumps(result))

    async def test_fixture_checked_even_when_preflight_rejects_all_calls(self):
        with TemporaryDirectory() as tmp:
            fixture = Path(tmp) / "input"
            fixture.write_bytes(b"original")
            client = FakeClient()

            @asynccontextmanager
            async def modified_during_startup():
                fixture.write_bytes(b"changed during initialization")
                yield client

            with patch.object(
                trials, "connect", return_value=modified_during_startup()
            ):
                receipt = await trials.run(
                    {"cases": [dict(case(), arguments={"feild": 1})]},
                    DIGEST,
                    ["test"],
                    named_arguments=True,
                    fixtures={"input": fixture},
                )
            self.assertEqual(client.calls, 0)
            self.assertEqual(
                receipt["errors"],
                [{"code": "fixture_changed", "phase": "verify_inputs"}],
            )

    async def test_missing_tool_never_counts_as_expected_application_error(self):
        missing = dict(case(), tool="missing", expect={"is_error": True, "checks": []})
        result = await self.replay([missing, case("second")])
        self.assertEqual([row["status"] for row in result["cases"]], ["error", "pass"])
        self.assertEqual(result["status"], "fail")

    async def test_matching_rpc_failure_and_recovery_in_one_open_session(self):
        class RejectFirst(FakeClient):
            async def call(self, name, arguments):
                if not self.calls:
                    self.calls += 1
                    raise RuntimeFailure("protocol_error", "call", rpc_code=-32602)
                return await super().call(name, arguments)

        cases = [dict(case(), expect={"rpc_error": -32602}), case("recover")]
        result = await self.replay(cases, RejectFirst())
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["cases"][0]["rpc_error"], -32602)
        self.assertEqual(trials.compare(result, result)["changes"], [])

    async def test_inconsistent_case_evidence_is_rejected(self):
        good = await self.replay([case()])
        for change in (
            {"source": None},
            {"problems": [{"code": "value_mismatch"}]},
            {"rpc_error": 0},
        ):
            other = deepcopy(good)
            other["cases"][0].update(change)
            with self.assertRaises(checks.Invalid):
                trials.compare(good, other)

    async def test_immutable_fixture_and_same_bytes_at_other_path(self):
        with TemporaryDirectory() as tmp:
            source = Path(tmp) / "one"
            other = Path(tmp) / "two"
            source.write_bytes(b"A")
            other.write_bytes(b"A")
            stable = await self.replay([case()], fixtures={"data": source})
            moved = await self.replay([case()], fixtures={"data": other})
            self.assertEqual(trials.compare(stable, moved)["changes"], [])
            modified = await self.replay(
                [case()],
                FakeClient(lambda: source.write_bytes(b"B")),
                fixtures={"data": source},
            )
            self.assertEqual(modified["status"], "fail")
            self.assertEqual(modified["errors"][0]["code"], "fixture_changed")
            changed = await self.replay([case()], fixtures={"data": source})
            with self.assertRaises(checks.Invalid):
                trials.compare(stable, changed)

    async def test_comparison_checks_identity_order_and_status(self):
        before = await self.replay(
            [dict(case(), arguments={"field": 2}), case("second")]
        )
        after = await self.replay([case(), case("second")])
        self.assertEqual(trials.compare(before, after)["newly_passing"], ["first"])
        self.assertEqual(trials.compare(after, before)["regressions"], ["first"])
        for mutation in (
            dict(after, status="fail"),
            dict(after, plan_sha256="0" * 64),
            dict(after, cases=after["cases"][::-1]),
        ):
            with self.assertRaises(checks.Invalid):
                trials.compare(before, mutation)
