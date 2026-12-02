"""Inspect references in a local plugin or skill without launching its tools."""

import json
import re
import shlex
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote

_MANIFESTS = {
    ".codex-plugin/plugin.json": "codex",
    ".claude-plugin/plugin.json": "claude",
}
_SOURCES = [
    "https://developers.openai.com/plugins/build/plugins",
    "https://code.claude.com/docs/en/plugins/manifest-reference",
    "https://agentskills.io/specification",
]
_SCOPE = (
    "Checks declared skills, mcpServers, apps, commands, agents and hooks paths in Codex "
    "and Claude compatibility manifests, declared local icons and screenshots. Reads local JSON MCP configs and standalone or "
    "packaged SKILL.md files. Checks inline Markdown file links, explicit license-file declarations, and simple Claude hook script paths. "
    "Does not validate the full host schema, link anchors, shell code, PATH executables, "
    "remote services, runtime arguments or plugin installation."
)
_LINK = re.compile(
    r"""(?<!\\)\[[^\]\n]*\]\(\s*(?:<([^>\n]+)>|([^()\s]+))"""
    r"""(?:\s+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)"""
)
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_URI = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")
_USER_PATH = re.compile(r"^(?:/Users/|/home/|[A-Za-z]:[/\\]Users[/\\])", re.I)
_LIMIT = 1_000_000


def _links(markdown):
    fence = ""
    for line in markdown.splitlines():
        match = _FENCE.match(line)
        if fence:
            if (
                match
                and match[1][0] == fence[0]
                and len(match[1]) >= len(fence)
                and not match[2].strip()
            ):
                fence = ""
            continue
        if match:
            fence = match[1]
            continue
        if line.startswith(("    ", "\t")):
            continue
        line = re.sub(r"(`+).*?\1", "", line)
        for link in _LINK.finditer(line):
            yield link[1] or link[2]


def _license_file(markdown):
    lines = markdown.splitlines()
    if not lines or lines[0] != "---":
        return None
    end = next(
        (i for i, value in enumerate(lines[1:], start=1) if value in ("---", "...")),
        None,
    )
    if end is None:
        return None
    for line in lines[1:end]:
        if line.startswith("license:"):
            value = line.partition(":")[2].strip().strip("\"'")
            match = re.fullmatch(
                r"(?:Complete terms in |See )([\w./-]*LICENSE(?:[.][\w-]+)?)",
                value,
                re.I,
            )
            return match[1] if match else None
    return None


def _hook_script(command):
    # Only direct, ordinary invocations have predictable file arguments.
    if not isinstance(command, str) or re.search(r"[;&|<>`\n]|\$\(", command):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    if not words:
        return None
    interpreter = Path(words[0]).name in {"bash", "sh", "python", "python3", "node"}
    if interpreter:
        words = words[1:]
    if words and words[0].startswith("${CLAUDE_PLUGIN_ROOT}/"):
        relative = words[0].removeprefix("${CLAUDE_PLUGIN_ROOT}/")
        if relative and "$" not in relative:
            prefix = r"""(?:"[^"]*"|'[^']*'|\S+)\s+""" if interpreter else ""
            unquoted = re.match(
                r"^\s*" + prefix + r"\$\{CLAUDE_PLUGIN_ROOT\}/", command
            )
            return relative, bool(unquoted)
    return None


