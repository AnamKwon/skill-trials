"""Validate small, data-only trial plans and evaluate observable JSON results."""

import hashlib
import json
import math
import re
from pathlib import Path

MAX_BYTES = 1_048_576
RPC_ERRORS = (-32601, -32602, -32603)
TOOL_NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}\Z")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,79}\Z")


class Invalid(ValueError):
    """A user input is outside the supported format."""


def _object(pairs):
    values = dict(pairs)
    if len(values) != len(pairs):
        raise Invalid("Duplicate JSON object key")
    return values


def _number(token):
    number = float(token)
    if not math.isfinite(number):
        raise Invalid("Number exceeds the supported finite range")
    return number


def read_json(path: Path, *, max_bytes=MAX_BYTES):
    with path.open("rb") as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise Invalid(f"Input exceeds {max_bytes} bytes")
    try:
        data = json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=_object,
            parse_float=_number,
            parse_constant=_number,
        )
    except (ValueError, RecursionError) as exc:
        raise Invalid(
            "Expected a valid, finite UTF-8 JSON document with unique keys"
        ) from exc
    return data, hashlib.sha256(raw).hexdigest()


def identifier(value):
    return isinstance(value, str) and bool(ID.fullmatch(value))


def fields(value, required):
    return isinstance(value, dict) and set(value) == set(required)


def _finite_number(value):
    # Integers remain exact even beyond the finite range of a float.
    if isinstance(value, int):
        return not isinstance(value, bool)
    return isinstance(value, float) and math.isfinite(value)


def validate_value_check(check, invalid_shape):
    if isinstance(check, dict) and "range" in check:
        if not fields(check, ("pointer", "range")):
            raise Invalid("A range check requires exactly pointer and range")
        bounds = check["range"]
        if (
            not isinstance(bounds, dict)
            or not bounds
            or bounds.keys() - {"min", "max"}
            or not all(_finite_number(value) for value in bounds.values())
        ):
            raise Invalid(
                "A range requires at least one finite numeric min or max bound"
            )
        if "min" in bounds and "max" in bounds and bounds["min"] > bounds["max"]:
            raise Invalid("Range min cannot exceed max")
    elif not fields(check, ("pointer", "equals")):
        raise Invalid(invalid_shape)
    parts(check["pointer"])


def check_plan(plan):
    if (
        not fields(plan, ("version", "cases"))
        or type(plan["version"]) is not int
        or plan["version"] != 1
        or not isinstance(plan["cases"], list)
        or not 1 <= len(plan["cases"]) <= 100
    ):
        raise Invalid("A version 1 plan requires 1 to 100 cases")
    ids = set()
    for index, case in enumerate(plan["cases"], start=1):
        if (
            not fields(case, ("id", "tool", "arguments", "expect"))
            or not identifier(case["id"])
            or case["id"] in ids
            or not isinstance(case["tool"], str)
            or not TOOL_NAME.fullmatch(case["tool"])
            or not isinstance(case["arguments"], dict)
        ):
            raise Invalid(
                f"Case {index} requires a unique id, tool, arguments and expect"
            )
        ids.add(case["id"])
        expect = case["expect"]
        if fields(expect, ("rpc_error",)):
            if (
                type(expect["rpc_error"]) is not int
                or expect["rpc_error"] not in RPC_ERRORS
            ):
                raise Invalid(f"Case {index} needs a supported JSON-RPC error code")
            continue
        if (
            not fields(expect, ("is_error", "checks"))
            or type(expect["is_error"]) is not bool
            or not isinstance(expect["checks"], list)
            or len(expect["checks"]) > 64
            or (not expect["is_error"] and not expect["checks"])
        ):
            raise Invalid(
                f"Case {index} requires is_error and checks; success needs a value check"
            )
        for check in expect["checks"]:
            validate_value_check(
                check,
                f"Value check in case {index} requires pointer (a JSON Pointer string) and equals (the expected value)",
            )
    return plan


def parts(pointer):
    if not isinstance(pointer, str) or len(pointer) > 2048:
        raise Invalid("Expected a JSON Pointer of at most 2048 characters")
    if pointer == "":
        return []
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        raise Invalid("Invalid JSON Pointer syntax")
    return [
        token.replace("~1", "/").replace("~0", "~") for token in pointer[1:].split("/")
    ]


_MISSING = object()


def lookup(value, pointer):
    for token in parts(pointer):
        if isinstance(value, dict) and token in value:
            value = value[token]
        elif (
            isinstance(value, list)
            and re.fullmatch(r"0|[1-9][0-9]*", token)
            and len(token) <= len(str(len(value)))
            and int(token) < len(value)
        ):
            value = value[int(token)]
        else:
            return _MISSING
    return value


def same(left, right):
    # JSON booleans and numbers are distinct even when nested in an object or array.
    if type(left) is not type(right):
        return (
            type(left) in (int, float) and type(right) in (int, float) and left == right
        )
    if isinstance(left, list):
        return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(
            same(left[k], right[k]) for k in left
        )
    return left == right


def preview(value):
    """Bound opt-in diagnostics; very deep results still yield a usable failure."""
    try:
        rendered = json.dumps(value, ensure_ascii=True, allow_nan=False)
    except (RecursionError, ValueError):
        return {"available": False}
    return {"json": rendered[:512], "truncated": len(rendered) > 512}


def value_problems(checks, result, *, explain=False):
    problems = []
    for index, check in enumerate(checks, start=1):
        value = lookup(result, check["pointer"])
        if value is _MISSING:
            code = "missing_pointer"
        elif "range" in check:
            bounds = check["range"]
            if not _finite_number(value):
                code = "expected_number"
            elif ("min" in bounds and value < bounds["min"]) or (
                "max" in bounds and value > bounds["max"]
            ):
                code = "out_of_range"
            else:
                continue
        elif same(value, check["equals"]):
            continue
        else:
            code = "value_mismatch"
        issue = {"code": code, "check": index}
        if explain:
            expected = check["range"] if "range" in check else check["equals"]
            issue.update(pointer=check["pointer"], expected=preview(expected))
            if value is not _MISSING:
                issue["actual"] = preview(value)
        problems.append(issue)
    return problems


def grade(expect, reply, *, explain=False):
    if "rpc_error" in expect:
        return [{"code": "expected_rpc_error"}]
    problems = []
    if reply.is_error != expect["is_error"]:
        problems.append({"code": "unexpected_error_flag"})
    problems.extend(value_problems(expect["checks"], reply.value, explain=explain))
    return problems
