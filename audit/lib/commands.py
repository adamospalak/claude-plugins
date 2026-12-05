"""Subcommand handlers called by scripts/audit. Each returns an exit code."""
from __future__ import annotations

import sys


def _not_built(name: str) -> int:
    print("audit %s: not built yet" % name, file=sys.stderr)
    return 1


def usage(args) -> int:
    from datetime import datetime, timezone
    from pathlib import Path

    from lib import scope

    since = scope.since_from_args(args, datetime.now(timezone.utc))
    kind = "all" if args.all_projects else "repo"
    if kind == "repo" and scope.main_root(Path.cwd()) is None:
        print("not a git repo: run inside one, or use --all-projects")
        return 0
    logs = scope.session_logs(kind, Path.cwd(), since)
    if not logs:
        print("no sessions found" if args.all_projects else "no sessions found for this repo")
        return 0
    print("%d session logs in scope" % len(logs))
    return 0


def estimate(args) -> int:
    return _not_built("estimate")


def compare(args) -> int:
    return _not_built("compare")


def meter_tap(args) -> int:
    return _not_built("meter-tap")
