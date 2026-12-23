"""A sample report, notification and cleanup with made-up names. Uses the real report code, and reads and
writes nothing on this Mac."""
from __future__ import annotations

from . import report
from .model import Finding

_GB = 1024 ** 3


def _offer(check, name, days, size=0):
    return Finding(check, "%s:%s" % (check, name), "offer", name, age_days=days, size_bytes=size)


def sample() -> report.Report:
    f = [_offer("sessions", "fix-login", 6), _offer("sessions", "try-new-api", 4),
         _offer("orphans", "Old dev server", 9),
         _offer("worktrees", "fix-login", 21), _offer("worktrees", "dark-mode", 34), _offer("worktrees", "search-v2", 40),
         _offer("branches", "dark-mode", 34), _offer("branches", "typo-fix", 60),
         _offer("logs", "test-run-1", 30, 210 * 1024 ** 2), _offer("logs", "test-run-2", 30, 130 * 1024 ** 2),
         Finding("logs", "logs:total", "info", "Session logs",
                 item={"total_bytes": 3 * _GB, "change_bytes": 400 * 1024 ** 2}),
         Finding("worktrees", "worktrees:a", "not_offered", "a", why="uncommitted changes"),
         Finding("worktrees", "worktrees:b", "not_offered", "b", why="used recently"),
         Finding("sessions", "sessions:c", "not_offered", "c", why="waiting on you")]
    return report.Report("demo", "2026-01-05T12:00:00+00:00", f, skipped=1)


def text() -> str:
    r = sample()
    return "\n".join([
        "DEMO  made-up names; nothing on this Mac was read or changed", "",
        "The notification, once a week:", "  " + report.line(r), "",
        "The report:", "",
        report.text(r, host="demo-mac", when="Mon 05 Jan"),
        'After "clean up" and your pick, each item says how to get it back:', "",
        "done  worktree dark-mode: moved to the archive folder",
        "  undo: git -C ~/code/shop worktree move ~/archive/shop/dark-mode ~/code/shop-dark-mode",
        "done  branch typo-fix: saved, name removed",
        "  undo: git -C ~/code/shop branch typo-fix refs/archive/demo/typo-fix", ""])
