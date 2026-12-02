---
name: verify-plugin-hook
description: Use when a local plugin hook exits successfully but makes the wrong decision, loses state, or changes behavior across transcript formats.
---

If the host advertises a hook matching the request, call `run_registered_hook` with its label. Check the returned event IDs, status and problems. To compare two registered versions, send the returned receipts to `compare_trial_receipts`.

To make a new local trial, pick one event, its expected return decision, and a file expected to remain present or become absent afterward. Use a fabricated transcript and disposable state files. Choose the installed hook's trusted executable. Turn relative script arguments into absolute paths because the runner creates a fresh working directory.

Build a version 1 plan with initial UTF-8 `files` and ordered `events`. Each event has an `id`, a JSON `input` sent to stdin, and `expect` containing the integer `exit`, JSON value `checks`, and a map named `files` for the post-event state. A stdout check is `{"pointer":"/decision","equals":"block"}`. A file check is `{"active.json":"present"}`. Use `"unchanged"` for a seeded file whose exact initial bytes must survive. Use `hook --explain` to inspect a failed decision or file state with synthetic inputs. Use an empty array or object for the unneeded field. At least one observation beyond the exit code is required.

Run `skill-trials hook plan.json -- PROGRAM ARG …`. One plan shares a fresh directory across its events. To compare alternatives such as compact and spaced JSONL or tagged and plain completion text, run separate plans with fresh starting state. For a repeatable lifecycle, test one allowed continuation and its eventual completion. Keep any iteration limit short.

Report the decision, observed file state and whether another event succeeded on the same state. Direct execution verifies the script's behavior for the supplied inputs. Host installation and automatic delivery of real events require a separate host check.

For Claude Code Setup or SessionStart hooks, install the plugin in a disposable profile and run `claude --init-only`. Check a marker written by each expected event. Try a plugin directory containing a space and execute the literal command from the installed manifest. An exit code of zero can accompany an unmatched event or a script that never starts. Other events need their own host trigger.

To measure a hook change, run the same plan against each version and save both receipts. Use `compare_trial_receipts` over MCP or `skill-trials compare before.json after.json` to identify newly passing events, regressions and events still unverified.
