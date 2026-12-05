"""Subcommand handlers called by bin/audit. Each returns an exit code."""
from __future__ import annotations

import sys


def _not_built(name: str) -> int:
    print("audit %s: not built yet" % name, file=sys.stderr)
    return 1


def usage(args) -> int:
    return _not_built("usage")


def estimate(args) -> int:
    return _not_built("estimate")


def compare(args) -> int:
    return _not_built("compare")


def meter_tap(args) -> int:
    return _not_built("meter-tap")
