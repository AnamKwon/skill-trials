"""Render action items extracted from meeting notes with traceable quotations."""

import csv
from html import escape
from io import StringIO
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from .checks import Invalid


class MeetingAction(BaseModel):
    """One outstanding commitment, with exact source spellings for owner and due."""

    model_config = ConfigDict(extra="forbid", strict=True)
    task: str
    evidence: str | list[str]
    owner: str | None = None
    due: str | None = None


_LABELS = {
    "en": (
        "Action tracker",
        ("Task", "Owner", "Due", "Evidence"),
        "Unassigned",
        "Unscheduled",
        "No action items recorded in the supplied notes.",
    ),
    "ko": (
        "회의 후속 업무",
        ("할 일", "담당자", "기한", "근거"),
        "담당 미정",
        "기한 미정",
        "제공된 회의록에서 확정된 후속 업무를 찾지 못했습니다.",
    ),
}
# Keep source text literal inside a GitHub-flavored Markdown table.
_MARKDOWN_ENTITIES = {ord(c): f"&#{ord(c)};" for c in r"\|`*_~[]$"}


def _cell(text: str) -> str:
    return "<br>".join(
        escape(text, quote=False).translate(_MARKDOWN_ENTITIES).splitlines()
    )


def _evidence(transcript: str, action: MeetingAction, index: int) -> str:
    quotes = [action.evidence] if isinstance(action.evidence, str) else action.evidence
    if not quotes or any(not quote.strip() for quote in quotes):
        raise Invalid(f"Action {index} needs a nonempty evidence quote")
    offset = 0
    for quote in quotes:
        start = transcript.find(quote, offset)
        if start < 0:
            raise Invalid(f"Action {index} evidence must match the transcript in order")
        offset = start + len(quote)
    for field in ("owner", "due"):
        value = getattr(action, field)
        if value is not None and (
            not value.strip() or not any(value in q for q in quotes)
        ):
            raise Invalid(
                f"Action {index} {field} must occur in its evidence or be null"
            )
    return "\n[…]\n".join(quotes)


def build_action_tracker(
    transcript: str,
    actions: list[MeetingAction],
    language: Literal["en", "ko"] = "en",
) -> dict[str, object]:
    """Render extracted actions as Markdown and CSV. Supply exact quotes in meeting order.
    Use null for an unconfirmed owner or deadline. Read markdown and csv from the result.
    """
    if not isinstance(transcript, str) or not isinstance(actions, list):
        raise Invalid("Supply the transcript as text and actions as an array")
    if language not in ("en", "ko"):
        raise Invalid("Use en or ko for the tracker language")
    title, headings, unassigned, unscheduled, empty = _LABELS[language]
    markdown = [f"# {title}", ""]
    csv_output = StringIO(newline="")
    writer = csv.writer(csv_output)
    writer.writerow(("task", "owner", "due", "evidence"))
    if actions:
        markdown.extend(
            ("| " + " | ".join(headings) + " |", "| --- | --- | --- | --- |")
        )
    else:
        markdown.append(empty)

    unassigned_count = undated_count = 0
    for index, row in enumerate(actions, start=1):
        try:
            action = MeetingAction.model_validate(row)
        except ValidationError as error:
            issue = error.errors(include_input=False)[0]
            location = ".".join(str(part) for part in issue["loc"]) or "item"
            raise Invalid(f"Action {index} {location}: {issue['msg']}") from None
        if not action.task.strip():
            raise Invalid(f"Action {index} needs a nonempty task")
        evidence = _evidence(transcript, action, index)
        writer.writerow((action.task, action.owner, action.due, evidence))
        cells = (
            action.task,
            action.owner or unassigned,
            action.due or unscheduled,
            evidence,
        )
        markdown.append("| " + " | ".join(_cell(value) for value in cells) + " |")
        unassigned_count += action.owner is None
        undated_count += action.due is None

    return {
        "markdown": "\n".join(markdown) + "\n",
        "csv": csv_output.getvalue(),
        "action_count": len(actions),
        "unassigned_count": unassigned_count,
        "undated_count": undated_count,
    }
