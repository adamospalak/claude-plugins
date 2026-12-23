"""Merged worktrees: offered only when merged, clean, unlocked, unused and old by the reflog."""
from __future__ import annotations

import os

from ..system import SysError
from .repos import default_branch, find, g, last_used, unchecked_for, worktree_list  # noqa: F401
from ..model import Finding

CHECK = "worktrees"


def _under(path: str, folder: str) -> bool:
    folder = os.path.realpath(folder)
    path = os.path.realpath(path)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def run(sys, cfg: dict) -> list:
    repos, missing = find(cfg)
    out = [unchecked_for(CHECK, f) for f in missing]
    days_old = cfg.get("days_old", 14)
    archive = cfg.get("archive")
    now = sys.now()
    procs = None  # [(pid, cwd)], read once and only if something is a candidate
    for repo in repos:
        try:
            default = default_branch(sys, repo)
            if default is None:
                out.append(Finding(CHECK, "%s:%s" % (CHECK, repo), "unchecked", "No default branch",
                                   why="could not run: no origin/HEAD, main or master in this repo", path=repo))
                continue
            rows = worktree_list(sys, repo)[1:]
            for wt in rows:
                path = wt["path"]
                key = "%s:%s" % (CHECK, path)

                def mk(kind, why, age=0.0, _p=path, _k=key, _wt=wt):
                    return Finding(CHECK, _k, kind, os.path.basename(_p), why=why, path=_p, age_days=age,
                                   item={"path": _p, "repo": repo, "head": _wt["head"], "branch": _wt["branch"]})

                if archive and _under(path, archive):
                    out.append(mk("not_offered", "already in the archive folder"))
                    continue
                if wt["locked"]:
                    out.append(mk("not_offered", "locked"))
                    continue
                if not os.path.isdir(path):
                    out.append(mk("not_offered", "folder is missing"))
                    continue
                if wt.get("prunable"):
                    # git has lost this worktree's link; one such entry must not hide the repo's others
                    out.append(mk("not_offered", "git lost track of it (prunable)"))
                    continue
                if g(sys, repo, "rev-list", "-n", "1", wt["head"], "--not", default).strip():
                    out.append(mk("not_offered", "not merged into %s" % default))
                    continue
                try:
                    status = g(sys, path, "status", "--porcelain", "--untracked-files=all").splitlines()
                except SysError:
                    out.append(mk("not_offered", "could not read its files"))
                    continue
                if any(not s.startswith("??") for s in status):
                    out.append(mk("not_offered", "uncommitted changes"))
                    continue
                if status:
                    out.append(mk("not_offered", "untracked files"))
                    continue
                used = last_used(sys, repo, path)
                if used is None:
                    out.append(mk("not_offered", "age unknown (no log of use)"))
                    continue
                age = (now - used).total_seconds() / 86400.0
                if age < days_old:
                    out.append(mk("not_offered", "used recently (%d days ago)" % int(age), age))
                    continue
                if procs is None:
                    procs = [(p.pid, sys.cwd(p.pid)) for p in sys.ps()]
                if any(c and _under(c, path) for _, c in procs):
                    out.append(mk("not_offered", "a process is working inside", age))
                    continue
                out.append(mk("offer", "merged into %s, clean, last used %d days ago" % (default, int(age)), age))
        except SysError as e:
            out.append(Finding(CHECK, "%s:%s" % (CHECK, repo), "unchecked", "Could not check this repo",
                               why="could not run: %s" % e, path=repo))
    return out
