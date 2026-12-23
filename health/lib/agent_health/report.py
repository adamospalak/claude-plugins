"""Run the checks, show them as text or one line, and keep reports on disk."""
from __future__ import annotations

import json
import os
import re
import socket
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from . import settings
from .checks import branches, logs, orphans, sessions, worktrees
from .model import GROUPS, Finding

CHECKS = ("sessions", "orphans", "worktrees", "branches", "logs")
_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
GB = 1024 ** 3
MB = 1024 ** 2


@dataclass
class Report:
    id: str
    at: str
    findings: list = field(default_factory=list)
    skipped: int = 0  # how many folders the user skips


def _call(name, machine, cfg, extra, last, me):
    if name == "sessions":
        return sessions.run(machine, cfg, me, extra)
    if name == "logs":
        return logs.run(machine, cfg, last)
    return {"orphans": orphans, "worktrees": worktrees, "branches": branches}[name].run(machine, cfg)


def run_all(machine, cfg: dict, only: Optional[str] = None, extra: Optional[list] = None,
            last: Optional[dict] = None, me: Optional[int] = None) -> Report:
    """Run every check, or just `only`. A check that raises becomes an `unchecked` finding; the rest still run."""
    if only is not None and only not in CHECKS:
        raise ValueError("no check named %r" % only)
    me = os.getpid() if me is None else me
    findings = []
    for name in ([only] if only else CHECKS):
        try:
            got = _call(name, machine, cfg, extra, last, me)
            if not isinstance(got, list):
                raise TypeError("the check did not return a list")
        except Exception as e:  # a crash is "could not run", never "nothing found"
            findings.append(Finding(name, name + ":unchecked", "unchecked", "%s could not be checked" % GROUPS.get(name, name),
                                    why="could not run: %s: %s" % (type(e).__name__, e)))
            continue
        findings.extend(got)
    skip = [r for r in cfg.get("ignore") or [] if isinstance(r, str) and r.strip()]
    if skip:
        findings = [f for f in findings if not _in_skipped(cfg, f)]
    findings = _apply_mutes(findings)
    at = machine.now()
    return Report(at.strftime("%Y%m%dT%H%M%SZ"), at.isoformat(), findings, len(skip))


def _in_skipped(cfg: dict, f: Finding) -> bool:
    item = f.item if isinstance(f.item, dict) else {}
    return any(settings.ignored(cfg, p) for p in (f.path, item.get("cwd"), item.get("path"), item.get("repo")))


def _apply_mutes(findings: list) -> list:
    """A muted item is never offered: it shows as one number on the Not offered line (DESIGN 6)."""
    try:
        from . import store
        muted = store.muted_keys()
    except Exception:  # unreadable records must not hide the report; nothing is muted then
        return findings
    for f in findings:
        if f.kind == "offer" and f.key in muted:
            f.kind, f.why = "not_offered", "muted"
    return findings


def _offers(r):
    by = {}
    for f in r.findings:
        if f.kind == "offer":
            by.setdefault(f.check, []).append(f)
    return by


def _unchecked(r) -> list:
    names = []
    for f in r.findings:
        if f.kind == "unchecked" and f.check not in names:
            names.append(f.check)
    return names


def _size(n: int) -> str:
    return "%.1f GB" % (n / GB) if n >= GB else "%.0f MB" % (n / MB)


def _group_text(check, fs) -> str:
    n = len(fs)
    top = max(f.age_days for f in fs)
    if check == "sessions":
        return "%d open, idle up to %d days" % (n, int(top))
    if check == "orphans":
        return "%d with no owner, oldest %d days" % (n, int(top))
    if check == "worktrees":
        return "%d clean, safe to archive" % n
    if check == "branches":
        return "%d, already merged" % n
    return "%d test folders, %s" % (n, _size(sum(f.size_bytes for f in fs)))


def _local_day(at: str) -> str:
    """The report time is UTC; the header shows the local day, as the user sees it."""
    try:
        return datetime.fromisoformat(at).astimezone().strftime("%a %d %b")
    except ValueError:
        return at[:10]


