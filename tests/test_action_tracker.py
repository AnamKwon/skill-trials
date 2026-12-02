import csv
from io import StringIO
import unittest

from skill_trials.action_tracker import build_action_tracker
from skill_trials.checks import Invalid


class ActionTrackerTests(unittest.TestCase):
    def test_uses_final_assignment_and_retains_pending_work(self):
        notes = (
            "민지: 제가 목요일에 견적을 보낼게요.\n수빈: 다음 안건입니다.\n"
            "민지: 정정할게요. 금요일까지요.\n진행: 포장 사진도 다시 찍기로 합시다."
        )
        quote = [
            "민지: 제가 목요일에 견적을 보낼게요.",
            "민지: 정정할게요. 금요일까지요.",
        ]
        result = build_action_tracker(
            notes,
            [
                {
                    "task": "견적 보내기",
                    "owner": "민지",
                    "due": "금요일",
                    "evidence": quote,
                },
                {
                    "task": "포장 사진 재촬영",
                    "evidence": "포장 사진도 다시 찍기로 합시다.",
                },
            ],
            language="ko",
        )
        rows = list(csv.DictReader(StringIO(result["csv"], newline="")))
        self.assertEqual(
            rows[0],
            {
                "task": "견적 보내기",
                "owner": "민지",
                "due": "금요일",
                "evidence": "\n[…]\n".join(quote),
            },
        )
        self.assertEqual((rows[1]["owner"], rows[1]["due"]), ("", ""))
        self.assertEqual(
            (
                result["action_count"],
                result["unassigned_count"],
                result["undated_count"],
            ),
            (2, 1, 1),
        )
        self.assertIn("담당 미정 | 기한 미정", result["markdown"])
        self.assertNotIn("다음 안건", result["markdown"])

    def test_quotes_and_table_characters_roundtrip(self):
        text = '민지: "<지도>", A|B\\C\r\n*둘* 모두 수정'
        row = {"task": "수정 A|B", "owner": "민지", "due": None, "evidence": text}
        result = build_action_tracker(text, [row])
        (exported,) = csv.DictReader(StringIO(result["csv"], newline=""))
        self.assertEqual(exported["evidence"], text)
        markdown_row = result["markdown"].splitlines()[-1]
        self.assertEqual(markdown_row.count("|"), 5)
        self.assertIn("&lt;지도&gt;", markdown_row)
        self.assertIn("&#124;", markdown_row)
        self.assertIn("<br>", markdown_row)
        self.assertIn("&#42;둘&#42;", markdown_row)

    def test_empty_meeting_has_header_only_csv(self):
        result = build_action_tracker("Thanks, everyone.", [], "en")
        self.assertEqual(result["action_count"], 0)
        self.assertIn("No action items", result["markdown"])
        self.assertEqual(
            list(csv.reader(StringIO(result["csv"]))),
            [["task", "owner", "due", "evidence"]],
        )

    def test_rejects_untraceable_evidence_or_attribution(self):
        transcript = "Kim: Check copy.\nFinal deadline Friday.\nLee: Separate topic."
        base = {
            "task": "Check copy",
            "evidence": ["Kim: Check copy.", "Final deadline Friday."],
        }
        for change in (
            {"owner": "Lee"},
            {"due": "Thursday"},
            {"due": "  "},
            {"evidence": "I'll check copy"},
            {"evidence": ["Friday", "Kim:"]},
            {"evidence": ["Kim:", "Kim:"]},
            {"evidence": []},
            {"evidence": "    "},
        ):
            with (
                self.subTest(change=change),
                self.assertRaisesRegex(Invalid, "Action 1"),
            ):
                build_action_tracker(transcript, [{**base, **change}])

    def test_rejects_invalid_direct_json_inputs(self):
        for row in (
            {"task": " ", "evidence": "confirmed"},
            {"task": "send"},
            {"task": "send", "evidence": "confirmed", "owner": 123},
            {"task": "send", "evidence": "confirmed", "deadline": "today"},
            3,
        ):
            with self.subTest(row=row), self.assertRaisesRegex(Invalid, "Action 1"):
                build_action_tracker("confirmed", [row])
        with self.assertRaisesRegex(Invalid, "language"):
            build_action_tracker("", [], "fr")
        with self.assertRaisesRegex(Invalid, "array"):
            build_action_tracker("", {})
