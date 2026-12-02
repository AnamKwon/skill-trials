import csv
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import skill_trials


EXAMPLES = Path(__file__).resolve().parents[1] / "examples/work"
IMPORT_PATH = str(Path(skill_trials.__file__).resolve().parents[1])
COUNTS = {"added": 1, "removed": 1, "changed": 1, "unchanged": 1}


def csv_rows(text):
    return list(csv.DictReader(io.StringIO(text, newline="")))


def calendar_lines(ics):
    # The published example and a new export have different creation timestamps.
    return [
        "DTSTAMP" if re.fullmatch(r"DTSTAMP:\d{8}T\d{6}Z", line) else line
        for line in ics.splitlines()
    ]


class WorkCommandTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)

    def run_cli(self, *args):
        return subprocess.run(
            [sys.executable, "-B", "-m", "skill_trials", *args],
            cwd=self.cwd,
            env={**os.environ, "PYTHONPATH": IMPORT_PATH},
            text=True,
            capture_output=True,
            timeout=20,
        )

    def assert_export(self, args, output):
        result = self.run_cli(*args, "-o", output)
        self.assertEqual(result.returncode, 0, result.stderr)
        summary = json.loads(result.stdout)
        self.assertEqual(summary.pop("output"), output)
        path = self.cwd / output
        data = path.read_bytes()
        repeated = self.run_cli(*args, "-o", output)
        self.assertEqual(repeated.returncode, 2)
        self.assertIn("already exists", json.loads(repeated.stderr)["error"])
        self.assertEqual(path.read_bytes(), data)
        return summary, data.decode("utf-8")

    def test_reconcile_exports_preserve_order_ids_and_multiline_fields(self):
        args = [
            "reconcile",
            EXAMPLES / "orders-before.csv",
            EXAMPLES / "orders-after.csv",
            "--key",
            "주문번호",
        ]
        summary, changes = self.assert_export(args, "changes.csv")
        self.assertEqual(summary, {"before_rows": 3, "after_rows": 3, **COUNTS})
        rows = csv_rows(changes)
        self.assertEqual(
            [(r["change"], r["key:주문번호"]) for r in rows],
            [("changed", "001"), ("removed", "004"), ("added", "003")],
        )
        self.assertEqual(
            (rows[0]["before:금액"], rows[0]["after:금액"]), ("10000", "10500")
        )
        self.assertEqual(rows[0]["after:메모"], "로비\n수령")
        self.assertEqual(
            rows, csv_rows((EXAMPLES / "order-changes.csv").read_text("utf-8"))
        )

    def test_meeting_exports_confirmed_and_unassigned_actions(self):
        args = [
            "action-tracker",
            EXAMPLES / "meeting.md",
            EXAMPLES / "actions.json",
            "--language",
            "ko",
        ]
        for fmt, output in [("csv", "action-list.csv"), ("markdown", "action-list.md")]:
            with self.subTest(fmt=fmt):
                summary, result = self.assert_export([*args, "--format", fmt], output)
                self.assertEqual(
                    summary,
                    {"action_count": 2, "unassigned_count": 1, "undated_count": 1},
                )
                reference = (EXAMPLES / output).read_text("utf-8")
                if fmt == "csv":
                    rows = csv_rows(result)
                    self.assertEqual(rows, csv_rows(reference))
                    self.assertEqual(
                        [(r["owner"], r["due"]) for r in rows],
                        [("수진", "2월 12일"), ("", "")],
                    )
                else:
                    self.assertEqual(result, reference)
                    self.assertIn("| 배포 공지 준비 | 담당 미정 | 기한 미정 |", result)
                    self.assertNotIn("설문", result)

    def test_calendar_exports_timed_and_all_day_events(self):
        summary, result = self.assert_export(
            ["calendar", EXAMPLES / "schedule.json"], "team.ics"
        )
        self.assertEqual(summary, {"events": 2})
        self.assertNotIn("\n", result.replace("\r\n", ""))
        lines = calendar_lines(result)
        self.assertEqual(lines.count("DTSTAMP"), 2)
        self.assertIn("DTSTART:20270212T010000Z", lines)
        self.assertIn("DTEND;VALUE=DATE:20270216", lines)
        self.assertEqual(
            lines, calendar_lines((EXAMPLES / "team-calendar.ics").read_text("utf-8"))
        )

    def test_invalid_inputs_leave_no_output(self):
        actions = json.loads((EXAMPLES / "actions.json").read_text("utf-8"))
        actions[0]["owner"] = "미확인"
        (self.cwd / "bad-actions.json").write_text(json.dumps(actions), "utf-8")
        events = json.loads((EXAMPLES / "schedule.json").read_text("utf-8"))
        events[0]["start"] = "2027-02-12T10:00:00"
        (self.cwd / "bad-events.json").write_text(json.dumps(events), "utf-8")
        for args in (
            ["action-tracker", EXAMPLES / "meeting.md", "bad-actions.json"],
            ["calendar", "bad-events.json"],
            [
                "reconcile",
                EXAMPLES / "orders-before.csv",
                EXAMPLES / "orders-after.csv",
                "--key",
                "없는열",
            ],
        ):
            with self.subTest(command=args[0]):
                output = self.cwd / (args[0] + ".out")
                result = self.run_cli(*args, "-o", output)
                self.assertEqual(result.returncode, 2)
                self.assertTrue(json.loads(result.stderr)["error"])
                self.assertFalse(output.exists())


class WorkToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_work_examples_through_one_stdio_session(self):
        with TemporaryDirectory() as cwd, open(os.devnull, "w") as err:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-B", "-m", "skill_trials", "serve"],
                cwd=cwd,
                env={"PYTHONPATH": IMPORT_PATH},
            )
            async with stdio_client(params, errlog=err) as (reader, writer):
                async with ClientSession(
                    reader, writer, read_timeout_seconds=10
                ) as session:
                    await session.initialize()

                    async def call(name, **arguments):
                        response = await session.call_tool(name, arguments)
                        self.assertFalse(response.is_error, response.content)
                        return response.structured_content

                    tracker = await call(
                        "build_action_tracker",
                        transcript=(EXAMPLES / "meeting.md").read_text("utf-8"),
                        actions=json.loads(
                            (EXAMPLES / "actions.json").read_text("utf-8")
                        ),
                        language="ko",
                    )
                    self.assertEqual(
                        tracker["markdown"],
                        (EXAMPLES / "action-list.md").read_text("utf-8"),
                    )
                    calendar = await call(
                        "build_calendar_file",
                        events=json.loads(
                            (EXAMPLES / "schedule.json").read_text("utf-8")
                        ),
                    )
                    self.assertEqual(
                        calendar_lines(calendar["ics_text"]),
                        calendar_lines(
                            (EXAMPLES / "team-calendar.ics").read_text("utf-8")
                        ),
                    )
                    changes = await call(
                        "reconcile_csv_exports",
                        before_csv=(EXAMPLES / "orders-before.csv").read_text("utf-8"),
                        after_csv=(EXAMPLES / "orders-after.csv").read_text("utf-8"),
                        key_columns=["주문번호"],
                    )
                    self.assertEqual(changes["counts"], COUNTS)
                    self.assertEqual(
                        csv_rows(changes["discrepancy_csv"]),
                        csv_rows((EXAMPLES / "order-changes.csv").read_text("utf-8")),
                    )