class _Inspection:
    def __init__(self, root):
        self.root = root
        self.findings = []
        self.status = "pass"
        self.skills = set()
        self.inspected_files = set()

    def report(self, status, code, source, message):
        if self.status == "pass" or status == "fail":
            self.status = status
        finding = {
            "code": code,
            "path": source.relative_to(self.root).as_posix(),
            "message": message,
        }
        if finding not in self.findings:
            self.findings.append(finding)

    def local(self, source, base, value, label):
        if not value or "\0" in value:
            self.report(
                "fail", "invalid_path", source, f"{label} contains an unusable path."
            )
            return None
        if (
            Path(value).is_absolute()
            or PureWindowsPath(value).drive
            or value.startswith("~")
        ):
            self.report(
                "fail",
                "absolute_bundle_path",
                source,
                f"{label} must identify a bundled path.",
            )
            return None
        if re.search(r"\$\{[^}]+\}|^\$\w+|%\w+%", value):
            self.report(
                "review",
                "dynamic_path",
                source,
                f"{label} depends on host substitution.",
            )
            return None
        candidate = base / value
        try:
            if not candidate.resolve().is_relative_to(self.root):
                self.report(
                    "fail",
                    "outside_bundle",
                    source,
                    f"{label} resolves outside the bundle.",
                )
                return None
            for part in (candidate, *candidate.parents):
                if part == self.root:
                    break
                if part.is_symlink() and part.readlink().is_absolute():
                    self.report(
                        "fail",
                        "absolute_symlink",
                        source,
                        f"{label} uses a fixed symlink target.",
                    )
                    return None
            if not candidate.exists():
                self.report(
                    "fail",
                    "missing_path",
                    source,
                    f"{label} references a missing path: {value}",
                )
                return None
        except (OSError, RuntimeError, ValueError):
            self.report(
                "review", "unreadable_path", source, f"{label} could not be resolved."
            )
            return None
        return candidate

    def read(self, path):
        if not self.local(
            path, self.root, path.relative_to(self.root).as_posix(), "Source"
        ):
            return None
        if not path.is_file():
            self.report("fail", "expected_file", path, "Expected a regular text file.")
            return None
        with path.open("rb") as stream:
            data = stream.read(_LIMIT + 1)
        self.inspected_files.add(path.relative_to(self.root).as_posix())
        if len(data) > _LIMIT:
            self.report("review", "size_limit", path, f"Source exceeds {_LIMIT} bytes.")
            return None
        try:
            return data.decode("utf-8-sig")
        except UnicodeError:
            self.report("fail", "invalid_encoding", path, "Expected UTF-8 text.")
            return None

    def document(self, path):
        content = self.read(path)
        if content is None:
            return None
        try:
            value = json.loads(content)
        except (ValueError, RecursionError):
            value = None
        if not isinstance(value, dict):
            self.report("fail", "invalid_json_object", path, "Expected a JSON object.")
            return None
        return value

    def skill(self, path):
        if path in self.skills:
            return
        self.skills.add(path)
        content = self.read(path)
        if content is None:
            return
        license_file = _license_file(content)
        if license_file:
            self.resource_file(path, path.parent, license_file, "Skill license")
        for target in _links(content):
            if target.startswith(("#", "//", "?")) or _URI.match(target):
                continue
            value = unquote(re.split(r"[#?]", target, maxsplit=1)[0])
            self.local(path, path.parent, value, "Markdown link")

    def skill_dir(self, source, directory):
        if not directory.is_dir():
            self.report(
                "fail",
                "expected_skills_directory",
                source,
                "Expected a skills directory.",
            )
            return
        direct = directory / "SKILL.md"
        if direct.exists() or direct.is_symlink():
            self.skill(direct)
            return
        found = False
        for child in sorted(directory.iterdir()):
            if child.is_symlink():
                if not self.local(
                    source, directory, child.name, "Skill directory entry"
                ):
                    continue
            path = child / "SKILL.md"
            if path.exists() or path.is_symlink():
                self.skill(path)
                found = True
        if not found:
            self.report(
                "review",
                "empty_skills_directory",
                source,
                "The declared skills directory has no discoverable SKILL.md.",
            )

    def runtime(self, source, value, label, host, executable):
        match = re.match(r"^\$\{CLAUDE_PLUGIN_ROOT\}/(.+)$", value)
        if match and host == "claude":
            self.local(source, self.root, match[1], label)
        elif value.startswith(("${", "$", "%", "~")):
            self.report(
                "review",
                "host_runtime_path",
                source,
                f"{label} depends on the runtime host.",
            )
        elif _USER_PATH.match(value):
            self.report(
                "fail",
                "checkout_absolute_path",
                source,
                f"{label} uses an absolute user-home path.",
            )
        elif (executable and ("/" in value or "\\" in value)) or value.startswith(
            ("./", "../")
        ):
            self.report(
                "review",
                "host_runtime_path",
                source,
                f"{label} depends on a host path or working directory.",
            )

    def servers(self, source, value, host):
        if not isinstance(value, dict):
            self.report(
                "fail", "invalid_servers", source, "Expected a map of MCP servers."
            )
            return
        for name, server in value.items():
            if name == "$schema":
                continue
            if not isinstance(server, dict):
                self.report(
                    "fail",
                    "invalid_server",
                    source,
                    f"Expected an MCP server object for {name}.",
                )
                continue
            command = server.get("command")
            if isinstance(command, str):
                self.runtime(source, command, f"{name}.command", host, True)
            elif "command" in server or not any(
                key in server for key in ("url", "urlTemplate")
            ):
                self.report(
                    "review",
                    "uninspected_server",
                    source,
                    f"{name} has no recognized MCP transport.",
                )
            args = server.get("args", [])
            if isinstance(args, list):
                for index, arg in enumerate(args):
                    if isinstance(arg, str):
                        self.runtime(source, arg, f"{name}.args[{index}]", host, False)

    def resource_file(self, source, base, relative, label):
        path = self.local(source, base, relative, label)
        if path and not path.is_file():
            self.report(
                "fail",
                "expected_resource_file",
                source,
                f"{label} must reference a regular file.",
            )

    def hook_scripts(self, source, config):
        groups = config.get("hooks", {})
        if not isinstance(groups, dict):
            self.report(
                "review", "uninspected_hooks", source, "Expected named hook events."
            )
            return
        for entries in groups.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or not isinstance(
                    entry.get("hooks"), list
                ):
                    continue
                for action in entry["hooks"]:
                    if isinstance(action, dict) and action.get("type") == "command":
                        script = _hook_script(action.get("command"))
                        if script:
                            relative, unquoted = script
                            self.resource_file(
                                source, self.root, relative, "Hook script"
                            )
                            if unquoted and action.get("shell", "bash") == "bash":
                                self.report(
                                    "review",
                                    "unquoted_plugin_root",
                                    source,
                                    "Double-quote the hook script path so that a plugin root containing spaces stays one shell argument.",
                                )

    def component(self, source, key, value, host):
        values = value if isinstance(value, list) else [value]
        for entry in values:
            if key == "mcpServers" and isinstance(entry, dict):
                self.servers(source, entry, host)
            elif not isinstance(entry, str) or entry.startswith(
                ("https://", "http://")
            ):
                self.report(
                    "review",
                    "uninspected_component",
                    source,
                    f"{key} has an inline or remote component.",
                )
            else:
                target = self.local(source, self.root, entry, key)
                if (
                    target
                    and (key == "icon" or key.startswith("interface."))
                    and not target.is_file()
                ):
                    self.report(
                        "fail",
                        "expected_asset_file",
                        source,
                        f"{key} must reference a file.",
                    )
                elif target and key == "apps" and host == "codex":
                    if target.is_file():
                        self.document(target)
                    else:
                        self.report(
                            "fail",
                            "expected_app_config",
                            source,
                            "apps must reference a regular JSON file.",
                        )
                elif (
                    target
                    and key == "hooks"
                    and host == "claude"
                    and target.suffix == ".json"
                ):
                    config = self.document(target)
                    if config is not None:
                        self.hook_scripts(target, config)
                elif target and key == "skills":
                    self.skill_dir(source, target)
                elif target and key == "mcpServers":
                    if target.suffix != ".json":
                        self.report(
                            "review",
                            "uninspected_component",
                            source,
                            "Only JSON MCP configs are inspected.",
                        )
                    else:
                        config = self.document(target)
                        if config is not None:
                            self.servers(target, config.get("mcpServers", config), host)

    def manifest(self, path, host):
        manifest = self.document(path)
        if manifest is None:
            return
        if host == "codex" and isinstance(manifest.get("interface"), dict):
            for key in ("logo", "logoDark", "composerIcon", "screenshots"):
                value = manifest["interface"].get(key)
                if value:
                    self.component(path, "interface." + key, value, host)
        if host == "claude" and manifest.get("icon"):
            self.component(path, "icon", manifest["icon"], host)
        for key in ("skills", "mcpServers", "apps", "commands", "agents", "hooks"):
            if key in manifest:
                self.component(path, key, manifest[key], host)
        if "skills" not in manifest or host == "claude":
            if (self.root / "skills").exists() or (self.root / "skills").is_symlink():
                self.component(path, "skills", "./skills", host)
        default_hooks = self.root / "hooks" / "hooks.json"
        if (
            host == "claude"
            and "hooks" not in manifest
            and (default_hooks.exists() or default_hooks.is_symlink())
        ):
            self.component(path, "hooks", "./hooks/hooks.json", host)
        if "mcpServers" not in manifest and (
            (self.root / ".mcp.json").exists() or (self.root / ".mcp.json").is_symlink()
        ):
            self.component(path, "mcpServers", "./.mcp.json", host)


