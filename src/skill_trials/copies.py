"""Compare the contents of two local bundle directories without following links."""

import hashlib
import os
from pathlib import Path
import stat

_MAX_ENTRIES = 8192
_MAX_BYTES = 256 * 1024 * 1024
_MAX_DEPTH = 48
_MAX_PATH_BYTES = 4096
_MAX_DETAILS = 100
_CHUNK = 128 * 1024


class _Incomplete(Exception):
    def __init__(self, code, path):
        self.code = code
        self.path = path


def _identity(info):
    # Exclude access time; the comparison itself can update it.
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _unchanged(before, after, path):
    if _identity(before) != _identity(after):
        raise _Incomplete("changed_during_scan", path)


class _Snapshot:
    def __init__(self):
        self.entries = {}
        self.count = 0
        self.bytes = 0

    def file(self, parent, name, path, info):
        if info.st_size > _MAX_BYTES - self.bytes:
            raise _Incomplete("byte_limit", path)
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(name, flags, dir_fd=parent)
        try:
            _unchanged(info, os.fstat(fd), path)
            digest = hashlib.sha256()
            remaining = info.st_size
            while remaining:
                chunk = os.read(fd, min(remaining, _CHUNK))
                if not chunk:
                    raise _Incomplete("changed_during_scan", path)
                self.bytes += len(chunk)
                remaining -= len(chunk)
                digest.update(chunk)
            _unchanged(info, os.fstat(fd), path)
            return ("file", digest.digest(), info.st_mode & 0o111)
        finally:
            os.close(fd)

    def directory(self, fd, prefix, depth):
        initial = os.fstat(fd)
        with os.scandir(fd) as children:
            for child in children:
                path = f"{prefix}/{child.name}" if prefix else child.name
                if self.count >= _MAX_ENTRIES:
                    raise _Incomplete("entry_limit", prefix or ".")
                if len(os.fsencode(path)) > _MAX_PATH_BYTES:
                    raise _Incomplete("path_limit", prefix or ".")
                self.count += 1
                try:
                    self.entry(fd, child.name, path, depth)
                except OSError:
                    raise _Incomplete("unreadable", path) from None
        _unchanged(initial, os.fstat(fd), prefix or ".")

    def entry(self, fd, name, path, depth):
        before = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISLNK(before.st_mode):
            text = os.fsencode(os.readlink(name, dir_fd=fd))
            if len(text) > _MAX_BYTES - self.bytes:
                raise _Incomplete("byte_limit", path)
            self.bytes += len(text)
            value = ("symlink", hashlib.sha256(text).digest())
        elif stat.S_ISREG(before.st_mode):
            value = self.file(fd, name, path, before)
        elif stat.S_ISDIR(before.st_mode):
            if depth >= _MAX_DEPTH:
                raise _Incomplete("depth_limit", path)
            subdir = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            try:
                _unchanged(before, os.fstat(subdir), path)
                self.directory(subdir, path, depth + 1)
            finally:
                os.close(subdir)
            value = ("directory",)
        else:
            raise _Incomplete("unsupported_entry", path)
        _unchanged(before, os.stat(name, dir_fd=fd, follow_symlinks=False), path)
        self.entries[path] = value

    def load(self, root):
        # When the platform lacks descriptor-relative traversal, return review
        # instead of degrading to a check-then-open operation through symlinks.
        if (
            not hasattr(os, "O_NOFOLLOW")
            or not hasattr(os, "O_DIRECTORY")
            or os.scandir not in os.supports_fd
            or not {os.open, os.readlink, os.stat} <= os.supports_dir_fd
        ):
            raise _Incomplete("unsupported_platform", ".")
        info = os.lstat(root)
        if not stat.S_ISDIR(info.st_mode):
            raise _Incomplete("root_not_directory", ".")
        fd = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            _unchanged(info, os.fstat(fd), ".")
            self.directory(fd, "", 0)
            _unchanged(info, os.lstat(root), ".")
        finally:
            os.close(fd)


def compare_bundles(reference: Path, candidate: Path) -> dict:
    """Compare relative names, types, file bytes/execute bits and link text.

    All entries count, including empty directories and cache files. Ownership,
    non-execute permissions, timestamps and extended attributes are excluded.
    A failed or capped scan returns review without guessing at differences.
    """
    limits = {
        "entries_per_tree": _MAX_ENTRIES,
        "bytes_per_tree": _MAX_BYTES,
        "depth": _MAX_DEPTH,
        "path_bytes": _MAX_PATH_BYTES,
        "difference_details": _MAX_DETAILS,
    }
    original, copy = _Snapshot(), _Snapshot()
    result = {
        "status": "review",
        "complete": False,
        "limits": limits,
        "scanned": {},
        "difference_count": None,
        "differences": [],
        "issues": [],
    }
    for side, path, tree in (
        ("reference", reference, original),
        ("candidate", candidate, copy),
    ):
        try:
            tree.load(path)
        except _Incomplete as exc:
            result["issues"].append({"side": side, "code": exc.code, "path": exc.path})
        except (OSError, ValueError):
            result["issues"].append({"side": side, "code": "unreadable", "path": "."})
        result["scanned"][side] = {"entries": tree.count, "bytes": tree.bytes}
    if result["issues"]:
        return result

    count = 0
    for path in sorted(original.entries.keys() | copy.entries.keys()):
        before, after = original.entries.get(path), copy.entries.get(path)
        if before == after:
            continue
        if before is None:
            code = "extra"
        elif after is None:
            code = "missing"
        elif before[0] != after[0]:
            code = "type"
        else:
            code = "changed"
        count += 1
        if count <= _MAX_DETAILS:
            result["differences"].append({"path": path, "code": code})
    result.update(
        status="fail" if count else "pass", complete=True, difference_count=count
    )
    return result
