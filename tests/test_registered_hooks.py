import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import skill_trials
from skill_trials.checks import Invalid
from skill_trials.registry import load_registry


HOOK = """
import json, os, subprocess, sys, time
from pathlib import Path
outside = Path(MARKS)
event = json.load(sys.stdin)
with (outside/'starts').open('a') as f:
    print(event['action'], file=f)
if event['action'] == 'hold':
    sub = subprocess.Popen([sys.executable, '-IB', '-c', 'import time; time.sleep(12)'])
    f = outside / 'entered.tmp'
    f.write_text(json.dumps([os.getpid(), sub.pid, str(Path.cwd()), str(Path(__file__).parent)]))
    f.replace(outside/'entered')
    sub.wait()
elif event['action'] == 'save':
    if (outside/'pause-before-save').exists():
        (outside/'paused').touch()
        deadline = time.monotonic()+3
        while not (outside/'resume').exists() and time.monotonic() < deadline:
            time.sleep(.01)
    Path('next').write_text(Path('seed').read_text())
print(json.dumps({'ok':Path('next').is_file()}))
"""
TARGET = """
import asyncio
from pathlib import Path
from mcp.server import MCPServer
outside = Path(MARKS)
(outside/'trial-start').touch()
server = MCPServer('fixed-trial')
@server.tool()
async def hold() -> dict:
    (outside/'trial-enter').touch()
    for _ in range(400):
        if (outside/'release').exists():
            return {'released':True}
        await asyncio.sleep(.02)
    raise ValueError('fixture expired')
server.run(transport='stdio')
"""


def event(name, action, files=None):
    return {
        "id": name,
        "input": {"action": action, "example": "private-event-value"},
        "expect": {
            "exit": 0,
            "checks": [{"pointer": "/ok", "equals": True}],
            "files": files or {},
        },
    }


