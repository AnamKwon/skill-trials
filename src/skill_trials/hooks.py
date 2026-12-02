"""Replay ordered JSON-stdin events against a trusted local command in a disposable project."""

import asyncio
import hashlib
import json
import ntpath
import os
from pathlib import Path, PureWindowsPath
import signal
import stat
import subprocess
import sys
import tempfile
from threading import Event
import time

from .checks import (
    MAX_BYTES,
    Invalid,
    _number,
    _object,
    fields,
    identifier,
    validate_value_check,
    value_problems,
)


def _reserved(part):
    if hasattr(ntpath, "isreserved"):
        return ntpath.isreserved(part)
    return PureWindowsPath(part).is_reserved()


def _relative(name):
    if (
        not isinstance(name, str)
        or not name
        or "\\" in name
        or ":" in name
        or any(ord(char) < 32 for char in name)
        or PureWindowsPath(name).drive
        or any(
            part in ("", ".", "..") or part.endswith((" ", ".")) or _reserved(part)
            for part in name.split("/")
        )
    ):
        raise Invalid("Use relative file names with plain path components")
    return Path(name)


def _json_bytes(value):
    try:
        return json.dumps(
            value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, UnicodeError, ValueError, RecursionError) as exc:
        raise Invalid("Hook plan must contain finite UTF-8 JSON data") from exc


def _integer(value):
    return isinstance(value, int) and not isinstance(value, bool)


def check_hook_plan(plan):
    if (
        not fields(plan, ("version", "files", "events"))
        or not _integer(plan["version"])
        or plan["version"] != 1
        or not isinstance(plan["files"], dict)
        or len(plan["files"]) > 64
        or not isinstance(plan["events"], list)
        or not 1 <= len(plan["events"]) <= 100
    ):
        raise Invalid("A version 1 hook plan needs a seed file map and 1 to 100 events")
    saved = _json_bytes(plan)
    if len(saved) > MAX_BYTES:
        raise Invalid("Hook plan exceeds 1 MiB")
    seeds = {_relative(name) for name in plan["files"]}
    if any(not isinstance(value, str) for value in plan["files"].values()):
        raise Invalid("Seed files must contain UTF-8 text")
    if any(seeds.intersection(path.parents) for path in seeds):
        raise Invalid("A seed file cannot also be a parent directory")
    ids = set()
    for index, event in enumerate(plan["events"], 1):
        if (
            not fields(event, ("id", "input", "expect"))
            or not identifier(event["id"])
            or event["id"] in ids
            or not isinstance(event["input"], dict)
        ):
            raise Invalid(
                f"Hook event {index} requires a unique id, input object and expect"
            )
        ids.add(event["id"])
        expect = event["expect"]
        if (
            not fields(expect, ("exit", "checks", "files"))
            or not _integer(expect["exit"])
            or not isinstance(expect["checks"], list)
            or len(expect["checks"]) > 64
            or not isinstance(expect["files"], dict)
            or len(expect["files"]) > 64
            or not (expect["checks"] or expect["files"])
        ):
            raise Invalid(
                f"Hook event {index} needs an exit code and at least one value or file check"
            )
        for check in expect["checks"]:
            validate_value_check(check, f"Invalid value check in hook event {index}")
        for name, expected in expect["files"].items():
            _relative(name)
            if expected == "unchanged" and name not in plan["files"]:
                raise Invalid(f"Unchanged requires a seed file in hook event {index}")
            if expected not in ("present", "absent", "unchanged"):
                raise Invalid(f"Invalid file expectation in hook event {index}")
    return hashlib.sha256(saved).hexdigest()


def _compare_seed(fd, info, seed):
    with os.fdopen(fd, "rb", buffering=0) as observed:
        if not os.path.samestat(info, os.fstat(fd)):
            return "unsupported"
        return "unchanged" if observed.read(len(seed) + 1) == seed else "changed"


def _file_state(root, name, seed=None):
    # Keep each POSIX lookup relative to an already-open directory.
    path = Path(name)
    try:
        if os.name == "posix":
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            directory = os.open(root, flags)
            try:
                for parent in path.parts[:-1]:
                    child = os.open(parent, flags, dir_fd=directory)
                    os.close(directory)
                    directory = child
                info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
                if seed is not None and stat.S_ISREG(info.st_mode):
                    fd = os.open(
                        path.name,
                        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                        dir_fd=directory,
                    )
                    return _compare_seed(fd, info, seed)
            finally:
                os.close(directory)
        else:
            current = root
            for component in path.parts:
                current /= component
                info = current.lstat()
                if (
                    getattr(info, "st_file_attributes", 0)
                    & stat.FILE_ATTRIBUTE_REPARSE_POINT
                ):
                    return "unsupported"
            if seed is not None and stat.S_ISREG(info.st_mode):
                return _compare_seed(
                    os.open(current, os.O_RDONLY | os.O_BINARY), info, seed
                )
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "unsupported"
    return "present" if stat.S_ISREG(info.st_mode) else "unsupported"


