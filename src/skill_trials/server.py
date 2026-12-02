"""Local MCP tools for producing work files and verifying plugin behavior."""

from mcp import types

from . import __version__
from .action_tracker import build_action_tracker
from .calendar_file import build_calendar_file
from .reconcile import reconcile_csv_exports
from .catalog import find_catalog_skills
from .checks import check_plan
from .export import asset
from .trials import compare
from .strict import NamedArgumentsMCPServer


def make_server(registry=None):
    instructions = (
        "Create meeting action trackers and importable calendars, reconcile CSV exports, search the built-in catalog, and verify MCP trials. For the plan format, read "
        "skill-trials://formats/trial-plan-v1 or skill-trials://examples/csv-preview."
    )
    if registry is not None:
        instructions += (
            " Registered bundles: " + (", ".join(registry.bundles) or "(none)") + "."
        )
        instructions += (
            " Registered trials: " + (", ".join(registry.trials) or "(none)") + "."
        )
        if registry.hooks:
            instructions += " Registered hooks: " + ", ".join(registry.hooks) + "."
    server = NamedArgumentsMCPServer(
        "skill-trials", version=__version__, instructions=instructions
    )
    hints = types.ToolAnnotations(
        readOnlyHint=True,
        openWorldHint=False,
        idempotentHint=True,
        destructiveHint=False,
    )
    server.tool(annotations=hints)(build_action_tracker)
    server.tool(annotations=hints)(build_calendar_file)
    server.tool(annotations=hints)(reconcile_csv_exports)
    server.tool(annotations=hints)(find_catalog_skills)

    @server.resource(
        "skill-trials://formats/trial-plan-v1",
        name="trial-plan-v1",
        mime_type="application/schema+json",
        description="JSON Schema for version 1 trial plans, including result checks and expected errors.",
    )
    def plan_schema() -> str:
        return asset("schema/plan-v1.json").decode("utf-8")

    @server.resource(
        "skill-trials://examples/csv-preview",
        name="csv-preview-example",
        mime_type="application/json",
        description="An ordered trial that expects a tool error, then checks row count and IDs.",
    )
    def plan_example() -> str:
        return asset("examples/csv-preview.json").decode("utf-8")

    @server.tool(annotations=hints)
    def inspect_trial_plan(plan: dict[str, object]) -> dict[str, object]:
        """Validate a v1 plan without starting the target. A case has id, tool, arguments, and expect. A value check has pointer and equals, e.g. {"pointer":"/rows","equals":2}."""
        cases = check_plan(plan)["cases"]
        return {
            "cases": len(cases),
            "tools": list(dict.fromkeys(c["tool"] for c in cases)),
            "value_checks": sum(len(c["expect"].get("checks", [])) for c in cases),
            "expected_errors": sum(
                (c["expect"].get("is_error") is True or "rpc_error" in c["expect"])
                for c in cases
            ),
        }

    @server.tool(annotations=hints)
    def compare_trial_receipts(
        before: dict[str, object], after: dict[str, object]
    ) -> dict[str, object]:
        """Compare two MCP receipts or two hook receipts from the same ordered plan. Identify regressions and newly passing cases or events."""
        return compare(before, after)

    if registry is not None and registry.bundles:

        @server.tool(annotations=hints)
        def inspect_registered_bundle(label: str) -> dict[str, object]:
            """Inspect a plugin directory selected by the host. Use a registered bundle label."""
            return registry.inspect(label)

    if registry is not None and registry.trials:

        @server.tool(
            annotations=types.ToolAnnotations(
                readOnlyHint=False,
                openWorldHint=True,
                idempotentHint=False,
                destructiveHint=True,
            )
        )
        async def run_registered_trial(label: str) -> dict[str, object]:
            """Run the host's fixed plan and target. The selected target may create or modify files."""
            return await registry.replay(label)

    if registry is not None and registry.hooks:

        @server.tool(
            annotations=types.ToolAnnotations(
                readOnlyHint=False,
                openWorldHint=True,
                idempotentHint=False,
                destructiveHint=True,
            )
        )
        async def run_registered_hook(label: str) -> dict[str, object]:
            """Replay the host's fixed event plan and trusted script. Returns a default hook receipt with event outcomes and problem codes."""
            return await registry.replay_hook(label)

    return server


def serve(registry=None):
    make_server(registry).run(transport="stdio")
