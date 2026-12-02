import csv
from io import StringIO
import unittest

from skill_trials.checks import Invalid, MAX_BYTES
from skill_trials.reconcile import reconcile_csv_exports


def rows(result):
    return list(csv.DictReader(StringIO(result["discrepancy_csv"], newline="")))


class ReconciliationTests(unittest.TestCase):
    def test_reconciles_real_records_across_header_and_row_reordering(self):
        before = '\ufeff주문,품목,수량,메모\r\n001,A,2,"서울,\r\n강남"\r\n001,B,1,\r\n010,A,0,삭제\r\n'
        after = '메모,수량,품목,주문\r\n,1,B,001\r\n추가,5,X,1\r\n"서울,\r\n강남",3,A,001\r\n'
        result = reconcile_csv_exports(before, after, ["주문", "품목"])
        self.assertEqual((result["before_rows"], result["after_rows"]), (3, 3))
        self.assertEqual(
            result["counts"], {"added": 1, "removed": 1, "changed": 1, "unchanged": 1}
        )
        changed, removed, added = rows(result)
        self.assertEqual((changed["key:주문"], changed["key:품목"]), ("001", "A"))
        self.assertEqual((changed["before:수량"], changed["after:수량"]), ("2", "3"))
        self.assertEqual(
            (changed["before:메모"], changed["after:메모"]),
            ("서울,\r\n강남", "서울,\r\n강남"),
        )
        self.assertEqual((changed["before_line"], changed["after_line"]), ("2", "4"))
        self.assertEqual(
            (
                removed["change"],
                removed["before_line"],
                removed["before:수량"],
                removed["after_line"],
            ),
            ("removed", "5", "0", ""),
        )
        self.assertEqual(
            (
                added["change"],
                added["key:주문"],
                added["before_line"],
                added["after:수량"],
            ),
            ("added", "1", "", "5"),
        )

    def test_no_difference_header_only_report_and_key_only_exports(self):
        result = reconcile_csv_exports(
            "id,n\n001,01\n2,\n", "n,id\n,2\n01,001\n", ["id"]
        )
        self.assertEqual(result["counts"]["unchanged"], 2)
        self.assertEqual(
            result["discrepancy_csv"],
            "change,before_line,after_line,key:id,before:n,after:n\r\n",
        )
        added = reconcile_csv_exports("id\n", "id\n1\n", ["id"])
        self.assertEqual(
            rows(added),
            [{"change": "added", "before_line": "", "after_line": "2", "key:id": "1"}],
        )

    def test_duplicate_key_reports_both_physical_lines_and_input(self):
        text = 'id,text\n1,"x\ny"\n1,z\n'
        for side, args in (
            ("before_csv", (text, "id,text\n")),
            ("after_csv", ("id,text\n", text)),
        ):
            with (
                self.subTest(side=side),
                self.assertRaisesRegex(Invalid, side + r" lines 2 and 4"),
            ):
                reconcile_csv_exports(*args, ["id"])

    def test_blank_keys_and_malformed_schema_fail_before_report(self):
        sample = "id,value\n"
        failures = [
            ("id,value\n   ,unassigned\n", ["id"], "blank key"),
            ("id,n\n", ["id"], "same named columns"),
            ("id,id\n", ["id"], "duplicate column"),
            ("id,\n", ["id"], "name for every"),
            ("other,value\n", ["id"], "missing key"),
            ('id,value\n1,"unterminated', ["id"], "starting at line 2"),
            ("id,value\n1,v,extra", ["id"], "line 2 has 3"),
            (sample, [], "one or more"),
            (sample, ["id", "id"], "distinct"),
            (sample + "한" * (MAX_BYTES // 3 + 1), ["id"], "UTF-8 bytes"),
        ]
        for text, keys, message in failures:
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(Invalid, message),
            ):
                reconcile_csv_exports(sample, text, keys)
