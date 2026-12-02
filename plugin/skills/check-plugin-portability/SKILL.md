---
name: check-plugin-portability
description: Use when a plugin works on its author's machine but fails after copying, packaging, or sharing, or when someone asks if a plugin bundle is ready to distribute.
---

If the MCP host advertises the requested bundle, call `inspect_registered_bundle` using the registered label and use its findings.

Locate the exact directory the recipient will install. Run `skill-trials inspect <bundle-directory>` and retain its findings and exit status. Open the named manifest or skill document at each finding and trace the referenced path relative to the distributed bundle.

For a local absolute command, locate the executable or entry point that is supposed to ship. If it ships separately, document the install command and runtime PATH requirement. Run `skill-trials doctor <command> --path "<host PATH>"` to check whether that host can find it. Skills can appear enabled while their MCP tools are missing. If a bundled asset is missing, include the asset and repair its reference. Record any host variable or external dependency that still needs a real host.

If you have the original working distribution, use `skill-trials inspect <installed-copy> --reference <original-distribution>`. Read the `copy` result to find missing files, including resources named only inside prose. Choose two copies expected to have identical contents. A deliberate version change needs its own matching reference.

After a marketplace move or upgrade, start a fresh host process. Record the installed plugin version, a skill or tool unique to the intended release, and one actual tool response. An enabled entry can survive a move even when its source directory is unavailable. For a moved local marketplace, register the new path and refresh the installed plugin before retesting.

Copy the deliverable into a fresh directory with a different name and run the same inspection there. Launch the intended command from outside the author checkout and exercise one documented user task. For example, if a preview tool promises a ready state, send one preview request and check that `/state` equals `"ready"`. A catalog entry alone cannot establish the result. If the host has its own installer, check discovery through an isolated host installation as a separate observation. Report each observed path, the repair, and what was exercised in the relocated copy.