def _wait_child(child, timeout, stop):
    if stop is None:
        try:
            return child.wait(timeout=timeout), None
        except subprocess.TimeoutExpired:
            reason = "timeout"
    else:
        end = time.monotonic() + timeout
        while child.poll() is None:
            remaining = end - time.monotonic()
            if remaining <= 0:
                reason = "timeout"
                break
            if stop.wait(min(remaining, 0.025)):
                reason = "cancelled"
                break
        else:
            return child.returncode, None
    try:
        if os.name == "posix":
            os.killpg(child.pid, signal.SIGKILL)
        else:
            child.kill()
    except ProcessLookupError:
        pass
    child.wait()
    return None, reason


def _invoke(root, command, event_input, timeout, *, check_output, stop=None):
    # Temporary output bounds the amount read into memory even for a noisy hook.
    with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stdin:
        stdin.write(_json_bytes(event_input) + b"\n")
        stdin.seek(0)
        env = {**os.environ, "PWD": str(root), "CLAUDE_PROJECT_DIR": str(root)}
        try:
            child = subprocess.Popen(
                command,
                cwd=root,
                stdin=stdin,
                stdout=stdout if check_output else subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                env=env,
                start_new_session=(os.name == "posix"),
            )
        except OSError:
            return None, None, "start_failed"
        exit_code, error = _wait_child(child, timeout, stop)
        if error:
            return None, None, error

        if not check_output:
            return exit_code, None, None
        stdout.seek(0)
        raw = stdout.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return exit_code, None, "output_too_large"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return exit_code, None, "invalid_utf8"
    try:
        value = json.loads(
            text, object_pairs_hook=_object, parse_float=_number, parse_constant=_number
        )
    except ValueError:
        # Ignore the conventional final record separator, preserving other text.
        value = text.removesuffix("\n").removesuffix("\r")
    except RecursionError:
        return exit_code, None, "output_too_deep"
    return exit_code, value, None


def run_hook(
    plan: dict, command: list[str], *, timeout: float = 10, explain: bool = False
) -> dict:
    """Validate the whole plan, seed one project, then start a fresh child per event."""
    return _run_hook(plan, command, timeout, explain, None)


async def run_hook_async(plan, command, *, timeout):
    """Keep the registry slot until the hook process and its worker have stopped."""
    # Only the MCP adapter needs anyio. The standalone hook CLI is stdlib-only.
    import anyio

    stop = Event()
    worker = asyncio.get_running_loop().run_in_executor(
        None, _run_hook, plan, command, timeout, False, stop
    )
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        stop.set()
        # MCP uses a level-triggered cancel scope; the worker must complete its
        # process-group cleanup before the outer registry guard is released.
        with anyio.CancelScope(shield=True):
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
        worker.result()
        raise


def _run_hook(plan, command, timeout, explain, stop):
    digest = check_hook_plan(plan)
    if (
        not isinstance(command, list)
        or not command
        or not command[0]
        or any(not isinstance(arg, str) or "\0" in arg for arg in command)
    ):
        raise Invalid("Provide a trusted executable and literal arguments")
    if type(timeout) not in (float, int) or not 0 < timeout <= sys.float_info.max:
        raise Invalid("Hook timeout must be finite and positive")
    if not isinstance(explain, bool):
        raise Invalid("Hook explain must be a boolean")
    if os.path.dirname(command[0]):
        command = [os.path.abspath(command[0]), *command[1:]]
    rows = [
        {"id": event["id"], "status": "skipped", "problems": []}
        for event in plan["events"]
    ]
    receipt = {
        "format": "skill-trials/hook-receipt-v1",
        "status": "fail",
        "plan_sha256": digest,
        "events": rows,
    }
    with tempfile.TemporaryDirectory(prefix="skill-trials-hook-") as name:
        root = Path(name).resolve()
        for rel, content in plan["files"].items():
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as output:
                output.write(content.encode("utf-8"))
        for event, row in zip(plan["events"], rows):
            if stop is not None and stop.is_set():
                break
            expect = event["expect"]
            code, value, error = _invoke(
                root,
                command,
                event["input"],
                timeout,
                check_output=bool(expect["checks"]),
                stop=stop,
            )
            if code is not None:
                row["exit"] = code
            if error:
                row.update(status="error", problems=[{"code": error}])
                if error in {"start_failed", "timeout", "cancelled"}:
                    break
                continue
            problems = row["problems"]
            if code != expect["exit"]:
                problems.append({"code": "exit_mismatch"})
            problems.extend(value_problems(expect["checks"], value, explain=explain))
            for i, (rel, state) in enumerate(expect["files"].items(), 1):
                seed = (
                    plan["files"][rel].encode("utf-8") if state == "unchanged" else None
                )
                actual = _file_state(root, rel, seed)
                if actual != state:
                    issue = {
                        "code": (
                            "unsupported_file"
                            if actual == "unsupported"
                            else "file_mismatch"
                        ),
                        "check": i,
                    }
                    if explain:
                        issue.update(path=rel, expected=state, actual=actual)
                    problems.append(issue)
            row["status"] = "fail" if problems else "pass"
    if all(row["status"] == "pass" for row in rows):
        receipt["status"] = "pass"
    return receipt
