# Skill Trials

[한국어](README.ko.md)

Give Codex or Claude Code your meeting notes, two order exports, or a confirmed schedule. The plugin creates files you can hand to a teammate.

| Ask your assistant | What it produces | Open a finished example |
|---|---|---|
| “Turn these notes into an action list. Show who agreed to what and quote the decision.” | A Markdown tracker and CSV. Missing owners and dates stay open. | [Meeting tracker](examples/work/action-list.md) · [CSV](examples/work/action-list.csv) |
| “Compare yesterday’s and today’s order exports by order ID.” | A discrepancy CSV showing added, removed and changed orders with their before/after values. | [Order changes](examples/work/order-changes.csv) |
| “Make an importable calendar from these Seoul appointments and the all-day launch.” | An RFC 5545 calendar file with timed and all-day events. | [Calendar file](examples/work/team-calendar.ics) |

## Install and try an example

In a Python 3.11+ virtual environment:

```sh
python -m pip install https://github.com/AnamKwon/skill-trials/releases/download/v0.3.0/skill_trials-0.3.0-py3-none-any.whl
skill-trials export ./trial-marketplace
cd ./trial-marketplace
skill-trials reconcile examples/work/orders-before.csv examples/work/orders-after.csv --key 주문번호 -o changes.csv
```

