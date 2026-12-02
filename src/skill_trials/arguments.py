"""Optional preflight for tools whose authors publish named top-level properties."""

from difflib import get_close_matches


def argument_problems(case, schemas):
    schema = schemas.get(case["tool"], {})
    properties = schema.get("properties")
    if not isinstance(properties, dict) or not properties:
        return []
    issues = []
    for index, name in enumerate(case["arguments"], start=1):
        if name in properties:
            continue
        issue = {"code": "unlisted_argument", "argument_index": index}
        closest = get_close_matches(name, properties, n=1, cutoff=0.75)
        if closest:
            issue["suggestion"] = closest[0]
        issues.append(issue)
    return issues
