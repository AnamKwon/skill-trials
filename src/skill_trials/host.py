"""Check executable lookup in the local host context without launching the command."""

import os
from pathlib import Path
import shutil

_SCOPE = (
    "Local filesystem lookup using this process's identity, operating system and working "
    "directory. Startup, interpreter availability and MCP tool registration are untested."
)


def check_host(command: str, search_path: str | None = None) -> dict:
    """Check a single executable name or path as one literal argument."""

    def result(status, code, remediation, resolved=None):
        return {
            "status": status,
            "code": code,
            "command": command,
            "resolved": str(Path(resolved).absolute())
            if resolved is not None
            else None,
            "remediation": remediation,
            "scope": _SCOPE,
        }

    if not command or "\0" in command:
        return result(
            "fail", "invalid_command", "Supply one non-empty executable name or path."
        )

    direct = bool(os.path.dirname(command))
    if direct:
        # An explicit path never falls back to a matching basename on PATH.
        directories = []
    else:
        if search_path is not None and "\0" in search_path:
            return result(
                "fail", "invalid_search_path", "Supply a PATH without NUL characters."
            )
        directories = (
            os.get_exec_path() if search_path is None else search_path.split(os.pathsep)
        )

    candidates = (
        [command] if direct else [os.path.join(entry, command) for entry in directories]
    )
    if os.name == "nt":
        # Delegate native executable extensions and current-directory search to Python.
        found = shutil.which(command, path=os.pathsep.join(directories) or os.curdir)
    else:
        # POSIX exec searches the working directory for an empty PATH component.
        found = next(
            (
                item
                for item in candidates
                if os.path.isfile(item) and os.access(item, os.X_OK)
            ),
            None,
        )
    if found and os.path.isfile(found):
        unstable = not os.path.isabs(found)
        if not direct:
            # An earlier relative directory could supply a different match in the host's cwd.
            for entry in directories:
                candidate = os.path.join(entry, os.path.basename(found))
                if os.path.normcase(candidate) == os.path.normcase(found):
                    break
                if not os.path.isabs(entry):
                    unstable = True
        if unstable:
            return result(
                "review",
                "working_directory_dependent",
                "Use an absolute executable path or place its absolute directory before "
                "relative and empty entries in the MCP host's PATH.",
                found,
            )
        return result(
            "pass",
            "command_found",
            "Use the same executable and search context in the MCP host.",
            found,
        )

    if any(os.path.lexists(candidate) for candidate in candidates):
        return result(
            "fail",
            "command_not_executable",
            "Select a regular executable file, check its execute permissions and verify "
            "any symbolic link target in the host environment.",
        )
    if direct:
        return result(
            "fail",
            "command_not_found",
            "Set the MCP command to an existing executable path visible to the host process.",
        )
    return result(
        "fail",
        "command_not_found",
        "Install the command and add its bin directory to the MCP host's PATH, "
        "or configure the MCP server with the executable's absolute path.",
    )
