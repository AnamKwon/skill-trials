# Skill Trials

Find a widely starred agent skill and try it on a real task, verify what a local MCP server returns, check whether a shared plugin can find its files, or replay a plugin hook against a synthetic transcript. The four skills guide you through concrete inputs, expected outcomes and repeatable checks.

Install the Skill Trials Python package from its checkout or wheel using Python 3.11 or later. Make the installed `skill-trials` executable available on your host's PATH. If the server is missing, run `skill-trials doctor skill-trials` in the host's environment. The included server provides `find_catalog_skills`, `inspect_trial_plan` and `compare_trial_receipts`.

Try asking “Verify whether this local MCP server preserves a multiline CSV field” or “Check whether this plugin still works after copying it to a directory with spaces.” Share only synthetic test data or inputs you intend to inspect.

The plugin and its bundled skills are distributed under Apache-2.0. [License](LICENSE)
