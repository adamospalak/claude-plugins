"""FakeSys: a stand-in for agent_health.system.Sys. Checks must reach the machine only through Sys.

Set the public attributes, call the check, read the records:
  now_value   aware UTC datetime returned by now()
  procs       list of Proc (started must be aware UTC)
  launchd     set of pids launchd manages
  cwds        {pid: folder}        missing pid gives None
  footprints  {pid: bytes}         missing pid gives None
  agent_rows  list of dicts for agents()
  sessions    {pid: dict}          missing pid gives None; add "procStartUtc" like the real one
  git_out     {(repo, args tuple): text}; a value that is an Exception instance is raised
  fail        {method name: SysError or message}; that method raises instead of answering
  stopped     pids passed to stop(), in order (nothing is signalled)
  git_calls   (repo, args) of every git() call
  plugin_rows list of dicts for plugins()
  log_dirs    list of {name, path, bytes, newest (aware datetime)} returned by log_folders()
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agent_health.system import Proc, SysError  # noqa: E402,F401


class FakeSys:
    def __init__(self):
        self.now_value = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        self.procs = []
        self.launchd = set()
        self.cwds = {}
        self.footprints = {}
        self.agent_rows = []
        self.sessions = {}
        self.git_out = {}
        self.fail = {}
        self.stopped = []
        self.git_calls = []
        self.log_dirs = []
        self.plugin_rows = []

    def _maybe_fail(self, name):
        if name in self.fail:
            f = self.fail[name]
            raise f if isinstance(f, Exception) else SysError(str(f))

    def now(self):
        return self.now_value

    def ps(self):
        self._maybe_fail("ps")
        if not self.procs:
            raise SysError("ps listed nothing")
        return list(self.procs)

    def launchd_pids(self):
        self._maybe_fail("launchd_pids")
        return set(self.launchd)

    def cwd(self, pid):
        return self.cwds.get(pid)

    def all_cwds(self):
        self._maybe_fail("all_cwds")
        return dict(self.cwds)

    def footprint(self, pid):
        return self.footprints.get(pid)

    def agents(self):
        self._maybe_fail("agents")
        return list(self.agent_rows)

    def plugins(self):
        self._maybe_fail("plugins")
        return [dict(r) for r in self.plugin_rows]

    def session_file(self, pid):
        self._maybe_fail("session_file")
        return self.sessions.get(pid)

    def git(self, repo, *args):
        self._maybe_fail("git")
        self.git_calls.append((repo, args))
        out = self.git_out.get((repo, args), "")
        if isinstance(out, Exception):
            raise out
        return out

    def log_folders(self):
        self._maybe_fail("log_folders")
        return [dict(d) for d in self.log_dirs]

    def stop(self, pid):
        self._maybe_fail("stop")
        self.stopped.append(pid)
