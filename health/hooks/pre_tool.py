#!/usr/bin/env python3
"""PreToolUse hook: refuse any Bash, Write or Edit call that names health's picks folder.

Only the AskUserQuestion answer hook writes a pick. A refusal is the documented exit 2 with the reason on stderr.
Any error lets the call through (exit 0): this hook guards one folder and must never stop the session.
"""
from __future__ import annotations

import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

try:
    from agent_health import picks
except Exception:
    picks = None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        if picks is not None and isinstance(event, dict) and \
                picks.names_picks(event.get("tool_name"), event.get("tool_input")):
            sys.stderr.write("health: only the user's answer to the cleanup question writes a pick; "
                             "this call names the picks folder and is refused.\n")
            return 2
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
