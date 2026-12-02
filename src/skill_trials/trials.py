"""Record outcomes without including arguments, returned values or subprocess output."""

import os
import re

from .fixtures import arg_pins, check_arg_receipt, observe_args, snapshot
from .arguments import argument_problems
from .checks import RPC_ERRORS, Invalid, fields, grade, identifier
from .runtime import RuntimeFailure, connect

FORMAT = "skill-trials/receipt-v1"
HOOK_FORMAT = "skill-trials/hook-receipt-v1"
STATUSES = ("pass", "fail", "error", "skipped")


async def _execute_cases(client, rows, cases, explain):
    for row, case in zip(rows, cases):
        try:
            reply = await client.call(case["tool"], case["arguments"])
        except RuntimeFailure as exc:
            if exc.phase == "call" and exc.rpc_code in RPC_ERRORS:
                matches = case["expect"].get("rpc_error") == exc.rpc_code
                row.update(
                    status="pass" if matches else "fail",
                    rpc_error=exc.rpc_code,
                    problems=[] if matches else [{"code": "unexpected_rpc_error"}],
                )
                continue
            row.update(
                status="error",
                problems=[{"code": exc.code, "phase": exc.phase}],
            )
            if exc.code == "tool_not_found":
                continue
            break
        problems = grade(case["expect"], reply, explain=explain)
        row.update(
            status="fail" if problems else "pass",
            problems=problems,
            is_error=reply.is_error,
            source=reply.source,
        )


async def run(
    plan,
    digest,
    command,
    *,
    cwd=None,
    timeout=10.0,
    named_arguments=False,
    fixtures=None,
    expect_arg_sha256=None,
    explain=False,
):
    fixtures = fixtures or {}
    initial = snapshot(fixtures)
    rows = [
        {"id": case["id"], "status": "skipped", "problems": []}
        for case in plan["cases"]
    ]
    receipt = {
        "format": FORMAT,
        "plan_sha256": digest,
        "status": "fail",
        "cases": rows,
        "connection": {},
        "errors": [],
        "named_arguments": named_arguments,
        "fixtures": initial,
        "includes_failure_values": explain,
    }
    pins = arg_pins({} if expect_arg_sha256 is None else expect_arg_sha256, command)
    if pins:
        # Preserve literal path components (including symlinks followed by "..").
        base = os.path.join(os.getcwd(), cwd or "")
        paths = {i: os.path.join(base, command[int(i)]) for i in pins}
        records = {
            i: {"expected": v, "before": None, "after": None} for i, v in pins.items()
        }
        receipt["arg_sha256"] = records
        receipt["errors"].extend(observe_args(records, paths, "before"))
        if receipt["errors"]:
            return receipt
        if "0" in pins:
            command = [paths["0"], *command[1:]]
    try:
        async with connect(command, cwd=cwd, timeout=timeout) as client:
            receipt["connection"] = {
                "server": client.server_name,
                "version": client.server_version,
                "protocol": client.protocol_version,
                "tools": len(client.tools),
            }
            if named_arguments:
                for row, case in zip(rows, plan["cases"]):
                    problems = argument_problems(case, client.input_schemas)
                    if problems:
                        row.update(status="error", problems=problems)
            if not any(row["problems"] for row in rows):
                await _execute_cases(client, rows, plan["cases"], explain)
    except RuntimeFailure as exc:
        receipt["errors"].append({"code": exc.code, "phase": exc.phase})
    if pins:
        receipt["errors"].extend(observe_args(records, paths, "after"))
    try:
        if snapshot(fixtures) != initial:
            receipt["errors"].append(
                {"code": "fixture_changed", "phase": "verify_inputs"}
            )
    except Invalid:
        receipt["errors"].append(
            {"code": "fixture_unreadable", "phase": "verify_inputs"}
        )
    if not receipt["errors"] and all(row["status"] == "pass" for row in rows):
        receipt["status"] = "pass"
    return receipt


