"""Which session logs belong to the repo you are in (or to every project)."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

from lib import config, fields


def _git(cwd: Path, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                             timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout


def main_root(cwd: Path) -> Path | None:
    """The main checkout of the repo holding cwd, from any worktree. None outside git."""
    cwd = Path(cwd)
    out = _git(cwd, "rev-parse", "--git-common-dir")
    if not out or not out.strip():
        return None
    common = Path(out.strip())
    if not common.is_absolute():
        common = cwd / common
    common = common.resolve()
    return common.parent if common.name == ".git" else common


def worktrees(root: Path) -> list[Path]:
    """Every worktree path of the repo, the main one included."""
    out = _git(Path(root), "worktree", "list", "--porcelain")
    found = []
    for line in (out or "").splitlines():
        if line.startswith("worktree "):
            found.append(Path(line[len("worktree "):]).resolve())
    return found


def _first_cwd(path: Path) -> str | None:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if isinstance(rec, dict) and isinstance(rec.get(fields.CWD), str):
                    return rec[fields.CWD]
    except OSError:
        return None
    return None


def log_cwd(path: Path) -> str | None:
    """The working directory a session recorded. A missing main log falls back to its first subagent log."""
    path = Path(path)
    if path.exists():
        return _first_cwd(path)
    subs = path.with_suffix("") / "subagents"
    if subs.is_dir():
        for sub in sorted(subs.glob("*.jsonl")):
            cwd = _first_cwd(sub)
            if cwd:
                return cwd
    return None


def _newest_mtime(log: Path) -> float:
    times = []
    try:
        times.append(log.stat().st_mtime)
    except OSError:
        pass
    subs = log.with_suffix("") / "subagents"
    if subs.is_dir():
        for f in subs.iterdir():
            try:
                times.append(f.stat().st_mtime)
            except OSError:
                pass
    return max(times) if times else 0.0


def _inside(path: Path, roots: list[Path]) -> bool:
    for r in roots:
        if path == r or r in path.parents:
            return True
    return False


def session_logs(scope: str, cwd: Path, since: datetime) -> list[Path]:
    """Session log paths modified at or after since. scope is "repo" or "all"."""
    roots: list[Path] = []
    if scope == "repo":
        root = main_root(cwd)
        if root is None:
            return []
        roots = [root] + [w for w in worktrees(root) if w != root]
    cutoff = since.timestamp()
    projects = config.projects_dir()
    if not projects.is_dir():
        return []
    found: list[Path] = []
    for proj in sorted(projects.iterdir()):
        if not proj.is_dir():
            continue
        candidates = {f for f in proj.glob("*.jsonl")}
        for d in proj.iterdir():
            if d.is_dir() and (d / "subagents").is_dir():
                candidates.add(proj / (d.name + ".jsonl"))
        for log in sorted(candidates):
            if _newest_mtime(log) < cutoff:
                continue
            if scope == "repo":
                recorded = log_cwd(log)
                if not recorded or not _inside(Path(recorded).resolve(), roots):
                    continue
            found.append(log)
    return found


def since_from_args(args, now: datetime) -> datetime:
    """--since YYYY-MM-DD, --day is 24 hours, --week or nothing is 7 days."""
    since = getattr(args, "since", None)
    if since:
        return datetime.strptime(since, "%Y-%m-%d").astimezone()
    if getattr(args, "day", False):
        return now - timedelta(hours=24)
    return now - timedelta(days=7)
