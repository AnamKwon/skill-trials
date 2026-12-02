"""Replay a small data-loss regression with the same plan against both versions."""

from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from .checks import check_plan, read_json
from .export import asset
from .trials import compare, run


async def demonstrate():
    target = str(Path(__file__).with_name("demo_server.py").resolve())
    with TemporaryDirectory(prefix="skill-trials-demo-") as tmp:
        directory = Path(tmp)
        plan_file = directory / "csv-preview.json"
        plan_file.write_bytes(asset("examples/csv-preview.json"))
        plan, digest = read_json(plan_file)
        check_plan(plan)
        receipts = {}
        for version in ("before", "after"):
            receipts[version] = await run(
                plan,
                digest,
                [sys.executable, "-B", target, version],
                cwd=directory,
                named_arguments=True,
                explain=True,
            )
    before = receipts["before"]
    issue = before["cases"][1]["problems"]
    detail = issue[0] if issue else {}
    difference = compare(before, receipts["after"])
    passed = (
        before["cases"][0]["status"] == "pass"
        and before["cases"][1]["status"] == "fail"
        and detail.get("code") == "value_mismatch"
        and detail.get("actual", {}).get("json") == "3"
        and difference["newly_passing"] == ["multiline-import"]
        and difference["after"] == "pass"
    )
    return {
        "status": "pass" if passed else "fail",
        "scenario": "multiline-csv-preview",
        "first_wrong_value": detail,
        "comparison": difference,
    }
