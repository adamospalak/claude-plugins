"""Subcommand handlers called by scripts/audit. Each returns an exit code.

Each subcommand's work lives in its own module's cli(); this file only does the shared scope checks.
"""
from __future__ import annotations

import sys


def _not_built(name: str) -> int:
    print("audit %s: not built yet" % name, file=sys.stderr)
    return 1


def usage(args) -> int:
    from datetime import datetime, timezone
    from pathlib import Path

    from lib import scope

    now = datetime.now(timezone.utc)
    since = scope.since_from_args(args, now)
    kind = "all" if args.all_projects else "repo"
    if kind == "repo" and scope.main_root(Path.cwd()) is None:
        print("not a git repo: run inside one, or use --all-projects")
        return 0
    logs = scope.session_logs(kind, Path.cwd(), since)
    if not logs:
        print("no sessions found" if args.all_projects else "no sessions found for this repo")
        return 0
    try:
        from lib import report
    except ImportError:
        print("%d session logs in scope" % len(logs))
        return 0
    return report.cli(args, logs, since, now)


def estimate(args) -> int:
    try:
        from lib import estimate as mod
    except ImportError:
        return _not_built("estimate")
    return mod.cli(args)


def compare(args) -> int:
    try:
        from lib import compare as mod
    except ImportError:
        return _not_built("compare")
    return mod.cli(args)


def meter_tap(args) -> int:
    try:
        from lib import meter
    except ImportError:
        return _not_built("meter-tap")
    return meter.tap_cli(sys.stdin, sys.stdout)
