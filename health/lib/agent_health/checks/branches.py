"""Merged branches: offered only when merged, not checked out, not kept, old by the reflog."""
from __future__ import annotations

import fnmatch
import os

from ..model import Finding
from ..system import SysError
from .repos import default_branch, find, g, last_used, unchecked_for, worktree_list

CHECK = "branches"


def run(sys, cfg: dict) -> list:
    repos, missing = find(cfg)
    out = [unchecked_for(CHECK, f) for f in missing]
    days_old = cfg.get("days_old", 14)
    keep = cfg.get("keep_branches") or []
    now = sys.now()
    for repo in repos:
        try:
            default = default_branch(sys, repo)
            if default is None:
                out.append(Finding(CHECK, "%s:%s" % (CHECK, repo), "unchecked", "No default branch",
                                   why="could not run: no origin/HEAD, main or master in this repo", path=repo))
                continue
            checked_out = {w["branch"] for w in worktree_list(sys, repo) if w["branch"]}
            merged = g(sys, repo, "for-each-ref", "--merged=" + default, "--format=%(refname)", "refs/heads").split("\n")
            for ref in merged:
                if not ref.startswith("refs/heads/"):
                    continue
                name = ref[len("refs/heads/"):]
                if ref in checked_out or name == default or any(fnmatch.fnmatchcase(name, k) for k in keep):
                    continue
                used = last_used(sys, repo, ref)
                if used is None:
                    continue
                age = (now - used).total_seconds() / 86400.0
                if age < days_old:
                    continue
                sha = g(sys, repo, "rev-parse", ref).strip()
                out.append(Finding(CHECK, "%s:%s:%s" % (CHECK, repo, name), "offer", name,
                                   why="merged into %s, last moved %d days ago" % (default, int(age)),
                                   path=repo, age_days=age, item={"repo": repo, "name": name, "sha": sha}))
        except SysError as e:
            out.append(Finding(CHECK, "%s:%s" % (CHECK, repo), "unchecked", "Could not check this repo",
                               why="could not run: %s" % e, path=repo))
    return out