def put(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


async def wait_for(check, timeout=4):
    async with asyncio.timeout(timeout):
        while not check():
            await asyncio.sleep(0.015)


class RegisteredHooks(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name) / "registry with spaces"
        self.base.mkdir()
        self.markers = self.base.parent / "markers"
        self.markers.mkdir()
        self.path = self.base / "config.json"
        put(
            self.base / "review.json",
            {
                "version": 1,
                "files": {"seed": "private-seed-value"},
                "events": [
                    event("persist", "save", {"seed": "unchanged"}),
                    event("load", "read", {"next": "present"}),
                ],
            },
        )
        put(
            self.base / "hold.json",
            {
                "version": 1,
                "files": {},
                "events": [event("wait", "hold"), event("later", "read")],
            },
        )
        self.script = self.base / "review hook.py"
        self.script.write_text(HOOK.replace("MARKS", repr(str(self.markers))))
        trial_script = self.base / "target.py"
        trial_script.write_text(TARGET.replace("MARKS", repr(str(self.markers))))
        put(
            self.base / "trial.json",
            {
                "version": 1,
                "cases": [
                    {
                        "id": "gate",
                        "tool": "hold",
                        "arguments": {},
                        "expect": {
                            "is_error": False,
                            "checks": [{"pointer": "/released", "equals": True}],
                        },
                    }
                ],
            },
        )
        self.config = {
            "version": 1,
            "bundles": {},
            "trials": {
                "fixed": {
                    "plan": "trial.json",
                    "command": [sys.executable, "-IB", str(trial_script)],
                }
            },
            "hooks": {
                k: {"script": self.script.name, "plan": p, "timeout": t}
                for k, p, t in [
                    ("review", "review.json", 5),
                    ("hold", "hold.json", 8),
                    ("slow", "hold.json", 0.6),
                ]
            },
        }
        self.evidence = {}

    @asynccontextmanager
    async def host(self):
        put(self.path, self.config)
        settings = StdioServerParameters(
            command=sys.executable,
            cwd=self.base,
            env={"PYTHONPATH": str(Path(skill_trials.__file__).resolve().parents[1])},
            args=["-B", "-m", "skill_trials", "serve", "--registry", str(self.path)],
        )
        with open(os.devnull, "w") as err:
            async with stdio_client(settings, errlog=err) as (reader, writer):
                async with ClientSession(
                    reader, writer, read_timeout_seconds=12
                ) as client:
                    await client.initialize()
                    yield client

    async def hook(self, client, label):
        return await client.call_tool("run_registered_hook", {"label": label})

    def starts(self):
        path = self.markers / "starts"
        return path.read_text().splitlines() if path.exists() else []

    async def test_public_errors_raw_byte_freeze_state_and_privacy(self):
        async with self.host() as client:
            tools = {t.name: t for t in (await client.list_tools()).tools}
            self.assertEqual(
                set(tools["run_registered_hook"].input_schema["properties"]), {"label"}
            )
            for args in (
                {"label": "unknown"},
                {"label": "review", "command": ["other"]},
                {"label": "review", "explain": True},
            ):
                self.assertTrue(
                    (await client.call_tool("run_registered_hook", args)).is_error
                )
            for filename in ("review.json", self.script.name):
                path = self.base / filename
                original = path.read_bytes()
                path.write_bytes(original + b"\n")
                result = await self.hook(client, "review")
                self.assertTrue(result.is_error)
                self.assertIn("changed", result.content[0].text)
                path.write_bytes(original)
            self.assertEqual(self.starts(), [])
            completed = await self.hook(client, "review")
            self.assertFalse(completed.is_error)
            receipt = completed.structured_content
            self.assertEqual(
                (receipt["format"], receipt["status"]),
                ("skill-trials/hook-receipt-v1", "pass"),
            )
            self.assertEqual([e["status"] for e in receipt["events"]], ["pass", "pass"])
            self.assertEqual(self.starts(), ["save", "read"])
            for secret in (
                "private-seed-value",
                "private-event-value",
                str(self.base),
                "review hook.py",
                "/ok",
            ):
                self.assertNotIn(secret, json.dumps(receipt))
            self.evidence.update(
                rejected_before_start=5,
                passed_events=2,
                same_session_recovery=True,
                public_arguments=["label"],
            )

    @unittest.skipUnless(shutil.which("bash"), "requires Bash")
    async def test_bash_script_and_automatic_python_selection(self):
        (self.base / "event action.sh").write_text(
            "read -r event\nif [ ! -e next ]; then cp seed next; fi\nprintf '{\"ok\":true}\\n'\n"
        )
        self.config["hooks"]["shell"] = {
            "plan": "review.json",
            "script": "event action.sh",
            "interpreter": "bash",
        }
        async with self.host() as client:
            self.assertEqual(
                (await self.hook(client, "shell")).structured_content["status"], "pass"
            )
            self.assertEqual(
                (await self.hook(client, "review")).structured_content["status"], "pass"
            )
        self.evidence.update(bash_events=2, python_events=2)

    async def test_edit_during_first_event_preserves_snapshot_for_second(self):
        (self.markers / "pause-before-save").touch()
        original = self.script.read_bytes()
        async with self.host() as client:
            active = asyncio.create_task(self.hook(client, "review"))
            await wait_for((self.markers / "paused").exists)
            self.script.write_text("raise SystemExit(7)\n")
            (self.markers / "resume").touch()
            self.assertEqual((await active).structured_content["status"], "pass")
            rejected = await self.hook(client, "review")
            self.assertTrue(rejected.is_error)
            self.assertEqual(self.starts(), ["save", "read"])
            self.script.write_bytes(original)
            self.assertEqual(
                (await self.hook(client, "review")).structured_content["status"], "pass"
            )
        self.evidence.update(
            frozen_events=2, later_call_rejected=True, restored_bytes_accepted=True
        )

    async def test_failure_receipt_omits_private_diagnostics(self):
        plan_file = self.base / "review.json"
        plan = json.loads(plan_file.read_bytes())
        plan["events"][0]["expect"]["checks"][0]["equals"] = "private-expected-value"
        put(plan_file, plan)
        async with self.host() as client:
            completed = await self.hook(client, "review")
            self.assertFalse(completed.is_error)
            receipt = completed.structured_content
            self.assertEqual(receipt["status"], "fail")
            self.assertEqual(
                receipt["events"][0]["problems"],
                [{"check": 1, "code": "value_mismatch"}],
            )
            for secret in (
                "private-expected-value",
                "private-seed-value",
                "private-event-value",
                "/ok",
                str(self.base),
            ):
                self.assertNotIn(secret, json.dumps(receipt))
        self.evidence["failed_event_problems"] = receipt["events"][0]["problems"]

    def test_registry_paths_and_interpreter_selection(self):
        script = self.config["hooks"]["review"]
        outside = self.markers / "outside.py"
        outside.write_text("print(1)")
        variants = [
            {"script": "../markers/outside.py"},
            {"plan": str(self.base / "review.json")},
            {"script": "missing"},
            {"interpreter": "sh -c"},
            {"command": ["run"]},
            {"timeout": 0},
        ]
        if os.name == "posix":
            (self.base / "escape").symlink_to(self.markers, target_is_directory=True)
            variants.append({"script": "escape/outside.py"})
        for change in variants:
            self.config["hooks"]["review"] = {**script, **change}
            put(self.path, self.config)
            with self.subTest(change=change), self.assertRaises(Invalid):
                load_registry(self.path)
        self.config["hooks"]["review"] = {**script, "interpreter": "bash"}
        put(self.path, self.config)
        with patch(
            "skill_trials.registry.shutil.which", return_value=None
        ), self.assertRaisesRegex(Invalid, "Bash"):
            load_registry(self.path)

    @unittest.skipUnless(os.name == "posix", "checks POSIX process-group cleanup")
    async def test_timeout_reaps_group_and_skips_later_events(self):
        async with self.host() as client:
            ended = await self.hook(client, "slow")
            self.assertFalse(ended.is_error)
            rows = ended.structured_content["events"]
            self.assertEqual([r["status"] for r in rows], ["error", "skipped"])
            self.assertEqual(rows[0]["problems"], [{"code": "timeout"}])
            pid, sub, project, script = json.loads(
                (self.markers / "entered").read_bytes()
            )
            await wait_for(lambda: not alive(pid) and not alive(sub))
            self.assertFalse(Path(project).exists())
            self.assertFalse(Path(script).exists())
            self.assertEqual(self.starts(), ["hold"])
            self.assertEqual(
                (await self.hook(client, "review")).structured_content["status"], "pass"
            )
        self.evidence.update(
            event_outcomes=["error", "skipped"],
            process_group_gone=True,
            private_project_removed=True,
            same_session_recovery=True,
        )

    @unittest.skipUnless(
        os.name == "posix", "checks POSIX cross-host lock and process group"
    )
    async def test_protocol_cancel_and_bidirectional_trial_exclusion(self):
        self.config["lock_file"] = "shared.lock"
        async with self.host() as first, self.host() as second:
            pending = asyncio.create_task(self.hook(first, "hold"))
            marker = self.markers / "entered"
            await wait_for(marker.is_file)
            pid, sub, project, script = json.loads(marker.read_bytes())
            for client in (first, second):
                busy = await client.call_tool(
                    "run_registered_trial", {"label": "fixed"}
                )
                self.assertTrue(busy.is_error)
                self.assertIn("running", busy.content[0].text)
            self.assertFalse((self.markers / "trial-start").exists())
            pending.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await pending
            await wait_for(
                lambda: not alive(pid)
                and not alive(sub)
                and not Path(project).exists()
                and not Path(script).exists()
            )
            self.assertEqual(self.starts(), ["hold"])

            # A cancelled child can exit just before its registry guard unwinds.
            for _ in range(20):
                active = asyncio.create_task(
                    second.call_tool("run_registered_trial", {"label": "fixed"})
                )
                entered = self.markers / "trial-enter"
                await wait_for(lambda: entered.exists() or active.done())
                if entered.exists():
                    break
                refused = await active
                self.assertTrue(refused.is_error)
                self.assertIn("running", refused.content[0].text)
                await asyncio.sleep(0.025)
            else:
                self.fail("registry guard did not release")
            try:
                for client in (first, second):
                    refused = await self.hook(client, "review")
                    self.assertTrue(refused.is_error)
                    self.assertIn("running", refused.content[0].text)
                self.assertEqual(self.starts(), ["hold"])
            finally:
                (self.markers / "release").touch()
            self.assertEqual((await active).structured_content["status"], "pass")
            self.assertEqual(
                (await self.hook(first, "review")).structured_content["status"], "pass"
            )
        self.evidence.update(
            cancelled_before_timeout=True,
            process_group_gone=True,
            shared_lock_recovered=True,
            trial_refused_while_hook_running=2,
            hook_refused_while_trial_running=2,
            same_session_recovery=True,
        )
