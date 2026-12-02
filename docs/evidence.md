# What we checked

## An MCP success with the wrong output

A local 3D generator accepted the misspelled parameter `resoluton=64` and wrote a 467,192-byte model. The call completed with `isError=false`. The resulting resolution was 96. The same behavior has been reported for tools using the Python MCP SDK. [SDK issue](https://github.com/modelcontextprotocol/python-sdk/issues/3067)

| Same source image and generator | Trial outcome | GLB bytes |
|---|---|---:|
| Misspelled argument, run normally | Expected resolution 64, value mismatch | 467,192 |
| Identical plan, named-argument preflight enabled | Unlisted argument, zero files written | 0 |
| Corrected argument, preflight enabled | Resolution 64 confirmed | 219,884 |

The corrected GLB contained 7,296 triangles. An independent render check measured a silhouette intersection-over-union of 0.96538 for this image. The included CSV demo reproduces the distinction between transport success and an incorrect user result using a small synthetic server that you can run locally.

A later test required a silhouette intersection-over-union between 0.95 and 1 on the same reference. The 64 and 96 resolution models passed at 0.96538 and 0.95954. The 8 resolution model failed at 0.85020. All three used the same plan. The reference image and the selected threshold limit this result to this example.

## Installation and host visibility

Using a fresh virtual environment on macOS arm64, we installed the wheel, removed its build checkout, exported the plugin from the installed package, and added the local marketplace to a disposable Codex profile. With the environment's executable directory absent from the host PATH, the skills were enabled and MCP tool discovery returned an empty list. Restoring that directory and restarting the host exposed the two default tools. A separate Claude Code profile also loaded the same skills and connected to the MCP server.

The wheel includes a sample registry. Running an MCP client against a server configured with that registry verified a registered bundle, replayed a fixed trial, and rejected an unregistered label on the same connection.

During a local marketplace move on macOS, Codex CLI 0.172.0 continued exposing its cached three skills and two tools. Claude Code 2.1.331 kept the enabled listing, while a fresh host process reported zero skills and never started the MCP launcher. Registering the new directory and refreshing the plugin restored access to the unique skill and tool configuration present in the relocated version. The experiment used separate empty host profiles and local directory marketplaces.

On Claude Code 2.1.331 we also installed a synthetic plugin into a temporary marketplace with spaces in its path. A real `claude --init-only` delivered both Setup and SessionStart. Misspelling the SessionStart matcher delivered only Setup. Removing the script path's shell quotes delivered neither event, and restoring them delivered both. The host command exited zero in every run. The checks used files written by the handlers. [Claude Code hook reference](https://code.claude.com/docs/en/hooks#setup)

## Independent readers

Two readers tested the same black-box CSV server change. One used the SDK directly and one used the skill and CLI. Both found the row-count bug, checked ordered IDs and verified recovery after an invalid input. They met all six predeclared criteria. The SDK reader also checked CRLF. The guided reader's difficulty retrieving the incorrect values led to the opt-in `--explain` output.

## Regression sensitivity

We ran the same 16 deliberately altered copies of a frozen project revision against its original 49 tests and then against the same suite plus seven focused tests. The original suite detected 9 changes. The expanded suite detected 16. The additional checks cover cases such as the JSON Pointer `~01`, a wrong RPC error code and accidental value disclosure in a default receipt. This measures sensitivity to the selected changes.

## Reproduce the shipped examples

```sh
skill-trials demo
skill-trials export trial-marketplace
cd trial-marketplace
skill-trials inspect plugin
skill-trials run examples/agent-session.json -- skill-trials serve --registry examples/registry.json
skill-trials hook examples/hook-plan.json -- python "$PWD/examples/review_hook.py"
```

The tests run locally. No repository stars, public installations or field-user adoption were measured for Skill Trials.

## Fixing the generator for ordinary MCP clients

We also tested a copy of the actual image generator with its MCP server import changed to `NamedArgumentsMCPServer`. A plain SDK client sent the same typo to both versions. The original wrote a 467,192-byte GLB and a viewer. The modified server rejected the call before creating the output directory. The next correct request on that connection produced a 219,884-byte, 7,296-triangle GLB whose SHA-256 matched the original server's correct output.

The two versions returned the same result and advertised the same server identity on a normal reference-image query. Their unpinned receipts were identical even after accidentally selecting the older version again. With an expected digest on the actual script argument, both intended versions passed that query and the receipt comparison showed the two distinct entry digests. Reusing the older file with the newer release digest produced zero target starts. The typo case still supplied separate evidence of the behavioral change.

## Damaged plugin copies

Across seven local Codex or Claude plugin packages, intact relocated copies produced the same findings as their originals. We then damaged eight fresh copies by changing one declared resource each. The initial scanner caught five. After adding checks for an app configuration pointing at a directory, a missing hook script and a missing explicitly referenced skill license, the scanner caught all eight. This before/after result uses the same selected cases.

A separate reader selected four other installed distributions before using the checker. Static inspection passed the five healthy cases and found three of five real missing resources. It missed two resources referenced only inside inline code. Given an intact copy of the same distribution, the new `inspect --reference` mode identified the exact path in all five damaged copies and passed all four unmodified controls. The added condition supplies evidence that single-bundle inspection cannot infer from every author’s prose.
