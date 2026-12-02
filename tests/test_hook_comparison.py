import copy
import json
import sys
import unittest

from skill_trials.checks import Invalid
from skill_trials.hooks import run_hook
from skill_trials.trials import compare


class HookComparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.plan = {
            "version": 1,
            "files": {"draft.txt": "private content"},
            "events": [
                {
                    "id": "review",
                    "input": {},
                    "expect": {
                        "exit": 0,
                        "checks": [{"pointer": "/decision", "equals": "block"}],
                        "files": {"draft.txt": "unchanged"},
                    },
                },
                {
                    "id": "recheck",
                    "input": {},
                    "expect": {
                        "exit": 0,
                        "checks": [],
                        "files": {"draft.txt": "present"},
                    },
                },
            ],
        }
        cls.good = run_hook(
            cls.plan, [sys.executable, "-c", 'print(\'{"decision":"block"}\')']
        )
        cls.bad = run_hook(
            cls.plan,
            [sys.executable, "-c", 'print(\'{"decision":"private response"}\')'],
            explain=True,
        )

    def test_two_real_replies_show_improvements_and_regressions_without_private_values(
        self,
    ):
        improved = compare(self.bad, self.good)
        self.assertEqual(improved["format"], "skill-trials/hook-comparison-v1")
        self.assertEqual(improved["newly_passing"], ["review"])
        self.assertEqual(
            improved["changes"], [{"id": "review", "before": "fail", "after": "pass"}]
        )
        self.assertEqual(improved["still_unverified"], [])
        text = json.dumps(improved)
        for private in (
            "draft.txt",
            "private response",
            "private content",
            "/decision",
        ):
            self.assertNotIn(private, text)
        self.assertEqual(compare(self.good, self.bad)["regressions"], ["review"])
        self.assertEqual(compare(self.good, self.good)["changes"], [])

    def test_start_failure_preserves_unverified_order(self):
        missing = run_hook(self.plan, ["/no-such-skill-trials-test-executable"])
        result = compare(self.good, missing)
        self.assertEqual(result["still_unverified"], ["review", "recheck"])
        self.assertEqual(result["regressions"], ["review", "recheck"])

    def test_malformed_mixed_or_different_inputs_are_rejected(self):
        def wrong_exit(r):
            r["events"][0]["exit"] = False

        for mutate in (
            wrong_exit,
            lambda r: r["events"][0].pop("exit"),
            lambda r: r["events"][0].update(problems=[{"code": "value_mismatch"}]),
            lambda r: r["events"][0].update(id="recheck"),
            lambda r: r.update(status="fail"),
            lambda r: r.update(plan_sha256="0" * 64),
            lambda r: r["events"].reverse(),
            lambda r: r.update(format="skill-trials/receipt-v1"),
        ):
            other = copy.deepcopy(self.good)
            mutate(other)
            with self.subTest(other=other), self.assertRaises(Invalid):
                compare(self.good, other)
