from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import skill_trials
from skill_trials.catalog import find_catalog_skills
from skill_trials.cli import main


class CatalogTests(unittest.TestCase):
    def test_snapshot_provenance_and_thresholds(self):
        result = find_catalog_skills()
        skills = result["matches"]
        self.assertEqual(result["stars_checked_on"], "2026-12-02")
        self.assertEqual(result["catalog_size"], 4)
        self.assertEqual(len(skills), result["catalog_size"])
        counts = [skill["stars"] for skill in skills]
        self.assertEqual(counts, sorted(counts, reverse=True))
        for skill in skills:
            self.assertRegex(skill["revision"], r"^[0-9a-f]{40}$")
            self.assertTrue(skill["source_url"].startswith(
                f"https://github.com/{skill['repository']}/blob/{skill['revision']}/"
            ))
            self.assertTrue(skill["source_url"].endswith("/SKILL.md"))
            self.assertEqual(skill["stars_source"], "https://api.github.com/repos/" + skill["repository"])
        self.assertEqual(find_catalog_skills("  ", counts[0])["matches"], skills[:1])
        self.assertEqual(find_catalog_skills(min_stars=counts[0] + 1)["matches"], [])
        self.assertEqual(find_catalog_skills("absent topic")["matches"], [])

    def test_cli_korean_topic_and_invalid_minimum(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["catalog", "엑셀 ANTHROPICS", "--min-stars", "10001"]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual([item["name"] for item in result["matches"]], ["xlsx"])
        self.assertIn("엑셀", output.getvalue())
        error = io.StringIO()
        with redirect_stderr(error):
            self.assertEqual(main(["catalog", "--min-stars", "-1"]), 2)
        self.assertIn("min_stars", json.loads(error.getvalue())["error"])


class CatalogMCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_tool_error_and_recovery_over_stdio(self):
        with TemporaryDirectory() as cwd:
            params = StdioServerParameters(
                command=sys.executable, args=["-B", "-m", "skill_trials", "serve"], cwd=cwd,
                env={"PYTHONPATH": str(Path(skill_trials.__file__).resolve().parents[1])},
            )
            with open(os.devnull, "w") as err:
                async with stdio_client(params, errlog=err) as (reader, writer):
                    async with ClientSession(reader, writer, read_timeout_seconds=10) as session:
                        await session.initialize()
                        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
                        tool = tools["find_catalog_skills"]
                        self.assertTrue(tool.annotations.read_only_hint)
                        self.assertFalse(tool.annotations.open_world_hint)
                        invalid = await session.call_tool(tool.name, {"min_stars": -1})
                        self.assertTrue(invalid.is_error)
                        reply = await session.call_tool(tool.name, {"query": "엑셀", "min_stars": 10001})
                        self.assertFalse(reply.is_error)
                        self.assertEqual(reply.structured_content, find_catalog_skills("엑셀", 10001))
