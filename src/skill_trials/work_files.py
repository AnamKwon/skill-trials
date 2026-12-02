"""Save work products produced from the user's local files."""

from pathlib import Path

from .checks import Invalid, MAX_BYTES, read_json


def add_work_commands(commands):
    reconcile = commands.add_parser(
        "reconcile", help="compare two CSV exports and save differences"
    )
    reconcile.add_argument("before", type=Path)
    reconcile.add_argument("after", type=Path)
    reconcile.add_argument(
        "--key",
        action="append",
        required=True,
        help="ID column (repeat for a composite key)",
    )
    calendar = commands.add_parser(
        "calendar", help="turn a JSON list of confirmed events into an .ics file"
    )
    calendar.add_argument("events", type=Path)
    calendar.add_argument(
        "--calendar-id",
        default="schedule",
        help="stable calendar identifier for event UIDs",
    )
    tracker = commands.add_parser(
        "action-tracker",
        help="save meeting actions with evidence from the supplied notes",
    )
    tracker.add_argument("notes", type=Path)
    tracker.add_argument(
        "actions", type=Path, help="JSON list of actions extracted from the notes"
    )
    tracker.add_argument("--language", choices=("en", "ko"), default="en")
    tracker.add_argument("--format", choices=("markdown", "csv"), default="markdown")
    for command in (reconcile, calendar, tracker):
        command.add_argument(
            "-o", "--output", type=Path, required=True, help="write to a new file"
        )


def _text(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise Invalid(f"{path.name} exceeds {MAX_BYTES} bytes")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise Invalid(f"Expected UTF-8 text in {path.name}") from exc


def run_work_command(args):
    if args.action == "reconcile":
        from .reconcile import reconcile_csv_exports

        result = reconcile_csv_exports(_text(args.before), _text(args.after), args.key)
        text = result["discrepancy_csv"]
        summary = {
            "before_rows": result["before_rows"],
            "after_rows": result["after_rows"],
            **result["counts"],
        }
    elif args.action == "calendar":
        from .calendar_file import build_calendar_file

        result = build_calendar_file(
            read_json(args.events)[0], calendar_id=args.calendar_id
        )
        text = result["ics_text"]
        summary = {"events": result["count"]}
    else:
        from .action_tracker import build_action_tracker

        result = build_action_tracker(
            _text(args.notes), read_json(args.actions)[0], language=args.language
        )
        text = result[args.format]
        summary = {
            key: result[key]
            for key in ("action_count", "unassigned_count", "undated_count")
        }
    payload = text.encode("utf-8")
    try:
        stream = args.output.open("xb")
    except FileExistsError as exc:
        raise Invalid(f"Output already exists: {args.output}") from exc
    try:
        with stream:
            stream.write(payload)
    except OSError:
        args.output.unlink(missing_ok=True)
        raise
    return {"output": str(args.output), **summary}
