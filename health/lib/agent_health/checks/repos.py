"""Shared by the worktrees and branches checks: find repos, default branch, last use from the reflog."""
from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Optional

from .. import settings
from ..model import Finding
from ..system import SysError

SKIP = {".git", "node_modules", ".venv"}
MAX_DEPTH = 5
NOLOCK = "--no-optional-locks"


def find(cfg: dict):
    """Repos under the watched folders (a folder holding a .git directory), depth 5.
    A watched folder that is missing gives an `unchecked` finding, never silence."""
    repos, findings = [], []
    seen = set()
    skip = {os.path.realpath(os.path.expanduser(r)) for r in cfg.get("ignore") or [] if isinstance(r, str) and r.strip()}
    for root in cfg.get("watch") or []:
        if settings.ignored(cfg, root):
            continue
        if not os.path.isdir(root):
            findings.append(Finding("repos", "repos:" + root, "unchecked", "Watched folder not found",
                                    why="could not run: %s is missing or unreadable" % root, path=root))
            continue
        unreadable = []
        _walk(root, 0, repos, seen, unreadable, os.path.realpath(root), skip)
        for u in unreadable:
            # a folder we cannot list may hold repos: say so, never report it as nothing to clean up
            findings.append(Finding("repos", "repos:" + u, "unchecked", "Watched folder not readable",
                                    why="could not run: %s cannot be listed (permissions, or no Files and "
                                        "Folders access for this program)" % u, path=u))
    return repos, findings


def _walk(folder: str, depth: int, out: list, seen: set, unreadable: list, real: str, skip: set) -> None:
    """`real` is `folder` with links resolved; links below a watched folder are never followed, so it stays true."""
    try:
        names = sorted(os.listdir(folder))
    except OSError:
        unreadable.append(folder)
        return
    if os.path.isdir(os.path.join(folder, ".git")) and not os.path.islink(os.path.join(folder, ".git")):
        if folder not in seen:
            seen.add(folder)
            out.append(folder)
    if depth >= MAX_DEPTH:
        return
    for n in names:
        if n in SKIP:
            continue
        p = os.path.join(folder, n)
        if os.path.join(real, n) in skip:
            continue
        if os.path.isdir(p) and not os.path.islink(p):
            _walk(p, depth + 1, out, seen, unreadable, os.path.join(real, n), skip)


def g(sys, repo: str, *args: str) -> str:
    return sys.git(repo, NOLOCK, *args)


def _exists(sys, repo: str, ref: str) -> bool:
    try:
        g(sys, repo, "rev-parse", "--verify", "--quiet", ref)
        return True
    except SysError:
        return False


def default_branch(sys, repo: str) -> Optional[str]:
    """origin/HEAD first, then main, then master. None when none exists."""
    try:
        out = g(sys, repo, "symbolic-ref", "--quiet", "refs/remotes/origin/HEAD").strip()
    except SysError:
        out = ""
    prefix = "refs/remotes/origin/"
    if out.startswith(prefix):
        name = out[len(prefix):]
        if _exists(sys, repo, "refs/heads/" + name):
            return name
        if _exists(sys, repo, out):
            return "origin/" + name
    for name in ("main", "master"):
        if _exists(sys, repo, "refs/heads/" + name):
            return name
    return None


def last_used(sys, repo: str, ref_or_worktree: str) -> Optional[datetime]:
    """Newest reflog entry of a ref (run in the repo) or of a worktree's HEAD. Never the commit date.
    None when there is no reflog entry."""
    if os.path.isdir(ref_or_worktree):
        out = g(sys, ref_or_worktree, "reflog", "show", "--format=%gd", "--date=unix", "-n", "1", "HEAD")
    else:
        out = g(sys, repo, "reflog", "show", "--format=%gd", "--date=unix", "-n", "1", ref_or_worktree)
    for ln in out.splitlines():
        m = re.search(r"@\{(\d+)\}$", ln.strip())
        if m:
            return datetime.fromtimestamp(int(m.group(1)), timezone.utc)
    return None


def worktree_list(sys, repo: str) -> list:
    """[{path, head, branch, locked, prunable}] from `git worktree list --porcelain`, main worktree first."""
    rows, cur = [], None
    for ln in g(sys, repo, "worktree", "list", "--porcelain").split("\n"):
        if ln.startswith("worktree "):
            cur = {"path": ln[9:], "head": "", "branch": None, "locked": None, "prunable": None}
            rows.append(cur)
        elif cur is not None:
            if ln.startswith("HEAD "):
                cur["head"] = ln[5:]
            elif ln.startswith("branch "):
                cur["branch"] = ln[7:]
            elif ln == "locked" or ln.startswith("locked "):
                cur["locked"] = ln[7:].strip() or "locked"
            elif ln == "prunable" or ln.startswith("prunable "):
                cur["prunable"] = ln[9:].strip() or "prunable"
    return rows


def unchecked_for(check: str, f: Finding) -> Finding:
    return Finding(check, "%s:%s" % (check, f.key), "unchecked", f.title, why=f.why, path=f.path)
