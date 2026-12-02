import json
import tempfile
import unittest
from pathlib import Path

from skill_trials.portable import inspect_bundle


class PortabilityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "test plugin"
        self.root.mkdir()

    def write(self, name, value):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            value if isinstance(value, str) else json.dumps(value), encoding="utf-8"
        )
        return path

    def codes(self, result):
        return {finding["code"] for finding in result["findings"]}

    def test_apps_must_reference_a_json_file(self):
        self.write(".codex-plugin/plugin.json", {"apps": "./assets"})
        (self.root / "assets").mkdir()
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"expected_app_config"})
        self.write(".codex-plugin/plugin.json", {"apps": "./apps.json"})
        self.write("apps.json", "[]")
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"invalid_json_object"})
        self.write("apps.json", {"apps": {}})
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")

    def test_claude_hook_commands_are_checked_without_evaluating_shell(self):
        self.write(".claude-plugin/plugin.json", {})
        self.write(
            "hooks/hooks.json",
            {
                "hooks": {
                    "Stop": [
                        {
                            "hooks": [
                                {
                                    "type": "command",
                                    "command": 'bash "${CLAUDE_PLUGIN_ROOT}/hooks/check state.sh"',
                                },
                                {
                                    "type": "command",
                                    "command": 'echo "${CLAUDE_PLUGIN_ROOT}/this-is-text"',
                                },
                            ]
                        }
                    ]
                }
            },
        )
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"missing_path"})
        self.write("hooks/check state.sh", "exit 0")
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")

    def test_explicit_license_reference_and_spdx_identifier(self):
        self.write(
            "SKILL.md", "---\nlicense: Complete terms in LICENSE.txt\n---\n# Check"
        )
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"missing_path"})
        self.write("LICENSE.txt", "fixture")
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")
        self.write("SKILL.md", "---\nlicense: MIT\n---\nlicense: See missing/LICENSE")
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")

    def test_hook_script_quoting_with_an_absolute_interpreter(self):
        self.write(".claude-plugin/plugin.json", {"name": "events"})
        self.write("marker.py", "pass")
        root = "${CLAUDE_PLUGIN_ROOT}"
        for command, shell, expected in (
            (f'/usr/bin/python3 "{root}/marker.py"', "bash", set()),
            (f"/usr/bin/python3 {root}/marker.py", "bash", {"unquoted_plugin_root"}),
            (f"{root}/marker.py", "bash", {"unquoted_plugin_root"}),
            (f'"{root}/marker.py" {root}/argument', "bash", set()),
            (f"/usr/bin/python3 {root}/marker.py", "powershell", set()),
            (f'/usr/bin/python3 "{root}/missing.py"', "bash", {"missing_path"}),
        ):
            with self.subTest(command=command, shell=shell):
                self.write(
                    "hooks/hooks.json",
                    {
                        "hooks": {
                            "Setup": [
                                {
                                    "hooks": [
                                        {
                                            "type": "command",
                                            "command": command,
                                            "shell": shell,
                                        }
                                    ]
                                }
                            ]
                        }
                    },
                )
                self.assertEqual(self.codes(inspect_bundle(self.root)), expected)

    def test_missing_icon_and_empty_skills_directory_in_relocated_package(self):
        self.write(
            ".codex-plugin/plugin.json",
            {"skills": "./skills", "interface": {"logo": "./icon.svg"}},
        )
        (self.root / "skills").mkdir()
        broken = inspect_bundle(self.root)
        self.assertEqual(broken["status"], "fail")
        self.assertEqual(self.codes(broken), {"missing_path", "empty_skills_directory"})
        self.write("icon.svg", "<svg/>")
        self.write("skills/one/SKILL.md", "Check a sample input.")
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")

    def test_standalone_skill_file_and_missing_bundle(self):
        self.write("one/SKILL.md", "[fixture](fixture.md)")
        path = self.root / "one/SKILL.md"
        self.assertEqual(self.codes(inspect_bundle(path)), {"missing_path"})
        self.write("one/fixture.md", "example")
        self.assertEqual(inspect_bundle(path)["status"], "pass")
        self.assertEqual(
            self.codes(inspect_bundle(self.root / "absent")), {"bundle_not_directory"}
        )

    def test_checkout_path_detected_after_relocation(self):
        self.write(".codex-plugin/plugin.json", {"mcpServers": "./.mcp.json"})
        manifest = self.write(
            ".mcp.json",
            {
                "mcpServers": {
                    "service": {
                        "command": "/Users/developer/project/tool",
                    }
                }
            },
        )
        self.root = self.root.rename(self.root.with_name("installed plugin"))
        result = inspect_bundle(self.root)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(result["findings"][0]["path"], manifest.name)
        self.assertEqual(self.codes(result), {"checkout_absolute_path"})

    def test_relocated_claude_plugin_argument_with_space(self):
        self.write(
            ".claude-plugin/plugin.json",
            {
                "mcpServers": {
                    "service": {
                        "command": "node",
                        "args": ["${CLAUDE_PLUGIN_ROOT}/code/start here.js"],
                    }
                }
            },
        )
        self.write("code/start here.js", "")
        self.root = self.root.rename(self.root.with_name("installed plugin"))
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")
        (self.root / "code/start here.js").unlink()
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"missing_path"})

    def test_installed_data_and_system_program_review(self):
        self.write(".claude-plugin/plugin.json", {})
        self.write(
            ".mcp.json",
            {
                "mcpServers": {
                    "service": {
                        "command": "/usr/bin/python3",
                        "args": ["${CLAUDE_PLUGIN_DATA}/local.json"],
                    }
                }
            },
        )
        result = inspect_bundle(self.root)
        self.assertEqual(result["status"], "review")
        self.assertEqual(self.codes(result), {"host_runtime_path"})

    def test_skill_links_and_examples(self):
        self.write(".codex-plugin/plugin.json", {"skills": "./custom"})
        self.write(
            "custom/a/SKILL.md",
            "\n".join(
                [
                    '[help](<../b/guide file.md> "Help") [encoded](../b/guide%20file.md#top)',
                    "[site](https://example.com) [anchor](#syntax)",
                    "`[sample](missing.md)`",
                    "~~~~md",
                    "[sample](sample.md)",
                    "~~~",
                    "[sample](sample2.md)",
                    "~~~~",
                ]
            ),
        )
        self.write("custom/b/guide file.md", "# Intro")
        self.assertEqual(inspect_bundle(self.root)["status"], "pass")

    def test_absolute_home_argument_windows(self):
        self.write(".codex-plugin/plugin.json", {"mcpServers": "./.mcp.json"})
        self.write(
            ".mcp.json",
            {
                "mcpServers": {
                    "service": {
                        "command": r"C:\Users\dev\tool.exe",
                    }
                }
            },
        )
        self.assertEqual(
            self.codes(inspect_bundle(self.root)), {"checkout_absolute_path"}
        )

    def test_skill_symlink_escape_and_missing_link(self):
        (self.root.parent / "other.md").write_text("other")
        (self.root / "ref.md").symlink_to(self.root.parent / "other.md")
        self.write("SKILL.md", "[other](ref.md) [new](missing.md)")
        result = inspect_bundle(self.root)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(self.codes(result), {"outside_bundle", "missing_path"})
        self.assertEqual({f["path"] for f in result["findings"]}, {"SKILL.md"})

    def test_absolute_symlink_to_bundled_asset_breaks_on_move(self):
        target = self.write("docs/original.md", "content")
        link = self.root / "docs" / "copy.md"
        link.symlink_to(target)
        self.write("SKILL.md", "[help](docs/copy.md)")
        self.assertTrue(link.exists())
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"absolute_symlink"})
        self.root = self.root.rename(self.root.with_name("new location"))
        self.assertFalse((self.root / "docs/copy.md").exists())

    def test_skill_evidence_lists_the_files_actually_read(self):
        self.write(".claude-plugin/plugin.json", {})
        self.write("skills/review/SKILL.md", "Use this [file](a$20.md)")
        self.write("skills/review/a$20.md", "evidence")
        result = inspect_bundle(self.root)
        self.assertEqual(result["status"], "pass")
        self.assertEqual(
            result["inspected_files"],
            [".claude-plugin/plugin.json", "skills/review/SKILL.md"],
        )

    def test_failure_takes_precedence(self):
        self.write(
            ".claude-plugin/plugin.json",
            {"mcpServers": ["./unknown.mcpb", "./bad.json"]},
        )
        self.write("unknown.mcpb", "")
        self.write("bad.json", "not JSON")
        result = inspect_bundle(self.root)
        self.assertEqual(result["status"], "fail")
        self.assertEqual(
            self.codes(result), {"uninspected_component", "invalid_json_object"}
        )

    def test_unrecognized_input_and_oversized_file(self):
        self.assertEqual(inspect_bundle(self.root)["status"], "review")
        self.write("SKILL.md", "x" * 1_000_001)
        self.assertEqual(self.codes(inspect_bundle(self.root)), {"size_limit"})


if __name__ == "__main__":
    unittest.main()
