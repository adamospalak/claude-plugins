"""Claude Code sessions: offered only when idle, alive, the same process, and not waiting on the user."""
from __future__ import annotations

import json
import os
import socket
from datetime import datetime, timezone
from pathlib import Path

from .. import settings
from ..model import Finding
from ..system import SysError
from . import known

HELPER_KINDS = ("MCP server", "headless browser")
BACKGROUND_DAYS = 7


def _to_dt(v):
    """Epoch milliseconds, epoch seconds or ISO text to aware UTC; None when unreadable."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000.0 if v > 1e11 else v, tz=timezone.utc)
    if isinstance(v, str):
        try:
            d = datetime.fromisoformat(v.replace("Z", "+00:00"))
        except ValueError:
            return None
        return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    return None


def _log_mtime(cfg, sid):
    base = Path(cfg.get("claude_dir") or Path.home() / ".claude") / "projects"
    best = None
    if sid and base.is_dir():
        for f in base.glob("*/%s.jsonl" % sid):
            try:
                t = f.stat().st_mtime
            except OSError:
                continue
            best = t if best is None or t > best else best
    return datetime.fromtimestamp(best, tz=timezone.utc) if best is not None else None


def _ancestors(procs, pid):
    by = {p.pid: p for p in procs}
    seen, cur = set(), pid
    while cur in by and cur not in seen:
        seen.add(cur)
        cur = by[cur].ppid
    seen.add(cur)
    return seen


def _is_helper(procs, child) -> bool:
    return known.kind_of(child.command) in HELPER_KINDS


def _blocker(procs, pid):
    """First descendant that is not a known helper (helpers' own children are helpers' business)."""
    kids = [p for p in procs if p.ppid == pid]
    for c in kids:
        if _is_helper(procs, c):
            continue
        return c
    for c in kids:  # a helper may have launched real work
        deeper = _blocker(procs, c.pid)
        if deeper is not None and known.kind_of(c.command) is not None:
            return deeper
    return None


def _repo_status(sys, cwd, sid):
    """Newest orchestration session status record for this session in its folder's repo, as
    {session_id, state, waiting_for}, or None. Read-only; a folder that is not a repo has none."""
    if not cwd or not sid:
        return None
    try:
        common = sys.git(cwd, "--no-optional-locks", "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    except SysError:
        return None
    if not common or not os.path.isabs(common):
        return None
    d = Path(common).parent / ".records" / "session_status"
    best = None
    if d.is_dir():
        for f in d.glob("*.json"):
            try:
                r = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(r, dict) and r.get("session_id") == sid:
                if best is None or (r.get("time", ""), r.get("id", "")) > (best.get("time", ""), best.get("id", "")):
                    best = r
    if best is None:
        return None
    body = best.get("body") or {}
    return {"session_id": sid, "state": body.get("state"), "waiting_for": body.get("waiting_for")}


def _waiting(row, rec, sid, cfg, sys=None):
    """Return (True, what it waits for) when the session waits on the user."""
    status = (rec or {}).get("status") or row.get("status")
    state = row.get("state") or (rec or {}).get("state")
    what = (rec or {}).get("waitingFor") or row.get("waitingFor")
    found = _repo_status(sys, row.get("cwd") or (rec or {}).get("cwd"), sid) if sys is not None else None
    for r in list(cfg.get("status_records") or []) + ([found] if found else []):
        if r.get("session_id") == sid and r.get("state") == "waiting_on_user":
            return True, what or r.get("waiting_for") or "your answer"
    if status == "waiting" or state == "blocked":
        return True, what or "your answer"
    return False, ""


def _judge(sys, cfg, procs, proc, row, rec, now):
    sid = row.get("sessionId") or (rec or {}).get("sessionId") or ""
    name = row.get("name") or ""
    cwd = row.get("cwd") or ""
    item = {"pid": proc.pid, "started": proc.started.isoformat(), "command": proc.command,
            "session_id": sid, "name": name}
    key = "sessions:%s" % (sid or proc.pid)
    title = name or "Session %s" % (sid[:8] or proc.pid)
    hours = cfg.get("hours_session", 72)

    def f(kind, why="", label="", idle=0.0):
        return Finding("sessions", key, kind, title, why=why, path=cwd, label=label, age_days=idle / 24.0, item=item)

    if rec is not None:
        started = rec.get("procStartUtc")
        if started is None:
            return f("unchecked", "session file has no readable start time")
        if abs((proc.started - started).total_seconds()) > 2:
            return None  # the pid now belongs to another process
        updated = _to_dt(rec.get("statusUpdatedAt"))
    else:
        if "claude" not in proc.command.lower():
            return None  # no start time to compare, and it does not look like a session
        updated = None
    if updated is None:
        updated = _log_mtime(cfg, sid)
    if updated is None:
        return f("unchecked", "no session file and no log, so the last activity is unknown")
    idle = (now - updated).total_seconds() / 3600.0
    status = (rec or {}).get("status") or row.get("status")
    if status == "busy" or idle <= hours:
        return None
    waiting, what = _waiting(row, rec, sid, cfg, sys)
    if waiting:
        return f("not_offered", "waiting on you: %s" % what, idle=idle)
    if not cwd and settings.skip_list(cfg):
        return f("not_offered", "its folder is unknown, and you skip some folders", idle=idle)
    blocker = _blocker(procs, proc.pid)
    if blocker is not None:
        return f("not_offered", "still running something: %s" % blocker.command[:60], idle=idle)
    label = ""
    if cwd:
        try:
            if sys.git(cwd, "--no-optional-locks", "status", "--porcelain").strip():
                label = "has uncommitted files"
        except SysError:
            label = "folder not checked for uncommitted files"
    return f("offer", "idle %.0f hours" % idle, label=label, idle=idle)


def run(sys, cfg, me, extra=None) -> list:
    try:
        procs = sys.ps()
        rows = sys.agents()
    except SysError as e:
        return [Finding("sessions", "sessions:unchecked", "unchecked", "Sessions could not be checked", why=str(e))]
    now = sys.now()
    live = {p.pid: p for p in procs}
    mine = _ancestors(procs, me) if me else set()
    out, old_bg = [], 0
    for row in rows:
        pid = row.get("pid")
        if isinstance(pid, int) and pid in live:
            if pid in mine:
                continue
            try:
                rec = sys.session_file(pid)
            except SysError as e:
                out.append(Finding("sessions", "sessions:%s" % (row.get("sessionId") or pid), "unchecked",
                                   row.get("name") or "Session %s" % pid, why=str(e)))
                continue
            res = _judge(sys, cfg, procs, live[pid], row, rec, now)
            if res is not None:
                out.append(res)
            continue
        status = row.get("status") or row.get("state")
        started = _to_dt(row.get("startedAt"))
        if (status in ("blocked", "done") or row.get("state") == "blocked") and started is not None \
                and (now - started).total_seconds() > BACKGROUND_DAYS * 86400:
            old_bg += 1
    if old_bg:
        out.append(Finding("sessions", "sessions:stuck", "info", "%d old background sessions with no process" % old_bg,
                           why="look in `claude agents`", item={"count": old_bg}))
    host = cfg.get("host") or socket.gethostname()
    for r in extra or []:
        if r.get("host") and r.get("host") != host:
            out.append(Finding("sessions", "sessions:%s:%s" % (r.get("host"), r.get("id")), "info",
                               r.get("name") or "Session on another host",
                               why="on %s, state %s; not offered from here" % (r.get("host"), r.get("state")),
                               item=dict(r)))
    return out
