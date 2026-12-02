import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from skill_trials import copies


@unittest.skipUnless(os.name == "posix", "descriptor-relative copy comparison")
class BundleCopies(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.reference = self.base / "원본"
        self.candidate = self.base / "unpacked copy"
        self.reference.mkdir()
        self.candidate.mkdir()

    def compare(self):
        return copies.compare_bundles(self.reference, self.candidate)

    def test_identical_copy_and_same_root_with_empty_dir_and_unusual_paths(self):
        for root in (self.reference, self.candidate):
            (root / "빈 폴더").mkdir()
            (root / "팀 파일.txt").write_bytes(b"same\0data")
        for copy in (self.reference, self.candidate):
            result = copies.compare_bundles(self.reference, copy)
            self.assertEqual(result["status"], "pass")
            self.assertTrue(result["complete"])
            self.assertEqual(result["difference_count"], 0)
            self.assertEqual(result["scanned"]["candidate"], {"entries": 2, "bytes": 9})

    def test_missing_code_span_target_and_changed_file_with_same_length(self):
        secret = "private contents"
        for root in (self.reference, self.candidate):
            (root / "SKILL.md").write_text("Read `template.json`.")
        (self.reference / "template.json").write_text("{}")
        (self.reference / "자료").write_text(secret)
        (self.candidate / "자료").write_text(secret.upper())
        result = self.compare()
        self.assertEqual(result["status"], "fail")
        self.assertEqual(
            result["differences"],
            [
                {"path": "template.json", "code": "missing"},
                {"path": "자료", "code": "changed"},
            ],
        )
        self.assertNotIn(secret, json.dumps(result))
        self.assertNotIn(str(self.base), json.dumps(result))

    def test_empty_dir_missing_file_type_and_extra_hidden_cache(self):
        (self.reference / "docs").mkdir()
        (self.reference / "resources").mkdir()
        (self.candidate / "resources").write_bytes(b"")
        (self.candidate / ".cache").write_bytes(b"")
        result = self.compare()
        self.assertEqual(
            result["differences"],
            [
                {"path": ".cache", "code": "extra"},
                {"path": "docs", "code": "missing"},
                {"path": "resources", "code": "type"},
            ],
        )

    def test_executable_bits_are_part_of_file_comparison(self):
        for root in (self.reference, self.candidate):
            (root / "hook").write_bytes(b"hook")
        (self.reference / "hook").chmod(0o755)
        (self.candidate / "hook").chmod(0o644)
        self.assertEqual(
            self.compare()["differences"], [{"path": "hook", "code": "changed"}]
        )

    def test_links_are_compared_as_strings_without_reading_targets(self):
        for root in (self.reference, self.candidate):
            (root / "absent").symlink_to("../outside-secret-name")
            (root / "loop").symlink_to(".")
        self.assertEqual(self.compare()["status"], "pass")
        (self.candidate / "absent").unlink()
        (self.candidate / "absent").symlink_to("../another-secret-name")
        result = self.compare()
        self.assertEqual(result["differences"], [{"path": "absent", "code": "changed"}])
        self.assertEqual(
            result["scanned"]["reference"]["bytes"], len("../outside-secret-name") + 1
        )
        self.assertNotIn("secret-name", json.dumps(result))
        (self.base / "symlink-root").symlink_to(self.reference)
        result = copies.compare_bundles(self.base / "symlink-root", self.candidate)
        self.assertEqual(result["status"], "review")
        self.assertFalse(result["complete"])

    def test_failure_to_open_a_real_file_is_incomplete(self):
        path = self.reference / "blocked"
        path.write_bytes(b"private")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        if os.access(path, os.R_OK):
            self.skipTest("process can override read permissions")
        result = self.compare()
        self.assertEqual(result["status"], "review")
        self.assertFalse(result["complete"])
        self.assertIsNone(result["difference_count"])
        self.assertEqual(result["differences"], [])
        self.assertEqual(
            result["issues"],
            [{"side": "reference", "code": "unreadable", "path": "blocked"}],
        )

    def test_special_files_do_not_block_or_pass(self):
        for root in (self.reference, self.candidate):
            os.mkfifo(root / "pipe")
        result = self.compare()
        self.assertEqual(result["status"], "review")
        self.assertEqual(
            [issue["code"] for issue in result["issues"]], ["unsupported_entry"] * 2
        )

    def test_cap_is_an_incomplete_scan_and_detail_limit_preserves_total(self):
        for i in range(4):
            (self.reference / str(i)).write_bytes(b"abcd")
        with patch.object(copies, "_MAX_ENTRIES", 3):
            result = self.compare()
            self.assertEqual(result["scanned"]["reference"]["entries"], 3)
            self.assertEqual(result["issues"][0]["code"], "entry_limit")
            self.assertFalse(result["complete"])
        with patch.object(copies, "_MAX_BYTES", 5):
            result = self.compare()
            self.assertEqual(result["scanned"]["reference"]["bytes"], 4)
            self.assertEqual(result["issues"][0]["code"], "byte_limit")
            self.assertEqual(result["status"], "review")
        with patch.object(copies, "_MAX_DETAILS", 2):
            result = self.compare()
            self.assertTrue(result["complete"])
            self.assertEqual(result["difference_count"], 4)
            self.assertEqual(
                [item["path"] for item in result["differences"]], ["0", "1"]
            )

    def test_content_changing_while_read_needs_review(self):
        path = self.reference / "live"
        path.write_bytes(b"initial")
        read = os.read

        def read_and_append(fd, size):
            data = read(fd, size)
            with path.open("ab") as stream:
                stream.write(b"!")
            return data

        with patch.object(os, "read", side_effect=read_and_append):
            result = self.compare()
        self.assertEqual(result["status"], "review")
        self.assertEqual(
            result["issues"],
            [{"side": "reference", "code": "changed_during_scan", "path": "live"}],
        )
