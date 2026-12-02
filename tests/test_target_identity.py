import asyncio
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import skill_trials
from skill_trials.checks import Invalid
from skill_trials.registry import load_registry
from skill_trials.trials import compare

SOURCE = """
from pathlib import Path
from mcp.server import MCPServer
Path("started").touch()
m = MCPServer("same-build-name")
@m.tool()
def check() -> dict[str, bool]:
    if Path("mutate").exists():
        data = Path(__file__).read_bytes()
        Path(__file__).write_bytes(data+b"\\n")
    if Path("remove").exists():
        Path(__file__).unlink()
    return {"ok":True}
m.run(transport="stdio")
"""
PLAN = {
    "version": 1,
    "cases": [
        {
            "id": "check",
            "tool": "check",
            "arguments": {},
            "expect": {
                "is_error": False,
                "checks": [{"pointer": "/ok", "equals": True}],
            },
        }
    ],
}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class TargetIdentity(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cwd = self.root / "target cwd"
        self.cwd.mkdir()
        self.entry = self.cwd / "entry.py"
        self.entry.write_text(SOURCE)
        self.marker = self.cwd / "started"
        self.plan = self.root / "plan.json"
        self.plan.write_text(json.dumps(PLAN))
        self.env = dict(
            os.environ, PYTHONPATH=str(Path(skill_trials.__file__).resolve().parents[1])
        )
        self.command = [sys.executable, "-IB", self.entry.name]

    def cli(self, *pins, code=0, command=None):
        args = [
            sys.executable,
            "-B",
            "-m",
            "skill_trials",
            "run",
            self.plan,
            "--cwd",
            self.cwd,
        ]
        for pin in pins:
            args.extend(["--expect-arg-sha256", pin])
        p = subprocess.run(
            [*args, "--", *(command or self.command)],
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=20,
        )
        self.assertEqual(p.returncode, code, (p.stderr, p.stdout))
        return json.loads(p.stdout if code != 2 else p.stderr)

    def test_two_verified_revisions_stale_copy_and_legacy(self):
        old = sha(self.entry)
        first = self.cli("2=" + old.upper())
        legacy = self.cli()
        self.assertNotIn("arg_sha256", legacy)
        self.assertNotIn("arg_sha256_changes", compare(legacy, legacy))
        self.assertEqual(
            first["arg_sha256"]["2"], dict(expected=old, before=old, after=old)
        )
        self.entry.write_text(SOURCE + "\n# second revision")
        new = sha(self.entry)
        second = self.cli("2=" + new)
        self.marker.unlink()
        self.entry.write_text(SOURCE)
        stale = self.cli("2=" + new, code=1)
        self.assertFalse(self.marker.exists())
        self.assertEqual(
            stale["arg_sha256"]["2"], dict(expected=new, before=old, after=None)
        )
        self.assertEqual(stale["cases"][0]["status"], "skipped")
        self.assertEqual(
            stale["errors"], [{"code": "arg_sha256_mismatch", "phase": "before_start"}]
        )
        self.assertNotIn(str(self.entry), json.dumps(stale))
        diff = compare(first, second)
        self.assertEqual(diff["changes"], [])
        self.assertEqual(
            diff["arg_sha256_changes"],
            [
                {
                    "index": 2,
                    "before": first["arg_sha256"]["2"],
                    "after": second["arg_sha256"]["2"],
                }
            ],
        )
        self.assertIsNone(compare(legacy, second)["arg_sha256_changes"][0]["before"])
        self.assertEqual(compare(first, first)["arg_sha256_changes"], [])
        self.assertEqual(compare(second, stale)["after"], "fail")
        tampered = deepcopy(stale)
        tampered["errors"] = []
        with self.assertRaises(Invalid):
            compare(tampered, first)
        second["fixtures"] = {"input": new}
        with self.assertRaisesRegex(Invalid, "identical registered fixture"):
            compare(first, second)

    def test_change_and_unreadability_after_launch_then_retry(self):
        old = sha(self.entry)
        for signal in ("mutate", "remove"):
            with self.subTest(signal=signal):
                flag = self.cwd / signal
                flag.touch()
                r = self.cli("2=" + old, code=1)
                self.assertTrue(self.marker.exists())
                self.assertEqual(r["cases"][0]["status"], "pass")
                code = "arg_unreadable" if signal == "remove" else "arg_sha256_mismatch"
                self.assertEqual(r["errors"], [{"code": code, "phase": "after_exit"}])
                obs = r["arg_sha256"]["2"]
                self.assertEqual(
                    obs,
                    {
                        "expected": old,
                        "before": old,
                        "after": None if signal == "remove" else sha(self.entry),
                    },
                )
                self.assertEqual(compare(r, r)["after"], "fail")
                flag.unlink()
                self.entry.write_text(SOURCE)
                self.marker.unlink()
        self.assertEqual(self.cli("2=" + old)["status"], "pass")

    def test_actual_cwd_unavailable_pin_and_repeated_cli_input(self):
        # The CLI cwd has a matching decoy, while the actual server cwd has no entry.
        old = sha(self.entry)
        self.entry.rename(self.root / self.entry.name)
        r = self.cli("2=" + old, code=1)
        self.assertEqual(r["arg_sha256"]["2"]["before"], None)
        self.assertEqual(
            r["errors"], [{"code": "arg_unreadable", "phase": "before_start"}]
        )
        self.assertFalse(self.marker.exists())
        (self.root / self.entry.name).rename(self.entry)
        for pins in (
            ["02=" + old],
            ["2=" + old, "2=" + old],
            ["2=short"],
            ["3=" + old],
        ):
            self.assertIn("error", self.cli(*pins, code=2))
        self.assertIn(
            "error", self.cli("0=" + old, command=["python", "-IB", "entry.py"], code=2)
        )
        self.assertFalse(self.marker.exists())
        r = self.cli("0=" + sha(Path(sys.executable)), "2=" + old)
        self.assertEqual(set(r["arg_sha256"]), {"0", "2"})
        if os.name != "posix":
            return
        local_python = self.cwd / "python"
        local_python.write_text('#!/bin/sh\nexec "' + sys.executable + '" "$@"\n')
        local_python.chmod(0o700)
        r = self.cli(
            "0=" + sha(local_python),
            "2=" + old,
            command=["./python", "-IB", "entry.py"],
        )
        self.assertEqual(r["status"], "pass")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires local POSIX FIFO")
    def test_special_file_and_trailing_slash_are_unreadable_without_launching(self):
        os.mkfifo(self.cwd / "entry.fifo")
        for arg in ("entry.fifo", "entry.py/", "."):
            r = self.cli(
                "2=" + sha(self.entry), command=[sys.executable, "-IB", arg], code=1
            )
            self.assertEqual(
                r["errors"], [{"code": "arg_unreadable", "phase": "before_start"}]
            )
            self.assertFalse(self.marker.exists())

    def test_registered_host_pins_are_fixed_at_load_and_trial_recovers(self):
        old = sha(self.entry)
        config = self.root / "registry.json"
        target = dict(
            plan=self.plan.name,
            command=self.command,
            cwd=self.cwd.name,
            expect_arg_sha256={"2": old},
        )
        data = dict(version=1, bundles={}, trials={"fixed": target})
        config.write_text(json.dumps(data))
        self.entry.write_text(SOURCE + "\n")

        async def check():
            server = StdioServerParameters(
                command=sys.executable,
                args=["-B", "-m", "skill_trials", "serve", "--registry", config.name],
                cwd=self.root,
                env={"PYTHONPATH": self.env["PYTHONPATH"]},
            )
            with open(os.devnull, "w") as err:
                async with stdio_client(server, errlog=err) as (reader, writer):
                    async with ClientSession(
                        reader, writer, read_timeout_seconds=8
                    ) as client:
                        await client.initialize()
                        override = await client.call_tool(
                            "run_registered_trial",
                            {
                                "label": "fixed",
                                "expect_arg_sha256": {"2": sha(self.entry)},
                            },
                        )
                        self.assertTrue(override.is_error)
                        rejected = await client.call_tool(
                            "run_registered_trial", {"label": "fixed"}
                        )
                        self.assertFalse(rejected.is_error)
                        self.assertEqual(
                            rejected.structured_content["cases"][0]["status"], "skipped"
                        )
                        self.assertFalse(self.marker.exists())
                        self.entry.write_text(SOURCE)
                        valid = await client.call_tool(
                            "run_registered_trial", {"label": "fixed"}
                        )
                        self.assertFalse(valid.is_error)
                        self.assertEqual(valid.structured_content["status"], "pass")
                        self.assertTrue(self.marker.exists())

        asyncio.run(check())
        for pins in (None, {"not-index": old}, {"0": "x"}, []):
            config.write_text(
                json.dumps(
                    dict(data, trials={"fixed": dict(target, expect_arg_sha256=pins)})
                )
            )
            with self.assertRaises(Invalid):
                load_registry(config)