This creates a new CSV with three discrepancies from the bundled order exports. You can replace the paths and the key column with your own. [Release downloads and checksums](https://github.com/AnamKwon/skill-trials/releases/tag/v0.3.0)

## Connect your host

After installing the wheel, make its `skill-trials` command available on the host’s PATH. For Codex, add the tagged marketplace:

```sh
codex plugin marketplace add https://github.com/AnamKwon/skill-trials.git --ref v0.3.0
codex plugin add skill-trials@skill-trials-local
```

For Claude Code, register the GitHub marketplace and install the plugin:

```sh
claude plugin marketplace add https://github.com/AnamKwon/skill-trials.git
claude plugin install skill-trials@skill-trials-local
```

## Create files from the command line

From the exported marketplace or source checkout:

```sh
skill-trials action-tracker examples/work/meeting.md examples/work/actions.json --language ko --format markdown -o tasks.md
skill-trials action-tracker examples/work/meeting.md examples/work/actions.json --language ko --format csv -o tasks.csv
skill-trials calendar examples/work/schedule.json -o launch.ics
```

The meeting skill reads the notes and extracts the actions. The CLI accepts the extracted JSON, checks the quotations against the notes and writes a new file. The calendar skill resolves times with you when needed. Import the resulting ICS into your calendar app.

To use the three tools in another MCP client, configure a local stdio server with command `skill-trials` and argument `serve`. The tool names are `build_action_tracker`, `reconcile_csv_exports` and `build_calendar_file`.

<details>
<summary>Developer tools for testing MCP servers, hooks and plugin installations</summary>

## Run the verification examples

You need Python 3.11+ and a shell. From this directory:

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
skill-trials demo
skill-trials run examples/plan.json -- skill-trials serve
skill-trials inspect plugin
```

The demo sends a quoted multiline field to two real MCP server processes. It captures the incorrect count of 3, verifies that the corrected server returns 2 and lists the newly passing case. The sample plan then starts the included verification server, sends an invalid plan, then sends a valid one. The second reply must identify the tool and report exactly one case, one value check and zero expected errors. The command exits zero when both cases pass.

If you received a wheel, activate your virtual environment in the directory containing the wheel and run:

```sh
python -m pip install ./skill_trials-0.3.0-py3-none-any.whl
skill-trials export ./trial-marketplace
cd ./trial-marketplace
skill-trials run examples/agent-session.json -- skill-trials serve --registry "$PWD/examples/registry.json"
```

Use an absolute registry path in a GUI host that starts in a different directory. The export includes both guides and the files used by these examples.

## Check your tool

Choose a local command you trust. Replace the cases in [the sample](examples/plan.json) with tool names and inputs from your server. Pass the executable and its literal arguments after `--`. Use `--cwd DIR` to choose the server's working directory. Tools that create files should use a scratch directory. A trial executes the real calls in order.

```sh
skill-trials run plan.json --named-arguments -- my-server > before.json
# Replay after changing my-server, with identical plan bytes and fixture contents.
skill-trials run plan.json --named-arguments -- my-server > after.json
skill-trials compare before.json after.json
```

`--named-arguments` checks all cases before the first call. When a tool advertises named properties, every supplied top-level name must appear in that list. This catches silently ignored typos such as `resoluton`. Free-form tools that advertise additional arbitrary keys can use the default mode. The preflight does not validate types or nested schemas.

With the separate `practical-checks` catalog MCP installed, try `skill-trials run examples/popular-skill.json --named-arguments -- practical-checks`. It finds a reviewed skill from a repository with over 10,000 stars and checks the repository source, declared skill name and inspection status. The search uses a dated catalog snapshot. Refresh that catalog to test a newer observation.

To check which release script you launch, use a SHA-256 obtained from that release and the script's position in the literal command. For `python server.py` the script is argument 1. For example, `skill-trials run plan.json --expect-arg-sha256 "1=$RELEASE_SCRIPT_SHA256" -- python server.py` checks the file before startup and after exit. Relative script paths resolve from the target's working directory. An unexpected file is rejected before launch. You can compare two legitimately different release hashes using the same trial. The receipt covers the selected file at those two times. Imported modules and what a remote host runs require separate evidence. A registered trial accepts the same option as `"expect_arg_sha256":{"1":"<64 hex digits>"}`.

### Plan and receipt

- Each case has a unique `id`, a `tool`, literal JSON `arguments` and an `expect` object.
- `expect.is_error` matches the MCP tool error flag. A successful case also requires at least one `checks` assertion with a JSON `pointer`. Use `equals` for an exact value or `range` for an inclusive numeric threshold. For example, `{"pointer":"/stars","range":{"min":10001}}` accepts integer star counts above 10,000. A range can contain `min`, `max`, or both. Use `""` for the whole result. Array indices start at zero. Encode `/` as `~1` and `~` as `~0` inside a key.
- Assertions read structured content first, followed by single text blocks decoded as JSON or plain text. Other content is an array of wire-format blocks. A missing field differs from a present JSON null.
- A case reports `pass`, `fail`, `error` or `skipped`. A transport error can leave later cases unexecuted. The receipt includes case IDs, advertised server identity, plan digest and failure codes. Keep IDs and server metadata suitable for sharing. Arguments and return values stay out of the receipt.
- Comparison requires identical plan bytes and ordered IDs. For stable files, repeat `--fixture label=path` on each run. The receipt stores each public label and SHA-256. The run fails if its pre-run and post-run fingerprints differ. Comparison requires matching input fingerprints. Paths resolve from the CLI working directory. Record the executable revision separately when it matters. The CLI timeout defaults to ten seconds per protocol operation.
- Exit codes are 0 for pass, 1 for unsuccessful checks, 2 for invalid usage/input and 3 for portability findings that need review. A comparison exits 1 if the later receipt is unsuccessful.

## Codex plugin

The wheel includes all seven skills, the host manifests and the sample plans. From any directory with the installed console command, run `skill-trials export ./trial-marketplace` to extract them. Choose a new directory. Use `./trial-marketplace` as the marketplace path when installing from that export.

Keep the installed `skill-trials` executable on the Codex host's PATH. From this checkout, add its local marketplace and install the plugin:

```sh
codex plugin marketplace add .
codex plugin add skill-trials@skill-trials-local
```

The [verify-mcp-result](plugin/skills/verify-mcp-result/SKILL.md) and [check-plugin-portability](plugin/skills/check-plugin-portability/SKILL.md) skills cover result verification and distribution checks. Alongside the three productivity tools, the plugin exposes `find_catalog_skills`, `inspect_trial_plan` and `compare_trial_receipts` over stdio. You can also configure any compatible MCP host to launch `skill-trials serve`.

## Inspect a bundle

`skill-trials inspect /path/to/distributed/plugin` reads plugin metadata, skill references and MCP launch configuration. Open each reported file and use the finding code to locate a portability issue. After correcting it, move the bundle and run a real host task to check the resulting installation.

When a server reports a rejected request as a JSON-RPC error, use an expectation such as `{"rpc_error":-32602}` for invalid parameters. Skill Trials supports the standard method-not-found, invalid-params and internal-error codes on a named tool call. A missing local tool name, startup failure or timeout is a trial error. Keep a valid recovery call after the rejection when testing session health.

For local diagnosis, `run --explain` includes JSON Pointer, expected value and observed value for failed value checks. Each preview is limited to 512 characters. Keep that receipt private when the values contain personal or confidential data. The default receipt includes the check number and failure code.

If the skills appear in a host but their MCP tools are missing, run `skill-trials doctor skill-trials --path "<host PATH>"` using the PATH seen by that host. Add the installation's executable directory to that PATH and restart the host. Use the host's tool discovery to confirm both MCP tools appear.

## Verify a plugin hook

```sh
skill-trials hook examples/hook-plan.json -- python "$(pwd)/examples/review_hook.py"
```

The sample checks three real processes sharing a fresh project. An unapproved review preserves the pending checklist. Approval files it, and a repeated approval keeps it filed. Every event exits zero; only the returned fields and filesystem effects distinguish those outcomes.

Save the hook receipt before and after changing the script. Run `skill-trials compare before.json after.json` or pass the two receipts to the MCP tool `compare_trial_receipts`. The result identifies newly passing events, regressions and events that still need verification. Use identical plan inputs, including seed file contents, for both runs.

[The hook skill](plugin/skills/verify-plugin-hook/SKILL.md) describes how to replace the sample with an installed hook and a synthetic transcript. A hook runs with normal local process permissions. The temporary directory isolates its working files. Supply an already trusted program and literal arguments.

## Claude Code plugin

The same exported directory works with Claude Code. From a checkout, replace `./trial-marketplace` with `.`.

```sh
claude plugin validate ./trial-marketplace
claude plugin marketplace add ./trial-marketplace
claude plugin install skill-trials@skill-trials-local
claude mcp list
```

The plugin provides seven skills and six default MCP tools. Use `find_catalog_skills` to search the bundled snapshot by task and minimum repository stars. Confirm the server is connected in the host where you will use them. To identify a candidate for your own work, ask the host to find a heavily starred skill for a specific task, check its source and try it on an example. The [skill discovery and evaluation guide](plugin/skills/evaluate-popular-skill/SKILL.md) uses the host's web tools or a connected catalog.

## Try a workbook from a document skill

Install the optional reader with `python -m pip install '.[workbook]'` from source or `python -m pip install './skill_trials-0.3.0-py3-none-any.whl[workbook]'` from the directory containing the wheel. Run these from the exported marketplace or source project:

```sh
skill-trials run examples/workbook-plan.json -- python examples/workbook_server.py examples/tickets-no-cache.xlsx
skill-trials run examples/workbook-plan.json -- python examples/workbook_server.py examples/tickets-with-cache.xlsx
```

Both synthetic ticket workbooks contain the same formula. The first command exits 1 because the saved numeric result is missing. The second verifies the stored result of 13 and exits zero. The sample reads the selected workbook and leaves its bytes intact. The check covers a reader that uses stored values. Opening it in Excel and observing a recalculation is a separate test.

## Run the project's checks

```sh
python -m unittest discover -s tests -v
```

The suite exercises real stdio child processes, tool and protocol errors, hung peers, filesystem moves and wheel export behavior. The CI definition repeats the installed-package examples from outside the checkout.

## Use a trial from an LLM with MCP alone

Start `skill-trials serve --registry examples/registry.json` as the host's MCP command. With that sample registry, the agent can call `inspect_registered_bundle` with `{"label":"release"}` and `run_registered_trial` with `{"label":"sample"}`. The second call starts the configured target, executes the same plan as the CLI, and returns a receipt. The server instructions list the available labels.

The same registry exposes `run_registered_hook` with `{"label":"review"}`. This replays three events against the bundled review script in a temporary project. Replay all four agent calls:

```sh
skill-trials run examples/agent-session.json -- skill-trials serve --registry examples/registry.json
```

Only the host specifies a command, working directory and plan. Relative registry paths resolve from the registry file. A changed plan requires review and a server restart before it can execute. Each server process runs one registered trial at a time. A selected target may perform the real target's side effects. The default plugin starts without a registry and exposes six tools.

To register a hook, put the plan and a self-contained script under the registry directory. Set `hooks` to a label map such as `{"stop":{"plan":"stop-plan.json","script":"hooks/stop.sh","interpreter":"bash"}}`. The default interpreter is the host's Python. The server freezes the plan and script at startup and checks both before replay. It runs a temporary copy of the script, so a hook that reads adjacent package files needs its full checkout and the local `hook` command. Registered scripts run with normal local process permissions.

For a hook that must preserve work, seed the file in the plan and expect `"unchanged"`. The runner compares its actual bytes to the initial UTF-8 content after the event. With `hook --explain`, a missing or overwritten file is identified in the failed check. Plain receipts omit paths and value snippets from failed checks.

## Reject ignored names in your own Python server

For MCP Python SDK 2.0.0 servers whose tools take named parameters, use the opt-in server class:

```python
from skill_trials.strict import NamedArgumentsMCPServer

server = NamedArgumentsMCPServer("my-server")
```

Keep the usual `@server.tool()` registrations. Fixed-signature tools advertise `additionalProperties: false` at the top level and reject an unknown name before calling the function. Nested objects, variadic functions and explicitly open or composed input schemas retain the SDK's validation. This also protects callers using other MCP clients. Use the CLI's optional `--named-arguments` for a host-side check when you cannot change the server.

The bundle inspector also checks that a Codex `apps` reference points to a JSON file, validates local license files explicitly named in common skill frontmatter, and follows simple Claude hook invocations such as `bash "${CLAUDE_PLUGIN_ROOT}/hooks/stop.sh"`. These checks inspect local references without executing the plugin.

When you have the original working release, `skill-trials inspect installed-copy --reference original-release` also checks exact tree fidelity. It compares regular files, symlink text and empty directories including hidden entries. This finds dependencies that are only mentioned in prose. Use a reference built from the same release as the candidate. The report distinguishes an incomplete scan from a clean match.

An MCP host can read the `skill-trials://formats/trial-plan-v1` schema and the `skill-trials://examples/csv-preview` working example before authoring a plan. The same [schema file](schema/plan-v1.json) ships in the wheel export. The validator also checks unique case IDs and JSON Pointer escapes.

If two hosts share the same stateful target on one POSIX machine, the registry can include a top-level `"lock_file":"shared-trials.lock"`. Both hosts must point to the same local regular file. Relative paths resolve beside the registry. Leave the file in place across sessions. Its parent directory must exist and be writable when creating the file. Calls that overlap return a busy error before a second target starts.

## Running hooks in Linux containers

When hooks spawn child processes in a container, use an init that reaps orphaned processes. Add `--init` to `docker run` or set `init: true` on the Compose service. In a Linux arm64 trial with a non-reaping Python process as PID 1, two zombie entries remained after a hook timeout and cancellation. The same cleanup checks passed with Docker's init.

</details>
