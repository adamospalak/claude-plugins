#!/usr/bin/env python3
"""PostToolUse hook on AskUserQuestion: an answer to health's own questions writes the pick.

It never blocks the session: any error is reported on stderr and the hook exits 0 with no pick written.
"""
from __future__ import annotations

import json
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "lib"))

try:
    from agent_health import picks
except Exception:  # a broken install must not break the session
    picks = None


def main() -> int:
    try:
        event = json.load(sys.stdin)
        if picks is not None:
            picks.record(event)
    except Exception as e:
        sys.stderr.write("health hook: no pick recorded: %s: %s\n" % (type(e).__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
