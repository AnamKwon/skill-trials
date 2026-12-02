"""Create meeting trackers, compare CSV exports, build calendars and verify local MCP tools."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

from . import __version__
from .work_files import add_work_commands, run_work_command
from .checks import Invalid, check_plan, read_json


def parser():
    cli = argparse.ArgumentParser(prog="skill-trials", description=__doc__)
    cli.add_argument("--version", action="version", version="%(prog)s " + __version__)
    commands = cli.add_subparsers(dest="action", required=True)
    add_work_commands(commands)
    commands.add_parser(
        "demo", help="reproduce a multiline CSV regression with two real MCP servers"
    )
    catalog = commands.add_parser("catalog", help="search the bundled, dated skill catalog")
    catalog.add_argument("query", nargs="?", default="", help="skill name, repository, or topic")
    catalog.add_argument("--min-stars", type=int, default=0, help="minimum repository stars (inclusive)")
    run = commands.add_parser(
        "run",
        usage="%(prog)s PLAN [--cwd DIR] [--timeout SEC] [--named-arguments] [--explain] [--fixture LABEL=PATH] [--expect-arg-sha256 INDEX=HEX] -- PROGRAM [ARG ...]",
        help="check ordered calls on one stdio MCP session",
    )
    run.add_argument("plan", type=Path)
    run.add_argument("--cwd", type=Path, help="working directory of the server")
    run.add_argument(
        "--timeout", type=float, default=10.0, help="seconds per protocol operation"
    )
    run.add_argument(
        "--named-arguments",
        action="store_true",
        help="preflight the whole plan using advertised top-level parameter names",
    )
    run.add_argument(
        "--explain",
        action="store_true",
        help="include bounded expected/actual JSON previews for failed assertions in stdout",
    )
    run.add_argument(
        "--fixture",
        action="append",
        default=[],
        metavar="LABEL=PATH",
        help="fingerprint a stable input file before and after the trial",
    )
    run.add_argument(
        "--expect-arg-sha256",
        action="append",
        default=[],
        metavar="INDEX=HEX",
        help="check a literal file argument against a trusted SHA-256 before and after running (index 0 is the executable)",
    )
    hook = commands.add_parser(
        "hook",
        usage="%(prog)s PLAN [--timeout SEC] [--explain] -- PROGRAM [ARG ...]",
        help="verify a local event hook's output and filesystem effects in a new directory",
    )
    hook.add_argument(
        "--explain",
        action="store_true",
        help="include failed value and file observations",
    )
    hook.add_argument("plan", type=Path)
    hook.add_argument("--timeout", type=float, default=10.0)
    audit = commands.add_parser(
        "inspect", help="read a plugin directory and check local references"
    )
    audit.add_argument("bundle", type=Path)
    audit.add_argument(
        "--reference",
        type=Path,
        help="also compare the entire copy with a known-good distribution",
    )
    diff = commands.add_parser("compare", help="show outcome changes for the same plan")
    diff.add_argument("before", type=Path)
    diff.add_argument("after", type=Path)
    host = commands.add_parser(
        "doctor", help="check whether a host PATH can find a local executable"
    )
    host.add_argument("command", nargs="?", default="skill-trials")
    host.add_argument("--path", help="the search PATH used by your MCP host")
    export = commands.add_parser(
        "export",
        help="extract the plugin marketplace and sample plan from this installation",
    )
    export.add_argument(
        "destination", type=Path, help="a new directory under an existing parent"
    )
    serve = commands.add_parser(
        "serve", help="serve productivity and verification tools via MCP stdio"
    )
    serve.add_argument(
        "--registry",
        type=Path,
        help="expose only the local bundles and fixed trials in a host registry",
    )
    return cli


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = []
    if argv[:1] in (["run"], ["hook"]) and "--" in argv:
        boundary = argv.index("--")
        argv, command = argv[:boundary], argv[boundary + 1 :]
    cli = parser()
    args = cli.parse_args(argv)
    try:
        if args.action in ("reconcile", "calendar", "action-tracker"):
            try:
                result = run_work_command(args)
            except ValueError as exc:
                raise Invalid(str(exc)) from exc
            code = 0
        elif args.action == "run":
            if not command:
                cli.error("supply the trusted server executable after --")
            from .fixtures import fixture_paths, pin_specs
            from .trials import run

            plan, digest = read_json(args.plan)
            result = asyncio.run(
                run(
                    check_plan(plan),
                    digest,
                    command,
                    cwd=args.cwd,
                    timeout=args.timeout,
                    named_arguments=args.named_arguments,
                    fixtures=fixture_paths(args.fixture),
                    expect_arg_sha256=pin_specs(args.expect_arg_sha256),
                    explain=args.explain,
                )
            )
            code = 0 if result["status"] == "pass" else 1
        elif args.action == "demo":
            from .demo import demonstrate

            result = asyncio.run(demonstrate())
            code = 0 if result["status"] == "pass" else 1
        elif args.action == "catalog":
            from .catalog import find_catalog_skills

            result = find_catalog_skills(args.query, args.min_stars)
            code = 0
        elif args.action == "hook":
            from .hooks import run_hook

            if not command:
                cli.error("supply the trusted hook executable after --")
            result = run_hook(
                read_json(args.plan)[0],
                command,
                timeout=args.timeout,
                explain=args.explain,
            )
            code = 0 if result["status"] == "pass" else 1
        elif args.action == "doctor":
            from .host import check_host

            result = check_host(args.command, args.path)
            code = {"pass": 0, "fail": 1, "review": 3}[result["status"]]
        elif args.action == "export":
            from .export import export_bundle

            result = export_bundle(args.destination)
            code = 0
        elif args.action == "inspect":
            from .portable import inspect_bundle

            result = inspect_bundle(args.bundle)
            if args.reference is not None:
                from .copies import compare_bundles

                copy = compare_bundles(args.reference, args.bundle)
                result["copy"] = copy
                result["status"] = max(
                    (result["status"], copy["status"]),
                    key=("pass", "review", "fail").index,
                )
            code = {"pass": 0, "fail": 1, "review": 3}[result["status"]]
        elif args.action == "compare":
            from .trials import compare

            result = compare(
                read_json(args.before, max_bytes=32 << 20)[0],
                read_json(args.after, max_bytes=32 << 20)[0],
            )
            code = 0 if result["after"] == "pass" else 1
        else:
            from .server import serve
            from .registry import load_registry

            serve(load_registry(args.registry) if args.registry else None)
            return 0
    except (Invalid, OSError, RecursionError) as exc:
        message = str(exc) if isinstance(exc, Invalid) else type(exc).__name__
        print(json.dumps({"error": message}), file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, ensure_ascii=args.action != "catalog", allow_nan=False))
    return code