def inspect_bundle(root: Path) -> dict:
    """Return a portable report using paths relative to the supplied package root."""
    root = Path(root).absolute()
    direct_skill = root.name == "SKILL.md" and (root.is_file() or root.is_symlink())
    if direct_skill:
        root = root.parent
    inspection = _Inspection(root)
    try:
        root = root.resolve()
        inspection.root = root
        found = False
        if not root.is_dir():
            inspection.report(
                "fail",
                "bundle_not_directory",
                root,
                "Bundle directory is missing or is not a directory.",
            )
            found = True
        for name, host in () if direct_skill else _MANIFESTS.items():
            path = root / name
            if path.exists() or path.is_symlink():
                inspection.manifest(path, host)
                found = True
        if (root / "SKILL.md").exists() or (root / "SKILL.md").is_symlink():
            inspection.skill(root / "SKILL.md")
            found = True
        if not found:
            inspection.report(
                "review",
                "unrecognized_bundle",
                root,
                "No supported plugin manifest or root SKILL.md found.",
            )
    except (OSError, RuntimeError, ValueError):
        inspection.report(
            "review",
            "unreadable_bundle",
            inspection.root,
            "A filesystem entry could not be inspected.",
        )
    return {
        "status": inspection.status,
        "findings": inspection.findings,
        "inspected_files": sorted(inspection.inspected_files),
        "scope": _SCOPE,
        "sources": list(_SOURCES),
    }
