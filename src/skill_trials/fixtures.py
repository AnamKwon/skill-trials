"""Bind selected, immutable local test inputs by public label and content digest."""

import hashlib
import os
import re
from pathlib import Path
from stat import S_ISREG

from .checks import Invalid, fields, identifier


def fixture_paths(specs):
    paths = {}
    for spec in specs:
        name, separator, path = spec.partition("=")
        if not separator or not path or not identifier(name) or name in paths:
            raise Invalid("Use a unique fixture label followed by =PATH")
        if len(paths) >= 32:
            raise Invalid("A run supports at most 32 named fixtures")
        paths[name] = Path(path)
    return paths


def snapshot(paths):
    result = {}
    for name, path in paths.items():
        try:
            if not S_ISREG(path.stat().st_mode):
                raise Invalid(f"Fixture {name} must be a regular file")
            with path.open("rb") as stream:
                result[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        except OSError as exc:
            raise Invalid(f"Cannot read fixture {name}") from exc
    return result


def pin_specs(specs):
    pins = {}
    for spec in specs:
        index, separator, digest = spec.partition("=")
        if not separator or index in pins:
            raise Invalid("Use a unique argv INDEX=SHA256 for each file")
        pins[index] = digest
    return pins


def arg_index(key):
    return isinstance(key, str) and re.fullmatch(r"0|[1-9][0-9]{0,18}", key) is not None


def arg_pins(pins, command):
    if not isinstance(pins, dict):
        raise Invalid(
            "expect_arg_sha256 requires an object mapping argv indices to SHA-256"
        )
    result = {}
    for index, expected in pins.items():
        if not arg_index(index) or int(index) >= len(command):
            raise Invalid("Pinned argv index must select an existing literal argument")
        if not isinstance(expected, str) or not re.fullmatch(
            "[0-9a-fA-F]{64}", expected
        ):
            raise Invalid("Expected a 64-digit hexadecimal SHA-256")
        if index == "0" and not os.path.dirname(command[0]):
            raise Invalid("Pin argv[0] using an explicit executable path")
        result[index] = expected.lower()
    return result


def observe_args(records, paths, stage):
    """Read each actual argv path, including symlinks, without blocking on a FIFO."""
    for index, record in records.items():
        path = paths[index]
        try:
            if index == "0" and os.name == "nt":
                # The pinned SDK can append an executable extension even to an
                # explicit Windows path. Never attest a different launch target.
                from mcp.os.win32.utilities import get_windows_executable_command

                if os.path.normcase(
                    get_windows_executable_command(path)
                ) != os.path.normcase(path):
                    raise OSError("executable resolution selected an alternate file")
            with open(path, "rb", opener=_read_nonblocking) as stream:
                if not S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise OSError("not a regular file")
                record[stage] = hashlib.file_digest(stream, "sha256").hexdigest()
        except (OSError, ValueError):
            record[stage] = None
    return _arg_errors(records, stage)


def _arg_errors(records, stage):
    phase = "before_start" if stage == "before" else "after_exit"
    codes = {
        "arg_unreadable" if r[stage] is None else "arg_sha256_mismatch"
        for r in records.values()
        if r[stage] != r["expected"]
    }
    return [{"code": code, "phase": phase} for code in sorted(codes)]


def check_arg_receipt(records, statuses, errors):
    if not isinstance(records, dict):
        raise Invalid("Invalid argv file fingerprints")
    for index, entry in records.items():
        if (
            not arg_index(index)
            or not fields(entry, ("expected", "before", "after"))
            or not isinstance(entry["expected"], str)
            or any(
                not isinstance(v, str) or not re.fullmatch("[0-9a-f]{64}", v)
                for v in entry.values()
                if v is not None
            )
        ):
            raise Invalid("Invalid argv file fingerprint")
    expected = _arg_errors(records, "before")
    if expected:
        if any(e["after"] is not None for e in records.values()) or any(
            status != "skipped" for status in statuses
        ):
            raise Invalid("Failed argv preflight cannot contain executed results")
    else:
        expected = _arg_errors(records, "after")
    observed = [
        e for e in errors if e["code"] in ("arg_unreadable", "arg_sha256_mismatch")
    ]
    if sorted(observed, key=lambda e: e["code"]) != expected:
        raise Invalid("Argv file observations and run errors disagree")


def _read_nonblocking(path, flags):
    return os.open(
        path, flags | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
    )
