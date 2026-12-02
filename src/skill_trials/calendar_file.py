"""Build an offline RFC 5545 file from confirmed schedule entries."""

from datetime import date, datetime, timezone
import json
import re
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field

from .checks import Invalid


class CalendarEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str
    start: str = Field(description="YYYY-MM-DD or ISO time with Z or a numeric offset.")
    end: str | None = Field(
        default=None, description="Exclusive end, in the same format as start."
    )
    location: str | None = None
    description: str | None = None
    event_id: str | None = Field(
        default=None, description="Stable source identifier within this calendar."
    )


_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TIME = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2})?"
    r"(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)


def _ical_time(value: str) -> tuple[str, str]:
    try:
        if _DATE.fullmatch(value):
            return ";VALUE=DATE", date.fromisoformat(value).isoformat().replace("-", "")
        if _TIME.fullmatch(value) and not value.endswith("-00:00"):
            utc = datetime.fromisoformat(value).astimezone(timezone.utc)
            return "", utc.isoformat(timespec="seconds")[:19].replace("-", "").replace(
                ":", ""
            ) + "Z"
    except (ValueError, OverflowError) as exc:
        raise Invalid(
            "Calendar date or time falls outside the supported range"
        ) from exc
    raise Invalid("Use YYYY-MM-DD or a time such as 2027-03-05T09:00:00+09:00")


def _text(value: str) -> str:
    if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]", value):
        raise Invalid(
            "Calendar text contains an unsupported control character or surrogate"
        )
    escaped = value.replace("\\", "\\\\").replace(",", "\\,").replace(";", "\\;")
    return re.sub(r"\r\n|\n|\r", lambda _: "\\n", escaped)


def _fold(line: str) -> str:
    """Continuation lines start with a space which counts toward their 75 octets."""
    parts = []
    start = 0
    octets = 0
    for index, char in enumerate(line):
        size = len(char.encode("utf-8"))
        if octets + size > 75:
            parts.append(line[start:index])
            start = index
            octets = 1
        octets += size
    parts.append(line[start:])
    return "\r\n ".join(parts)


def build_calendar_file(
    events: list[CalendarEvent], calendar_id: str = "schedule"
) -> dict[str, object]:
    """Build importable ICS text. Date-only ends are exclusive. Timed entries require explicit offsets.
    Use the same calendar_id and event_id when regenerating a schedule. Returns filename, count and ics_text.
    """
    if (
        not isinstance(events, list)
        or not events
        or not isinstance(calendar_id, str)
        or not calendar_id.strip()
    ):
        raise Invalid("Supply at least one event and a nonblank calendar_id")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Skill Trials//Schedule//EN"]
    seen = set()
    for index, item in enumerate(events, start=1):
        event = CalendarEvent.model_validate(item)
        if not event.title.strip() or (
            event.event_id is not None and not event.event_id.strip()
        ):
            raise Invalid(
                f"Event {index} needs a title and any supplied event_id must be nonblank"
            )
        kind, start = _ical_time(event.start)
        key = (
            ["id", event.event_id]
            if event.event_id is not None
            else ["event", event.title, start]
        )
        identity = json.dumps(
            ["https://github.com/AnamKwon/skill-trials", calendar_id, *key]
        )
        uid = str(uuid5(NAMESPACE_URL, identity))
        if uid in seen:
            raise Invalid(
                f"Event {index} has a duplicate identity; supply distinct event_id values"
            )
        seen.add(uid)
        lines.extend(
            ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{stamp}", f"DTSTART{kind}:{start}"]
        )
        if event.end is not None:
            end_kind, end = _ical_time(event.end)
            if end_kind != kind or end <= start:
                raise Invalid(
                    f"Event {index} end must follow its start and use the same date or time type"
                )
            lines.append(f"DTEND{kind}:{end}")
        lines.append("SUMMARY:" + _text(event.title))
        if event.location:
            lines.append("LOCATION:" + _text(event.location))
        if event.description:
            lines.append("DESCRIPTION:" + _text(event.description))
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return {
        "filename": "schedule.ics",
        "count": len(events),
        "ics_text": "\r\n".join(_fold(line) for line in lines) + "\r\n",
    }