def text(r: Report, host: Optional[str] = None, when: Optional[str] = None, details: bool = False,
         title: str = "health check") -> str:
    host = host or socket.gethostname()
    by = _offers(r)
    groups = [c for c in CHECKS if c in by]
    n = len(groups)
    head = "nothing to clean up" if not n else "%d thing%s to clean up" % (n, "" if n == 1 else "s")
    out = ["HEALTH  %s  %s, %s          %s" % (host, title, when or _local_day(r.at), head), ""]
    for i, c in enumerate(groups, 1):
        out.append("%d  %-18s %s" % (i, GROUPS[c], _group_text(c, by[c])))
        if details:
            for f in by[c]:
                out.append("     - %s%s%s" % (f.title, "  " + f.path if f.path else "", "  (%s)" % f.label if f.label else ""))
    if groups:
        out.append("")
    info = []
    for f in r.findings:
        if f.kind == "info" and f.check == "logs" and "total_bytes" in f.item:
            ch = f.item.get("change_bytes")
            s = "session logs %s" % _size(f.item["total_bytes"])
            if ch:
                s += ", %s %s since last time" % ("up" if ch > 0 else "down", _size(abs(ch)))
            info.append(s)
        elif f.kind == "info":
            info.append(f.title)
    if info:
        out.append("For info  " + "; ".join(info))
    counts, whys = {}, {}
    for f in r.findings:
        if f.kind == "not_offered":
            counts[f.check] = counts.get(f.check, 0) + 1
            w = f.why.split(":")[0].split(" (")[0].strip() or "other"
            whys.setdefault(f.check, {})[w] = whys.setdefault(f.check, {}).get(w, 0) + 1
    if counts:
        parts = []
        for k, v in counts.items():
            top = sorted(whys[k].items(), key=lambda kv: -kv[1])[:3]
            parts.append("%d %s (%s)" % (v, k, ", ".join("%d %s" % (n, w) for w, n in top)))
        out.append("Not offered  " + "; ".join(parts))
    if r.skipped:
        out.append("Skipped folders  %d (your setting)" % r.skipped)
    bad = _unchecked(r)
    out.append("Not checked  " + (", ".join(bad) if bad else "nothing"))
    if groups:
        out.append("")
        out.append('Say "clean up" and pick numbers.')
    return "\n".join(out) + "\n"


def line(r: Report, weeks: int = 0) -> str:
    """Counts only: no name, path or Mac name ever goes in."""
    bad = len(_unchecked(r))
    n = len(_offers(r))
    parts = []
    if bad:
        parts.append("%d check%s could not run." % (bad, "" if bad == 1 else "s"))
    if n:
        s = '%d thing%s to clean up. Open Claude and say "clean up".' % (n, "" if n == 1 else "s")
        if weeks >= 2:
            s += " (waiting %d weeks)" % weeks
        parts.append(s)
    elif not bad:
        parts.append("nothing to clean up.")
    return "health: " + " ".join(parts)


def exit_code(r: Report) -> int:
    if _unchecked(r):
        return 3
    return 1 if _offers(r) else 0


def to_json(r: Report) -> str:
    return json.dumps({"id": r.id, "at": r.at, "skipped": r.skipped, "findings": [asdict(f) for f in r.findings]}, indent=2, sort_keys=True)


def _from_dict(d: dict) -> Report:
    return Report(d["id"], d["at"], [Finding(**f) for f in d["findings"]], d.get("skipped", 0))


def _dir() -> Path:
    return settings.home() / "reports"


def save(r: Report) -> str:
    if not _ID.match(r.id):
        raise ValueError("bad report id")
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=".report-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(to_json(r) + "\n")
    os.replace(tmp, str(d / (r.id + ".json")))
    return str(d / (r.id + ".json"))


def load(rid: str) -> Report:
    if not _ID.match(rid or ""):
        raise ValueError("bad report id")
    return _from_dict(json.loads((_dir() / (rid + ".json")).read_text(encoding="utf-8")))


def latest() -> Optional[Report]:
    d = _dir()
    if not d.is_dir():
        return None
    names = sorted(p.stem for p in d.glob("*.json"))
    return load(names[-1]) if names else None


def logs_last(r: Optional[Report]) -> Optional[dict]:
    for f in (r.findings if r else []):
        if f.check == "logs" and f.kind == "info" and "total_bytes" in f.item:
            return {"total_bytes": f.item["total_bytes"]}
    return None
