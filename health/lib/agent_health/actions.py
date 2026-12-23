"""The five cleanups. Nothing is deleted: processes get one normal stop signal, folders and worktrees are
moved (a rename on the same disk), and a branch name goes only after its archive ref is written and read back.

Each item is checked again by its own check just before it is touched; anything that changed is skipped.
Every undo line is built with shlex.quote so it works when pasted, whatever the names hold.

cfg keys read here besides the check settings: `archive`, `run_id` (the report id, names the archive refs),
`me` (this session's pid, as for the sessions check), `lock_wait_s` (default 60).
"""
from __future__ import annotations

import os
import shlex
from collections import namedtuple

from . import settings
from .checks import branches, logs, orphans, sessions, worktrees
from .system import SysError

Result = namedtuple("Result", "key done why undo")

STOPS = ("sessions", "orphans")
MOVES = ("worktrees", "logs")


def _skip(f, why):
    return Result(f.key, False, why, "")


def _dev(path):
    return os.stat(path).st_dev


def _real(path) -> str:
    return os.path.realpath(os.path.expanduser(path))


def _watched(cfg, repo) -> bool:
    """True when `repo` is a watched folder or inside one."""
    if not isinstance(repo, str) or not repo:
        return False
    real = _real(repo)
    for root in cfg.get("watch") or []:
        r = _real(root)
        if real == r or real.startswith(r.rstrip(os.sep) + os.sep):
            return True
    return False


def _in_logs(sys, cfg, path) -> bool:
    """True when `path` is one folder directly inside the session logs folder."""
    if not isinstance(path, str) or not path:
        return False
    base = getattr(sys, "claude_dir", None) or cfg.get("claude_dir") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.dirname(_real(path)) == _real(os.path.join(str(base), "projects"))


def _fresh(sys, cfg, check, item=None):
    item = item or {}
    if check == "sessions":
        return sessions.run(sys, cfg, cfg.get("me") or os.getpid(), None)
    if check == "orphans":
        return orphans.run(sys, cfg)
    if check in ("worktrees", "branches") and item.get("repo"):
        cfg = dict(cfg, watch=[item["repo"]])  # only the item's own repo: a full re-check per item takes minutes
    if check == "worktrees":
        return worktrees.run(sys, cfg)
    if check == "branches":
        return branches.run(sys, cfg)
    return logs.run(sys, cfg, None)


def _still_offered(sys, cfg, f) -> bool:
    """Run the item's own check again: it must still be an offer with the very same item."""
    return any(x.key == f.key and x.kind == "offer" and x.item == f.item for x in _fresh(sys, cfg, f.check, f.item))


def _live(sys, pid):
    for p in sys.ps():
        if p.pid == pid:
            return p
    return None


def _same_process(sys, item) -> bool:
    p = _live(sys, item.get("pid"))
    return p is not None and p.started.isoformat() == item.get("started") and p.command == item.get("command")


def _archive_problem(cfg, source):
    """Why the archive folder cannot take `source`, or None. Checked before anything moves."""
    archive = cfg.get("archive")
    if not archive:
        return "no archive folder is set; run setup first"
    if not os.path.isdir(archive):
        return "the archive folder %s is missing" % archive
    if _dev(archive) != _dev(source): return "the archive folder is on another disk, so a move would be a copy"  # guard: same disk
    return None


def _free(folder, name):
    dest = os.path.join(folder, name)
    n = 2
    while os.path.lexists(dest):
        dest = os.path.join(folder, "%s-%d" % (name, n))
        n += 1
    return dest


