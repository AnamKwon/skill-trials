"""Host-selected local resources available to agents through a stdio MCP connection."""

import asyncio
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
import errno
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile

try:
    import fcntl
except ImportError:
    fcntl = None

from .checks import (
    MAX_BYTES,
    Invalid,
    _number,
    _object,
    check_plan,
    identifier,
    read_json,
)
from .fixtures import arg_pins
from .hooks import _relative, check_hook_plan, run_hook_async
from .portable import inspect_bundle
from .trials import run


def _path(base, value):
    if not isinstance(value, str) or not value or "\0" in value:
        raise Invalid("A registry path must be a non-empty local path")
    return (base / value).absolute()


def _named(value):
    if (
        not isinstance(value, dict)
        or len(value) > 32
        or not all(identifier(k) for k in value)
    ):
        raise Invalid("A registry map requires up to 32 unique public labels")
    return value


@dataclass(frozen=True)
class Target:
    path: Path
    digest: str
    command: tuple
    cwd: Path
    timeout: float
    named_arguments: bool
    fixtures: dict
    expect_arg_sha256: dict = field(default_factory=dict)


def _hook_bytes(base, relative):
    try:
        path = (base / relative).resolve(strict=True)
        if not path.is_relative_to(base) or not path.is_file():
            raise Invalid(
                "Hook assets must be regular files inside the registry directory"
            )
        flags = (
            os.O_RDONLY
            | getattr(os, "O_NONBLOCK", 0)
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0)
        )
        with os.fdopen(os.open(path, flags), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise Invalid("Hook assets must be regular files")
            data = stream.read(MAX_BYTES + 1)
    except (OSError, RuntimeError):
        raise Invalid("Registered hook asset is unavailable") from None
    if len(data) > MAX_BYTES:
        raise Invalid("Registered hook assets must be at most 1 MiB")
    return data


@dataclass(frozen=True)
class RegisteredHook:
    base: Path
    plan_path: Path
    plan_digest: bytes
    script_path: Path
    script_digest: bytes
    plan: dict
    interpreter: tuple
    timeout: float

    @classmethod
    def load(cls, base, entry):
        if (
            not isinstance(entry, dict)
            or not {"plan", "script"} <= entry.keys()
            or entry.keys() - {"plan", "script", "interpreter", "timeout"}
        ):
            raise Invalid("A registered hook needs a plan and a script")
        timeout = entry.get("timeout", 10)
        if type(timeout) not in (float, int) or not 0 < timeout <= 60:
            raise Invalid("Hook timeout must be positive and at most 60 seconds")
        kind = entry.get("interpreter", "python")
        if kind == "python":
            command = (sys.executable, "-IB")
        elif kind == "bash":
            bash = shutil.which("bash")
            if not bash:
                raise Invalid(
                    "Registered hook requires a Bash executable on the host PATH"
                )
            command = (os.path.abspath(bash), "--noprofile", "--norc", "--")
        else:
            raise Invalid("Hook interpreter must be python or bash")
        plan_path = _relative(entry["plan"])
        script_path = _relative(entry["script"])
        raw = _hook_bytes(base, plan_path)
        try:
            plan = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_object,
                parse_float=_number,
                parse_constant=_number,
            )
        except (ValueError, RecursionError):
            raise Invalid("Registered hook plan must be valid UTF-8 JSON") from None
        check_hook_plan(plan)
        return cls(
            base,
            plan_path,
            hashlib.sha256(raw).digest(),
            script_path,
            hashlib.sha256(_hook_bytes(base, script_path)).digest(),
            plan,
            command,
            timeout,
        )

    async def replay(self):
        if (
            hashlib.sha256(_hook_bytes(self.base, self.plan_path)).digest()
            != self.plan_digest
        ):
            raise Invalid(
                "Registered hook plan changed; review it and restart the host"
            )
        script = _hook_bytes(self.base, self.script_path)
        if hashlib.sha256(script).digest() != self.script_digest:
            raise Invalid(
                "Registered hook script changed; review it and restart the host"
            )
        with tempfile.TemporaryDirectory(
            prefix="skill-trials-hook-script-"
        ) as directory:
            path = Path(directory) / self.script_path.name
            path.write_bytes(script)
            return await run_hook_async(
                self.plan, [*self.interpreter, str(path)], timeout=self.timeout
            )


@contextmanager
def _lock_descriptor(path, *, create=False):
    if not hasattr(fcntl, "flock") or not hasattr(os, "O_NOFOLLOW"):
        raise Invalid("lock_file requires POSIX flock and O_NOFOLLOW support")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_NOCTTY", 0)
    fd = None
    try:
        try:
            if create:
                try:
                    fd = os.open(path, flags | os.O_CREAT | os.O_EXCL, 0o600)
                except FileExistsError:
                    pass
                else:
                    os.fchmod(fd, 0o600)
            if fd is None:
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise Invalid("lock_file must be a regular file")
                fd = os.open(path, flags)
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise Invalid("lock_file must be a regular file")
        except OSError as exc:
            raise Invalid("Unable to open the registry lock_file") from exc
        # Python's os.open returns a non-inheritable descriptor. Its final close
        # releases the flock after the nested target and its session have exited.
        yield fd, (info.st_dev, info.st_ino)
    finally:
        if fd is not None:
            os.close(fd)