def checked_rows(receipt):
    if not isinstance(receipt, dict) or receipt.get("format") not in (
        FORMAT,
        HOOK_FORMAT,
    ):
        raise Invalid("Expected a version 1 Skill Trials receipt")
    hook = receipt["format"] == HOOK_FORMAT
    records = receipt.get("events" if hook else "cases")
    errors = [] if hook else receipt.get("errors")
    if (
        not isinstance(receipt.get("plan_sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", receipt["plan_sha256"])
        or not isinstance(records, list)
        or not 1 <= len(records) <= 100
        or not isinstance(errors, list)
    ):
        raise Invalid("Expected a version 1 Skill Trials receipt")
    for error in errors:
        if (
            not fields(error, ("code", "phase"))
            or not identifier(error["code"])
            or not identifier(error["phase"])
        ):
            raise Invalid("Receipt contains an invalid run error")
    fixtures = receipt.get("fixtures", {})
    if (
        not isinstance(fixtures, dict)
        or len(fixtures) > 32
        or any(
            not identifier(k)
            or not isinstance(v, str)
            or not re.fullmatch("[0-9a-f]{64}", v)
            for k, v in fixtures.items()
        )
    ):
        raise Invalid("Invalid fixture fingerprints")
    rows = {}
    for row in records:
        if (
            not isinstance(row, dict)
            or not identifier(row.get("id"))
            or row["id"] in rows
            or row.get("status") not in STATUSES
        ):
            raise Invalid("Receipt contains an invalid or duplicate case")
        status = row["status"]
        problems = row.get("problems")
        if (
            not isinstance(problems, list)
            or any(
                not isinstance(p, dict) or not identifier(p.get("code"))
                for p in problems
            )
            or bool(problems) != (status in ("fail", "error"))
        ):
            raise Invalid("Case status is inconsistent with its recorded problems")
        if hook:
            if (
                ("exit" in row and type(row["exit"]) is not int)
                or (status in ("pass", "fail") and "exit" not in row)
                or (status == "skipped" and "exit" in row)
            ):
                raise Invalid("Hook event has an inconsistent exit code")
        elif status in ("pass", "fail"):
            if "rpc_error" in row:
                if (
                    type(row["rpc_error"]) is not int
                    or row["rpc_error"] not in RPC_ERRORS
                ):
                    raise Invalid("Case contains an unsupported JSON-RPC error code")
            elif type(row.get("is_error")) is not bool or row.get("source") not in (
                "structured",
                "json_text",
                "text",
                "content",
            ):
                raise Invalid("Evaluated case is missing its observed reply type")
        rows[row["id"]] = status
    if "arg_sha256" in receipt:
        if hook:
            raise Invalid("Hook receipt cannot carry argv file observations")
        check_arg_receipt(receipt["arg_sha256"], rows.values(), errors)
    observed = (
        "pass" if not errors and all(s == "pass" for s in rows.values()) else "fail"
    )
    if receipt.get("status") != observed:
        raise Invalid(
            "Overall status is inconsistent with receipt cases and connection errors"
        )
    return rows


def compare(before, after):
    old, new = checked_rows(before), checked_rows(after)
    if before["format"] != after["format"]:
        raise Invalid("Comparison requires two receipts of the same kind")
    if before["plan_sha256"] != after["plan_sha256"] or list(old) != list(new):
        raise Invalid("Comparison requires the same plan digest and ordered IDs")
    if before.get("fixtures", {}) != after.get("fixtures", {}):
        raise Invalid(
            "Comparison requires identical registered fixture labels and contents"
        )
    changes = [
        {"id": key, "before": old[key], "after": new[key]}
        for key in old
        if old[key] != new[key]
    ]
    hook = before["format"] == HOOK_FORMAT
    result = {
        "format": "skill-trials/hook-comparison-v1"
        if hook
        else "skill-trials/comparison-v1",
        "plan_sha256": before["plan_sha256"],
        "before": before["status"],
        "after": after["status"],
        "changes": changes,
        "newly_passing": [
            key for key in old if old[key] != "pass" and new[key] == "pass"
        ],
        "regressions": [
            key for key in old if old[key] == "pass" and new[key] != "pass"
        ],
        "still_unverified": [key for key in new if new[key] in ("error", "skipped")],
    }
    if "arg_sha256" in before or "arg_sha256" in after:
        old_args, new_args = before.get("arg_sha256", {}), after.get("arg_sha256", {})
        result["arg_sha256_changes"] = [
            {"index": int(i), "before": old_args.get(i), "after": new_args.get(i)}
            for i in sorted(old_args.keys() | new_args.keys(), key=int)
            if old_args.get(i) != new_args.get(i)
        ]
    if not hook:
        result.update(
            before_errors=before["errors"],
            after_errors=after["errors"],
            named_argument_policy_changed=before.get("named_arguments", False)
            != after.get("named_arguments", False),
        )
    return result