def do(sys, cfg, f):
    """Clean up one finding. Raises settings.Busy when another health run holds the lock."""
    with settings.lock(cfg.get("lock_wait_s", 60)):
        if f.kind != "offer":
            return _skip(f, "not offered for cleanup")
        if f.check not in STOPS + MOVES + ("branches",):
            return _skip(f, "no cleanup for %s" % f.check)
        if any(settings.ignored(cfg, p) for p in (f.path, f.item.get("cwd"), f.item.get("path"), f.item.get("repo"))): return _skip(f, "inside a folder you skip; left alone")  # guard: ignore
        if f.check in ("worktrees", "branches") and not _watched(cfg, f.item.get("repo")): return _skip(f, "the repo is not inside a watched folder; left alone")  # guard: watch
        if f.check == "logs" and not _in_logs(sys, cfg, f.item.get("path")): return _skip(f, "not inside the session logs folder; left alone")  # guard: logs folder
        try:
            if f.check in STOPS and _live(sys, f.item.get("pid")) is None:
                return _skip(f, "already gone")
            if f.check in MOVES:
                problem = _archive_problem(cfg, f.item.get("path") or f.path)
                if problem:
                    return _skip(f, problem)
            if not _still_offered(sys, cfg, f): return _skip(f, "changed since the report; left alone")  # guard: re-check
            if f.check in STOPS:
                return _stop(sys, cfg, f)
            if f.check == "worktrees":
                return _worktree(sys, cfg, f)
            if f.check == "branches":
                return _branch(sys, cfg, f)
            return _logs(sys, cfg, f)
        except (SysError, OSError) as e:
            return _skip(f, "could not run: %s" % e)


def restart(command: str) -> str:
    """The command as `ps` showed it, with the program's own path quoted when it holds a space. `ps` drops the
    quotes, so an argument with a space in it cannot be told apart from two."""
    parts = command.split(" ")
    for n in range(1, len(parts) + 1):
        prog = " ".join(parts[:n])
        if not prog.startswith("/"):
            return command
        if os.path.isfile(prog) and os.access(prog, os.X_OK):
            return " ".join([shlex.quote(prog)] + parts[n:])
    return command


def _stop(sys, cfg, f):
    item = f.item
    if not _same_process(sys, item): return _skip(f, "the process changed (pid reused or ended); nothing signalled")  # guard: start-time match
    sys.stop(item["pid"])
    if f.check == "sessions":
        undo = "claude --resume %s" % shlex.quote(item.get("session_id") or "")
    else:
        undo = "/bin/sh -c %s" % shlex.quote(restart(item.get("command") or ""))
    folder = f.path or item.get("cwd") or ""
    if folder:
        undo = "cd %s && %s" % (shlex.quote(folder), undo)
    return Result(f.key, True, "sent a normal stop signal to pid %d" % item["pid"], undo)


def _worktree(sys, cfg, f):
    path, repo = f.item["path"], f.item["repo"]
    folder = os.path.join(cfg["archive"], os.path.basename(repo.rstrip(os.sep)))
    os.makedirs(folder, exist_ok=True)
    dest = _free(folder, os.path.basename(path.rstrip(os.sep)))
    try:
        sys.git(repo, "worktree", "move", path, dest)
    except SysError as e:
        return _skip(f, "git refused the move, left in place: %s" % e)
    undo = "git -C %s worktree move %s %s" % (shlex.quote(repo), shlex.quote(dest), shlex.quote(path))
    return Result(f.key, True, "moved to %s" % dest, undo)


def _branch(sys, cfg, f):
    repo, name, sha = f.item["repo"], f.item["name"], f.item["sha"]
    run_id = cfg.get("run_id") or sys.now().strftime("%Y%m%dT%H%M%SZ")
    ref = "refs/archive/%s/%s" % (run_id, name)
    try:
        sys.git(repo, "update-ref", ref, sha, "")  # empty old value: the ref must not exist yet
    except SysError as e:
        return _skip(f, "could not save %s, branch left in place: %s" % (ref, e))
    try:
        back = sys.git(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}").strip()
    except SysError:
        back = ""
    if back != sha: return _skip(f, "the saved ref %s did not read back; branch left in place" % ref)  # guard: read-back
    undo = "git -C %s branch %s %s" % (shlex.quote(repo), shlex.quote(name), shlex.quote(ref))
    try:
        sys.git(repo, "branch", "-d", name)
    except SysError as e:
        return _skip(f, "git refused to remove the name (saved as %s), branch left in place: %s" % (ref, e))
    return Result(f.key, True, "saved as %s, name removed" % ref, undo)


def _logs(sys, cfg, f):
    src = f.item["path"]
    folder = os.path.join(cfg["archive"], "logs")
    os.makedirs(folder, exist_ok=True)
    dest = _free(folder, os.path.basename(src.rstrip(os.sep)))
    os.rename(src, dest)
    undo = "mv -n %s %s" % (shlex.quote(dest), shlex.quote(src))
    return Result(f.key, True, "moved to %s" % dest, undo)
