from __future__ import annotations

import json
import os
import re
import signal
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class SysError(Exception):
    """A probe of the machine failed. Never turned into an empty answer."""


@dataclass
class Proc:
    pid: int
    ppid: int
    uid: int
    started: datetime  # aware, UTC (ps prints local time; converted here)
    command: str


_PS_LINE = re.compile(r"^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\w{3}\s+\w{3}\s+\d+\s+\d\d:\d\d:\d\d\s+\d{4})\s+(.*)$")
_UNITS = {"B": 1, "KB": 1024, "MB": 1024 ** 2, "GB": 1024 ** 3}


def _env() -> dict:
    e = dict(os.environ)
    e["LC_ALL"] = "C"
    return e


def parse_ps_line(line: str) -> Proc:
    m = _PS_LINE.match(line)
    if not m:
        raise SysError("unreadable ps line")
    naive = datetime.strptime(" ".join(m.group(4).split()), "%a %b %d %H:%M:%S %Y")
    started = naive.astimezone(timezone.utc)  # naive is read as local time
    return Proc(int(m.group(1)), int(m.group(2)), int(m.group(3)), started, m.group(5))


class Sys:
    """The only door to the machine. Tests use tests/fakes.py instead."""

    def __init__(self, paths: Optional[dict] = None, claude_dir: Optional[str] = None):
        self.paths = dict(paths or {})
        self.claude_dir = Path(claude_dir) if claude_dir else Path.home() / ".claude"

    def _bin(self, name: str) -> str:
        return self.paths.get(name) or name

    def _run(self, what: str, argv: list, check: bool = True) -> str:
        try:
            r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                               universal_newlines=True, env=_env(), timeout=60)
        except (OSError, subprocess.SubprocessError) as e:
            raise SysError("%s failed: %s" % (what, e))
        if check and r.returncode != 0:
            raise SysError("%s failed: exit %d %s" % (what, r.returncode, r.stderr.strip()[:200]))
        return r.stdout

    def now(self) -> datetime:
        return datetime.now(timezone.utc)

    def ps(self) -> list:
        out = self._run("ps", [self._bin("ps"), "-axo", "pid=,ppid=,uid=,lstart=,command="])
        rows = [parse_ps_line(ln) for ln in out.splitlines() if ln.strip()]
        if not rows:
            raise SysError("ps listed nothing")
        return rows

    def launchd_pids(self) -> set:
        out = self._run("launchctl list", [self._bin("launchctl"), "list"])
        pids = set()
        for ln in out.splitlines()[1:]:
            first = ln.split("\t", 1)[0].split(None, 1)[0] if ln.strip() else ""
            if first.isdigit():
                pids.add(int(first))
        return pids

    def cwd(self, pid: int):
        try:
            out = self._run("lsof cwd", [self._bin("lsof"), "-a", "-p", str(pid), "-d", "cwd", "-Fn"], check=False)
        except SysError:
            return None
        for ln in out.splitlines():
            if ln.startswith("n"):
                return ln[1:]
        return None

    def all_cwds(self) -> dict:
        """{pid: folder} for this user's processes, from one lsof call (one call per pid takes seconds)."""
        out = self._run("lsof cwd", [self._bin("lsof"), "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"], check=False)
        found, pid = {}, None
        for ln in out.splitlines():
            if ln.startswith("p") and ln[1:].isdigit():
                pid = int(ln[1:])
            elif ln.startswith("n") and pid is not None:
                found[pid] = ln[1:]
        if not found:
            raise SysError("lsof listed no working folders")
        return found

    def footprint(self, pid: int):
        try:
            r = subprocess.run([self._bin("footprint"), "-p", str(pid)], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True, env=_env(), timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None  # not installed, or too slow: no number
        if r.returncode != 0:
            return None
        m = re.search(r"Footprint:\s*([\d.]+)\s*(B|KB|MB|GB)", r.stdout, re.I)
        if not m:
            return None
        return int(float(m.group(1)) * _UNITS[m.group(2).upper()])

    def agents(self) -> list:
        out = self._run("claude agents", [self._bin("claude"), "agents", "--json", "--all"])
        try:
            data = json.loads(out)
        except ValueError as e:
            raise SysError("claude agents gave unreadable output: %s" % e)
        if not isinstance(data, list):
            raise SysError("claude agents did not give a list")
        return data

    def plugins(self) -> list:
        """Every installed plugin, from any folder: [{id, version, installPath, ...}]."""
        out = self._run("claude plugin list", [self._bin("claude"), "plugin", "list", "--json"])
        try:
            data = json.loads(out)
        except ValueError as e:
            raise SysError("claude plugin list gave unreadable output: %s" % e)
        if not isinstance(data, list) or not all(isinstance(r, dict) and isinstance(r.get("id"), str) for r in data):
            raise SysError("claude plugin list did not give a list of plugins")
        return data

    def session_file(self, pid: int):
        path = self.claude_dir / "sessions" / ("%d.json" % pid)
        if not path.exists():
            return None
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as e:
            raise SysError("session file %s unreadable: %s" % (path.name, e))
        if not isinstance(rec, dict):
            raise SysError("session file %s is not an object" % path.name)
        ps = rec.get("procStart")
        if isinstance(ps, str):
            try:
                # procStart is UTC text, unlike ps lstart which is local
                naive = datetime.strptime(" ".join(ps.split()), "%a %b %d %H:%M:%S %Y")
                rec["procStartUtc"] = naive.replace(tzinfo=timezone.utc)
            except ValueError:
                rec["procStartUtc"] = None
        else:
            rec["procStartUtc"] = None
        return rec

    def git(self, repo: str, *args: str) -> str:
        return self._run("git " + " ".join(args[:2]), [self._bin("git"), "-C", repo] + list(args))

    def log_folders(self) -> list:
        """Each session log folder with total bytes and newest modified time. Stat only: no log is opened."""
        base = self.claude_dir / "projects"
        if not base.is_dir():
            raise SysError("session log folder %s not found" % base)
        rows = []
        try:
            tops = sorted(e.name for e in os.scandir(str(base)) if e.is_dir(follow_symlinks=False))
        except OSError as e:
            raise SysError("session log folder unreadable: %s" % e)
        for name in tops:
            total, newest = 0, 0.0
            stack = [str(base / name)]
            while stack:
                d = stack.pop()
                try:
                    st = os.lstat(d)
                    newest = max(newest, st.st_mtime)
                    entries = list(os.scandir(d))
                except FileNotFoundError:
                    continue
                except OSError as e:
                    raise SysError("log folder %s unreadable: %s" % (name, e))
                for ent in entries:
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            stack.append(ent.path)
                            continue
                        st = ent.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    except OSError as e:
                        raise SysError("log folder %s unreadable: %s" % (name, e))
                    total += st.st_size
                    newest = max(newest, st.st_mtime)
            rows.append({"name": name, "path": str(base / name), "bytes": total,
                         "newest": datetime.fromtimestamp(newest, tz=timezone.utc)})
        return rows

    def stop(self, pid: int) -> None:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError as e:
            raise SysError("stop %d failed: %s" % (pid, e))
