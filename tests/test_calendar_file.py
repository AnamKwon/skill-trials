from unittest import TestCase

from skill_trials.calendar_file import build_calendar_file


class CalendarFileTests(TestCase):
    def test_timed_agenda_and_date_range(self):
        output = build_calendar_file(
            [
                {
                    "title": "서울 출발",
                    "start": "2027-03-05T09:30+09:00",
                    "end": "2027-03-05T02:00Z",
                },
                {"title": "전시회", "start": "2027-03-06", "end": "2027-03-09"},
                {"title": "접수일", "start": "2027-03-09"},
            ]
        )
        self.assertEqual((output["filename"], output["count"]), ("schedule.ics", 3))
        lines = output["ics_text"].split("\r\n")
        self.assertIn("DTSTART:20270305T003000Z", lines)
        self.assertIn("DTEND:20270305T020000Z", lines)
        self.assertIn("DTSTART;VALUE=DATE:20270306", lines)
        self.assertIn("DTEND;VALUE=DATE:20270309", lines)
        self.assertEqual(lines.count("BEGIN:VEVENT"), 3)
        self.assertEqual(sum(x.startswith("DTEND") for x in lines), 2)
        self.assertEqual(lines[-2:], ["END:VCALENDAR", ""])

    def test_folded_unicode_and_text_property_escaping(self):
        summary = "협업🙂" * 30
        text = build_calendar_file(
            [
                {
                    "title": summary,
                    "start": "2027-03-09",
                    "location": "서울, B;2",
                    "description": "준비\\검토\r\nBEGIN:VALARM\r완료",
                }
            ]
        )["ics_text"]
        lines = text.split("\r\n")
        self.assertTrue(all(len(line.encode("utf-8")) <= 75 for line in lines))
        self.assertGreater(sum(line.startswith(" ") for line in lines), 1)
        self.assertIn("SUMMARY:" + summary, text.replace("\r\n ", ""))
        self.assertIn(r"LOCATION:서울\, B\;2", lines)
        self.assertIn(r"DESCRIPTION:준비\\검토\nBEGIN:VALARM\n완료", lines)
        self.assertNotIn("BEGIN:VALARM", lines)

    def test_stable_identity_after_reorder_or_edit(self):
        def ids(events, namespace="conference"):
            return [
                line
                for line in build_calendar_file(events, namespace)["ics_text"].split(
                    "\r\n"
                )
                if line.startswith("UID:")
            ]

        first = {"title": "Registration", "start": "2027-03-05", "event_id": "event-1"}
        second = {"title": "Lunch", "start": "2027-03-05T12:00+09:00"}
        rescheduled = dict(first, start="2027-03-06", title="Late registration")
        self.assertEqual(ids([first, second]), ids([second, rescheduled])[::-1])
        self.assertEqual(ids([second]), ids([dict(second, start="2027-03-05T03:00Z")]))
        self.assertNotEqual(ids([first]), ids([first], "another-conference"))
        with self.assertRaisesRegex(ValueError, "duplicate"):
            build_calendar_file([first, rescheduled])

    def test_invalid_source_times_and_properties(self):
        for row in [
            {"start": "2027-03-05T09:30"},
            {"start": "2027-03-05T09:30-00:00"},
            {"start": "2027-02-29"},
            {"start": "2027-03-05T09:30+09:75"},
            {"start": "2027-03-05T09:30:00.9Z"},
            {"start": "2027-03-05", "end": "2027-03-05T12:00Z"},
            {"start": "2027-03-05T09:00+09:00", "end": "2027-03-05T00:00Z"},
            {"start": "2027-03-05", "unknown_location": "B"},
            {"start": "2027-03-05", "location": "\x00Hall"},
            {"start": "2027-03-05", "title": " "},
        ]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                build_calendar_file([{"title": "예약", **row}])
        with self.assertRaises(ValueError):
            build_calendar_file([])
