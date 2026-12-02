import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
import venv

from skill_trials.host import check_host


class HostTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def test_real_venv_bin_changes_lookup(self):
        empty = self.root / "empty host path"
        empty.mkdir()
        environment = self.root / "isolated venv"
        venv.EnvBuilder(with_pip=False).create(environment)
        binary = environment / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python"
        )
        self.assertTrue(binary.is_file())
        before = check_host(binary.name, str(empty))
        after_path = os.pathsep.join((str(empty), str(binary.parent)))
        after = check_host(binary.name, after_path)
        self.assertEqual(
            (before["status"], before["code"]), ("fail", "command_not_found")
        )
        self.assertEqual((after["status"], after["code"]), ("pass", "command_found"))
        self.assertEqual(after["resolved"], shutil.which(binary.name, path=after_path))
        self.assertEqual(after["resolved"], str(binary))

    def test_absolute_path_ignores_path_and_preserves_venv_link(self):
        result = check_host(sys.executable, "irrelevant\0search")
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["resolved"], sys.executable)

    def test_invalid_and_missing_commands(self):
        self.assertEqual(check_host("")["code"], "invalid_command")
        self.assertEqual(check_host("program\0args")["code"], "invalid_command")
        self.assertEqual(check_host("program", "\0")["code"], "invalid_search_path")
        self.assertEqual(
            check_host(str(self.root / "program"), str(Path(sys.executable).parent))[
                "status"
            ],
            "fail",
        )

    def test_no_environment_dump(self):
        directory = self.root / "private-path-placeholder"
        self.assertNotIn(
            str(directory), json.dumps(check_host("missing-xyz", str(directory)))
        )

    @unittest.skipIf(os.name == "nt", "POSIX executable mode and filename assumptions")
    def test_skip_non_executable_and_select_next_executable(self):
        first = self.root / "first"
        second = self.root / "second"
        first.mkdir()
        second.mkdir()
        name = "some program"
        (first / name).touch(mode=0o600)
        self.assertEqual(check_host(name, str(first))["code"], "command_not_executable")
        (second / name).touch(mode=0o700)
        result = check_host(name, os.pathsep.join((str(first), str(second))))
        self.assertEqual(
            (result["status"], result["resolved"]), ("pass", str(second / name))
        )

    @unittest.skipIf(os.name == "nt", "POSIX empty PATH semantics")
    def test_relative_and_empty_entries_can_change_host_selection(self):
        name = "fixture-command"
        (self.root / name).touch(mode=0o700)
        relative = os.path.relpath(self.root)
        selected = check_host(name, relative)
        self.assertEqual(selected["code"], "working_directory_dependent")
        self.assertTrue(os.path.samefile(selected["resolved"], self.root / name))
        for earlier in (relative + "-elsewhere", ""):
            result = check_host(name, os.pathsep.join((earlier, str(self.root))))
            self.assertEqual(result["status"], "review")
        self.assertEqual(
            check_host(name, os.pathsep.join((str(self.root), "")))["status"], "pass"
        )

    @unittest.skipIf(os.name == "nt", "POSIX executable mode")
    def test_explicit_relative_path_never_falls_back_to_path(self):
        relative = os.path.relpath(self.root / "program")
        self.assertEqual(check_host(relative, str(self.root))["status"], "fail")
        (self.root / "program").touch(mode=0o700)
        self.assertEqual(
            check_host(relative, str(self.root))["code"], "working_directory_dependent"
        )
        self.assertEqual(check_host("./program", str(self.root))["status"], "fail")

    def test_directory_is_not_an_executable_file(self):
        self.assertEqual(check_host(str(self.root))["code"], "command_not_executable")

    @unittest.skipIf(os.name == "nt", "POSIX PATH and FIFO behavior")
    def test_special_file_does_not_hide_later_program_and_nothing_runs(self):
        earlier = self.root / "earlier"
        later = self.root / "later"
        earlier.mkdir()
        later.mkdir()
        name = "fixture"
        os.mkfifo(earlier / name)
        (earlier / name).chmod(0o700)
        program = later / name
        program.write_text('#!/bin/sh\ntouch "$0.was-run"\n')
        program.chmod(0o700)
        path = os.pathsep.join((str(earlier), str(later) + os.sep, ""))
        result = check_host(name, path)
        self.assertEqual((result["status"], result["resolved"]), ("pass", str(program)))
        self.assertFalse((later / "fixture.was-run").exists())
