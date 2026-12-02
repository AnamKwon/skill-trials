"""Export wheel resources into a new directory suitable for host installation."""

from importlib.metadata import PackageNotFoundError, distribution
from pathlib import Path

from .checks import Invalid

REQUIRED = (
    "README.md",
    "README.ko.md",
    "docs/evidence.md",
    "schema/plan-v1.json",
    ".agents/plugins/marketplace.json",
    ".claude-plugin/marketplace.json",
    "examples/work/orders-before.csv",
    "examples/work/orders-after.csv",
    "examples/work/meeting.md",
    "examples/work/actions.json",
    "examples/work/schedule.json",
    "examples/work/action-list.md",
    "examples/work/action-list.csv",
    "examples/work/order-changes.csv",
    "examples/work/team-calendar.ics",
    "examples/plan.json",
    "examples/csv-preview.json",
    "examples/popular-skill.json",
    "examples/skill-catalog.json",
    "examples/agent-session.json",
    "examples/registry.json",
    "examples/hook-plan.json",
    "examples/review_hook.py",
    "examples/workbook_server.py",
    "examples/workbook-plan.json",
    "examples/tickets-no-cache.xlsx",
    "examples/tickets-with-cache.xlsx",
    "plugin/.codex-plugin/plugin.json",
    "plugin/.claude-plugin/plugin.json",
    "plugin/.mcp.json",
    "plugin/LICENSE",
    "plugin/README.md",
    "plugin/assets/icon.svg",
    "plugin/skills/reconcile-csv-exports/SKILL.md",
    "plugin/skills/schedule-to-calendar/SKILL.md",
    "plugin/skills/meeting-action-tracker/SKILL.md",
    "plugin/skills/check-plugin-portability/SKILL.md",
    "plugin/skills/evaluate-popular-skill/SKILL.md",
    "plugin/skills/verify-mcp-result/SKILL.md",
    "plugin/skills/verify-plugin-hook/SKILL.md",
)


def resources(names=REQUIRED):
    if not set(names) <= set(REQUIRED):
        raise Invalid("Unknown bundled resource")
    here = Path(__file__).resolve()
    if here.parent.parent.name == "src":
        root = here.parents[2]
        if (root / "pyproject.toml").is_file():
            payload = {}
            for name in names:
                path = root / name
                if not path.is_file():
                    raise Invalid(f"Missing source asset: {name}")
                payload[name] = path.read_bytes()
            return payload
    try:
        dist = distribution("skill-trials")
    except PackageNotFoundError as error:
        raise Invalid(
            "Install the Skill Trials distribution before exporting its plugin"
        ) from error
    payload = {}
    for entry in dist.files or ():
        for name in names:
            if entry.as_posix().endswith("share/skill-trials/" + name):
                payload[name] = Path(dist.locate_file(entry)).read_bytes()
    if set(payload) != set(names):
        raise Invalid("Plugin assets are missing from this installation")
    return payload


def asset(name):
    return resources((name,))[name]


def export_bundle(destination):
    payload = resources()
    try:
        destination.mkdir()
    except FileExistsError as exc:
        raise Invalid("Choose a new directory for export") from exc
    created_files, created_dirs = [], {destination}
    try:
        for name, contents in payload.items():
            path = destination / name
            for parent in reversed(path.relative_to(destination).parents):
                directory = destination / parent
                if directory not in created_dirs:
                    directory.mkdir()
                    created_dirs.add(directory)
            with path.open("xb") as output:
                created_files.append(path)
                output.write(contents)
    except OSError:
        for path in created_files:
            path.unlink(missing_ok=True)
        for path in sorted(created_dirs, key=lambda p: len(p.parts), reverse=True):
            try:
                path.rmdir()
            except OSError:
                pass
        raise
    return {"files": sorted(payload), "directory": str(destination)}
