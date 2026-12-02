---
name: verify-mcp-result
description: Use when someone wants to test whether a local MCP tool produces the intended result, reproduce a wrong result, or measure the effect of a server change.
---

If the MCP host already advertises a trial matching the request, use `run_registered_trial` with its label. Read its case outcomes and plan digest. An unknown label requires the host owner to register the intended plan.

Pick one user-visible outcome and a small input whose answer you can determine independently. Identify the local server command the user intends to exercise and isolate any output files in a scratch directory. Use the same input and working-directory contents for each comparison.

Write a version 1 trial plan with an ordered case for the real task. For example, if the tool promises a record count of two, the case can look like this:

```json
{"version":1,"cases":[{"id":"two-records","tool":"count_records","arguments":{"text":"a\nb"},"expect":{"is_error":false,"checks":[{"pointer":"/count","equals":2}]}}]}
```

When the requirement is a threshold, choose it before running the tool. For more than 10,000 stars use `{"pointer":"/stars","range":{"min":10001}}`. Bounds are inclusive. For an unfamiliar tool result, read the MCP resources `skill-trials://formats/trial-plan-v1` and `skill-trials://examples/csv-preview` for the plan format and a working example.

Use the empty JSON Pointer for the whole return value. If recovery matters, add an invalid input with `"expect":{"is_error":true,"checks":[]}`, then a valid case using the same connection. For a JSON-RPC invalid-params response use `"expect":{"rpc_error":-32602}`. A missing tool or dead process is a trial error.

For servers that write artifacts, use `--named-arguments` to catch misspelled top-level arguments before any calls. Use `--fixture input=path` to bind a stable file to both receipts. To see a wrong value locally, add `--explain`. Its receipt includes snippets of the failed values, so choose deliberately which receipt to share.

If two releases announce the same server name and version, check a directly launched script against its known release digest. For `python server.py`, add `--expect-arg-sha256 "1=$RELEASE_SCRIPT_SHA256"`. Then use a case that distinguishes their user-visible behaviors. A matching entry file alone tells you little about a change in an imported module.

Use the provided `inspect_trial_plan` MCP tool to check the plan if available. Run `skill-trials run plan.json -- <server> <arg> …` and save stdout as a receipt. When revising the server, replay the identical plan bytes against the changed executable and run `skill-trials compare before.json after.json`. For files, renderings or other side effects, open and check the actual artifact separately.

Report the case ID, expected observable and result. Identify how the server was launched and which samples were covered. A successful reply alone only establishes that the server accepted the call.
