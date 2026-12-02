---
name: schedule-to-calendar
description: Turn a confirmed agenda, itinerary, or timetable into a downloadable .ics calendar file. Use for 일정표, 시간표, 행사 일정, or 캘린더 파일 requests.
---

Read the supplied schedule and extract one entry per confirmed event. Preserve the original titles, locations, dates and local times. Keep cancelled or tentative entries separate when their inclusion is unclear.

Call `build_calendar_file` with `events`. Each event needs `title` and `start`. It can also include `end`, `location`, `description` and a source `event_id`. For regenerated exports, keep the same `calendar_id` and source IDs so edits retain the event identities. Without a source ID, title and start determine identity within that calendar.

- **All day.** Use `YYYY-MM-DD`. A single date can omit `end`. For a multi-day date range, set the exclusive end to the day after the last included date.
- **Timed.** Supply each time with its UTC offset, e.g. `2027-03-05T09:30:00+09:00`. For a named time zone, resolve the offset for the actual date, including daylight saving. For an itinerary, departure and arrival may use different zones. Clarify a missing zone, a repeated clock hour without an offset, or a local time that does not exist. A start without an end creates an instant; use this only when the source or user wants a point in time.
- **File.** Write the returned `ics_text` as UTF-8 bytes, preserving its CRLF line endings. Deliver the file through the host's file or attachment facility. If files are unavailable, return the exact ICS as a code block with the suggested filename. Confirm the count, the first date, and the time zone used for timed entries. Importing or sending invitations is a separate action.

With a shell, place the event objects in a JSON array and run `skill-trials calendar events.json -o schedule.ics` to write the file locally.
