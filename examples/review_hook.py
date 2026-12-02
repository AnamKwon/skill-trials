"""Example event hook: a reviewer acknowledges a checklist before it is filed."""

import json
from pathlib import Path
import sys


def main():
    event = json.load(sys.stdin)
    pending = Path("pending.txt")
    if not pending.is_file():
        result = {"decision": "allow", "state": "already-filed"}
    elif event.get("approved") is True:
        pending.rename("reviewed.txt")
        result = {"decision": "allow", "state": "filed"}
    else:
        result = {"decision": "block", "state": "pending"}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