class Registry:
    def __init__(self, bundles, trials, lock_file=None, *, hooks=None):
        self.bundles = bundles
        self.trials = trials
        self.hooks = hooks or {}
        self.busy = asyncio.Lock()
        self.lock_file = lock_file
        if lock_file is not None:
            with _lock_descriptor(lock_file, create=True) as (_, identity):
                self._lock_identity = identity

    @contextmanager
    def _shared_lock(self):
        if self.lock_file is None:
            yield
            return
        with _lock_descriptor(self.lock_file) as (fd, identity):
            if identity != self._lock_identity:
                raise Invalid(
                    "Registry lock_file changed; review it and restart the host"
                )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                if exc.errno in (errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK):
                    raise Invalid("Another registered trial is running") from exc
                raise Invalid("Unable to acquire the registry lock_file") from exc
            yield

    def inspect(self, label):
        if label not in self.bundles:
            raise Invalid("Unknown registered bundle")
        return inspect_bundle(self.bundles[label])

    @asynccontextmanager
    async def _active(self):
        if self.busy.locked():
            raise Invalid("Another registered trial is running")
        async with self.busy:
            with self._shared_lock():
                yield

    async def replay_hook(self, label):
        if label not in self.hooks:
            raise Invalid("Unknown registered hook")
        async with self._active():
            return await self.hooks[label].replay()

    async def replay(self, label):
        if label not in self.trials:
            raise Invalid("Unknown registered trial")
        async with self._active():
            target = self.trials[label]
            try:
                plan, digest = read_json(target.path)
            except OSError as exc:
                raise Invalid("Registered trial plan is unavailable") from exc
            if digest != target.digest:
                raise Invalid(
                    "Registered trial plan changed; review it and restart the host"
                )
            return await run(
                plan,
                digest,
                target.command,
                cwd=target.cwd,
                timeout=target.timeout,
                named_arguments=target.named_arguments,
                fixtures=target.fixtures,
                expect_arg_sha256=target.expect_arg_sha256,
            )


def load_registry(path):
    path = Path(path).absolute()
    data, _ = read_json(path)
    required = {"version", "bundles", "trials"}
    if (
        not isinstance(data, dict)
        or not required <= data.keys()
        or data.keys() - required - {"lock_file", "hooks"}
        or type(data["version"]) is not int
        or data["version"] != 1
    ):
        raise Invalid("Expected a version 1 registry with bundles and trials")
    base = path.parent
    bundles = {name: _path(base, p) for name, p in _named(data["bundles"]).items()}
    if not all(p.is_dir() for p in bundles.values()):
        raise Invalid("Every registered bundle must be a local directory")
    trials = {}
    for name, entry in _named(data["trials"]).items():
        if (
            not isinstance(entry, dict)
            or not {"plan", "command"} <= entry.keys()
            or entry.keys()
            - {
                "plan",
                "command",
                "cwd",
                "timeout",
                "named_arguments",
                "fixtures",
                "expect_arg_sha256",
            }
        ):
            raise Invalid(f"Invalid settings for registered trial {name}")
        command = entry["command"]
        if (
            not isinstance(command, list)
            or not 1 <= len(command) <= 128
            or any(not isinstance(arg, str) or "\0" in arg for arg in command)
            or not command[0]
        ):
            raise Invalid(f"Trial {name} requires a literal command and arguments")
        cwd = _path(base, entry.get("cwd", "."))
        if not cwd.is_dir():
            raise Invalid(f"Working directory for trial {name} is unavailable")
        program = (
            str(_path(cwd, command[0])) if os.path.dirname(command[0]) else command[0]
        )
        timeout, named = entry.get("timeout", 10), entry.get("named_arguments", False)
        if (
            type(timeout) not in (float, int)
            or not 0 < timeout <= 60
            or type(named) is not bool
        ):
            raise Invalid(
                f"Trial {name} requires a positive timeout up to 60s and a boolean named_arguments"
            )
        plan_path = _path(base, entry["plan"])
        plan, digest = read_json(plan_path)
        check_plan(plan)
        fixtures = {
            k: _path(base, p) for k, p in _named(entry.get("fixtures", {})).items()
        }
        trials[name] = Target(
            plan_path,
            digest,
            (program, *command[1:]),
            cwd,
            timeout,
            named,
            fixtures,
            arg_pins(entry.get("expect_arg_sha256", {}), command),
        )
    lock_file = _path(base, data["lock_file"]) if "lock_file" in data else None
    hooks = {
        name: RegisteredHook.load(base.resolve(), entry)
        for name, entry in _named(data.get("hooks", {})).items()
    }
    return Registry(bundles, trials, lock_file, hooks=hooks)
