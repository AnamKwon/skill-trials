---
name: meeting-action-tracker
description: Turn meeting notes or a transcript into a shareable action list with owners, deadlines, and source quotes. Use for meeting follow-ups, 회의록 할 일, and 담당자·마감 정리.
---

Read through the end of the notes before extracting work. A later correction, reassignment, completion, or cancellation can change an earlier commitment. Keep concrete outstanding next steps, including agreed tasks awaiting an owner. Separate suggestions, questions, general decisions, and work already finished from the action list.

Write one concise task per distinct deliverable in the user's language. Attribute “I'll do it” to the named speaker when the speaker label accompanies that turn. Keep an owner or deadline in its original wording. Leave it null if responsibility or timing is unclear. Preserve relative deadlines such as “다음 주 금요일” unless the user has supplied enough context and requested a conversion.

Call `build_action_tracker` with the original `transcript`, an `actions` array, and `language` set to `ko` or `en` for the table labels. Each row has `task`, `evidence`, and optionally `owner` and `due`. Copy a short verbatim quote that supports the task and its assignment. Include the speaker label when it establishes ownership. For commitments confirmed across turns, supply an array of exact excerpts in meeting order. Check that the selected quotes actually support the paraphrase and its final status. The tool checks that the quotations occur in the supplied text.

Use the returned `markdown` and `csv` as the deliverables. Save the requested output to the user's workspace when file tools are available, or return the content directly. Missing assignments appear explicitly in Markdown and remain empty CSV cells. When no follow-up was agreed, pass an empty array. If an owner or deadline is unresolved, point it out so the reader knows what to confirm.

For a file-based workflow, save the extracted array as JSON and call `skill-trials action-tracker notes.md actions.json --language ko --format markdown -o actions.md`. Select `--format csv -o actions.csv` to write the spreadsheet copy.
