import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from skill_trials.checks import Invalid
from skill_trials.registry import load_registry
from skill_trials.server import make_server

PLAN = {
    "version": 1,
    "cases": [
        {
            "id": "one",
            "tool": "count",
            "arguments": {},
            "expect": {"is_error": False, "checks": [{"pointer": "", "equals": 1}]},
        }
    ],
}


class RegistryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.plan = self.root / "test.json"
        self.plan.write_text(json.dumps(PLAN))
        self.registry_file = self.root / "registry.json"
        self.data = {
            "version": 1,
            "bundles": {},
            "trials": {"one": {"plan": "test.json", "command": ["./target"]}},
        }

    def load(self):
        self.registry_file.write_text(json.dumps(self.data))
        return load_registry(self.registry_file)

    async def test_registry_is_optional_and_only_advertises_supplied_resources(self):
        for target, expected in (
            (None, set()),
            (self.load(), {"run_registered_trial"}),
        ):
            catalog = await make_server(target).list_tools()
            self.assertEqual(
                {t.name for t in catalog},
                {"build_action_tracker", "build_calendar_file", "reconcile_csv_exports",
                 "compare_trial_receipts", "find_catalog_skills", "inspect_trial_plan"} | expected,
            )
            self.assertTrue(
                all(t.input_schema["additionalProperties"] is False for t in catalog)
            )

    async def test_unknown_labels_and_changed_plan_never_launch(self):
        registry = self.load()
        with self.assertRaises(Invalid):
            await registry.replay("two")
        self.plan.write_text(json.dumps(PLAN) + "\n")
        with self.assertRaisesRegex(Invalid, "changed"):
            await registry.replay("one")

    async def test_host_command_cwd_and_one_running_trial(self):
        gate, release = asyncio.Event(), asyncio.Event()
        seen = []

        async def run(plan, digest, command, **options):
            seen.append((command, options["cwd"]))
            gate.set()
            await release.wait()
            return {"status": "pass"}

        registry = self.load()
        with patch("skill_trials.registry.run", run):
            active = asyncio.create_task(registry.replay("one"))
            await asyncio.wait_for(gate.wait(), 1)
            with self.assertRaisesRegex(Invalid, "running"):
                await registry.replay("one")
            release.set()
            self.assertEqual(await active, {"status": "pass"})
            await registry.replay("one")
        self.assertEqual(seen, [((str(self.root / "target"),), self.root)] * 2)

    async def test_reject_invalid_registry_before_servers_start(self):
        for value in (
            {"plan": "test.json", "command": "cmd"},
            {"plan": "test.json", "command": ["cmd"], "timeout": True},
            {"plan": "test.json", "command": ["cmd"], "cwd": "missing"},
        ):
            self.data["trials"]["one"] = value
            with self.assertRaises(Invalid):
                self.load()
