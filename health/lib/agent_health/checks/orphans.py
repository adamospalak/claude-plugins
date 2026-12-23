"""Processes whose parent is gone: offered only when old, ours, not launchd's, and a known kind."""
from __future__ import annotations

import hashlib
import os

from .. import settings
from ..model import Finding
from ..system import SysError
from . import known


def _inside(path, roots) -> bool:
    if not path:
        return False
    for r in roots:
        r = str(r).rstrip("/")
        if r and (path == r or path.startswith(r + "/")):
            return True
    return False


def run(sys, cfg) -> list:
    hours = cfg.get("hours_orphan", 24)
    uid = cfg.get("uid", os.getuid())
    try:
        procs = sys.ps()
        managed = sys.launchd_pids()  # without this list we could offer a wanted service
    except SysError as e:
        return [Finding("orphans", "orphans:unchecked", "unchecked", "Old servers could not be checked", why=str(e))]
    now = sys.now()
    out = []
    for p in procs:
        if p.ppid != 1 or p.uid != uid or p.pid in managed:
            continue
        if known.is_protected(p.command):
            continue
        age_h = (now - p.started).total_seconds() / 3600.0
        if age_h <= hours:
            continue
        cwd = sys.cwd(p.pid) or ""
        kind = known.kind_of(p.command)
        key = "orphans:" + hashlib.sha1((p.command + "\0" + cwd).encode("utf-8")).hexdigest()[:12]
        item = {"pid": p.pid, "started": p.started.isoformat(), "command": p.command, "cwd": cwd, "kind": kind}
        if kind and not cwd and settings.skip_list(cfg):
            out.append(Finding("orphans", key, "not_offered", "Old %s" % kind, age_days=age_h / 24.0, item=item,
                               why="its folder is unknown, and you skip some folders"))
        elif kind:
            out.append(Finding("orphans", key, "offer", "Old %s" % kind, why="parent gone, %.0f hours old" % age_h,
                               path=cwd, age_days=age_h / 24.0, item=item))
        elif _inside(cwd, cfg.get("watch") or []):
            out.append(Finding("orphans", key, "info", "Process with no parent in a watched folder",
                               why="not recognised", path=cwd, age_days=age_h / 24.0, item=item))
    return out
