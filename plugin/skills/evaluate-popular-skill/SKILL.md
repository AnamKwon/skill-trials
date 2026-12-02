---
name: evaluate-popular-skill
description: Use when someone wants to find widely starred agent skills, inspect an upstream SKILL.md, or decide which candidate to try on a concrete task.
---

Identify the task, host, and the user's star threshold. For more than 10,000 stars use a minimum of 10,001. GitHub reports stars per repository, so multiple skills in one repository share that count.

To shortlist from the bundled snapshot, call `find_catalog_skills(query, min_stars)` or run `skill-trials catalog "엑셀" --min-stars 10001`. An empty query lists the entries meeting the threshold. Each match includes a pinned `source_url` and the source of its repository star count. Report the response's observation date and the scope of the four-skill catalog.

For current counts or broader discovery, use the host's web or GitHub tools. Check each selected repository's `stargazers_count` and record the observation date and source. A separately configured `practical-checks` MCP can also search its own snapshot using `find_popular_skills`. Report rounded displays as approximate, especially when deciding whether a candidate meets a threshold.

Resolve a candidate's default branch to a commit. Inspect its tree for a regular file named `SKILL.md`, then open that actual file at the commit. A truncated tree gives a partial list. If the recursive tree is unavailable, follow the repository's directory listing and verify individual files by commit. Read the declared name, trigger, required tools and local references relevant to the task. If the optional `practical-checks` server has a matching entry, its `inspect_agent_skill` tool returns the recorded inspection. Keep the upstream commit, reviewed commit and inspection date with your result.

For each finalist choose a small task with a known answer. Specify the expected artifact or behavior before trying the skill. Apply its instructions in a disposable workspace, check the observed result and include a failure or recovery case where meaningful. If the task is an MCP or hook check, use the corresponding Skill Trials workflow to replay identical inputs. Report document inspection separately from actual use. A successful tool call, the contents of a document and the repository star count each establish different things.

Conclude with the candidate, repository stars and date, link to the exact skill, observed result and the limitation that matters for the user's decision.
