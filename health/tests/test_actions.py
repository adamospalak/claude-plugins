"""Task 7: the five cleanups. Every undo line is run through /bin/sh here, with odd names."""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import actions, settings  # noqa: E402
from agent_health.checks import branches, logs, orphans, sessions, worktrees  # noqa: E402
from agent_health.system import Proc, Sys, SysError  # noqa: E402
from fakes import FakeSys  # noqa: E402
from test_worktrees import GENV, RecSys, age_log, branch_log, git, worktree_log  # noqa: E402

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=5)
ODD = ["my tree", "it's", "\u00e9t\u00e9"]


def sh(line, cwd=None, path_dir=None):
    env = dict(GENV)
    if path_dir:
        env["PATH"] = path_dir + os.pathsep + env.get("PATH", "")
    return subprocess.run(["/bin/sh", "-c", line], cwd=cwd, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True)


def stub(folder, name):
    """A stand-in program that writes its folder and arguments, one per line, to <folder>/<name>.out."""
    p = Path(folder, name)
    p.write_text('#!/bin/sh\n{ pwd; for a in "$@"; do printf "%%s\\n" "$a"; done; } > "%s.out"\n' % str(p))
    p.chmod(0o755)
    return str(p) + ".out"


class Home(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.tmp = os.path.realpath(td.name)
        patcher = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": os.path.join(self.tmp, "home")})
        patcher.start()
        self.addCleanup(patcher.stop)


# ---------- sessions and servers: a real `sleep` the test started, everything else faked ----------

class StopSys(FakeSys):
    """FakeSys whose stop() really sends SIGTERM (only ever to the test's own sleep). `later`, when set,
    replaces the process list once the check has read it, as if the pid changed hands in between."""

    def __init__(self):
        FakeSys.__init__(self)
        self.now_value = NOW
        self.later = None

    def _swap(self):
        if self.later is not None:
            self.procs, self.later = self.later, None

    def agents(self):
        rows = FakeSys.agents(self)
        self._swap()
        return rows

    def launchd_pids(self):
        got = FakeSys.launchd_pids(self)
        self._swap()
        return got

    def stop(self, pid):
        self.stopped.append(pid)
        Sys.stop(self, pid)


class StopCase(Home):
    def setUp(self):
        Home.setUp(self)
        self.p = subprocess.Popen(["sleep", "300"])
        self.addCleanup(self._end)
        self.folder = os.path.join(self.tmp, "my 'folder' \u00e9")
        os.makedirs(self.folder)
        self.sys = StopSys()
        self.cfg = {"watch": [], "hours_session": 72, "hours_orphan": 24, "me": 999999, "lock_wait_s": 1}

    def _end(self):
        if self.p.poll() is None:
            self.p.terminate()
        self.p.wait()

    def alive(self):
        time.sleep(0.05)
        return self.p.poll() is None

    def gone(self):
        try:
            self.p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return False
        return True

    def session(self, sid="s 1'\u00e9", command="claude --model x"):
        proc = Proc(self.p.pid, 500, os.getuid(), OLD, command)
        self.sys.procs = [proc]
        self.sys.agent_rows = [{"pid": self.p.pid, "sessionId": sid, "name": "Quiet one", "cwd": self.folder}]
        self.sys.sessions = {self.p.pid: {"procStartUtc": OLD, "status": "idle",
                                          "statusUpdatedAt": int((NOW - timedelta(hours=80)).timestamp() * 1000)}}
        f = [x for x in sessions.run(self.sys, self.cfg, 999999) if x.kind == "offer"]
        self.assertEqual(len(f), 1)
        return f[0]

    def server(self, command="vite --port 5173"):
        self.sys.procs = [Proc(self.p.pid, 1, os.getuid(), OLD, command)]
        self.sys.cwds = {self.p.pid: self.folder}
        f = [x for x in orphans.run(self.sys, self.cfg) if x.kind == "offer"]
        self.assertEqual(len(f), 1)
        return f[0]


class SessionStop(StopCase):
    def test_session_sleep_is_stopped_and_resume_line_works(self):
        f = self.session()
        r = actions.do(self.sys, self.cfg, f)
        self.assertTrue(r.done, r.why)
        self.assertEqual(r.key, f.key)
        self.assertEqual(self.sys.stopped, [self.p.pid])
        self.assertTrue(self.gone())
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        out = stub(bin_dir, "claude")
        res = sh(r.undo, cwd=self.tmp, path_dir=bin_dir)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(Path(out).read_text(encoding="utf-8").splitlines(),
                         [self.folder, "--resume", "s 1'\u00e9"])

    def test_session_start_time_differs_is_not_touched(self):
        f = self.session()
        self.sys.procs = [Proc(self.p.pid, 500, os.getuid(), OLD + timedelta(seconds=30), "claude --model x")]
        self.sys.sessions[self.p.pid]["procStartUtc"] = OLD + timedelta(seconds=30)
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertEqual(self.sys.stopped, [])
        self.assertTrue(self.alive())

    def test_session_already_gone_is_skipped(self):
        f = self.session()
        self.sys.procs = [Proc(4242, 1, os.getuid(), OLD, "other")]
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("already gone", r.why)
        self.assertEqual(self.sys.stopped, [])


class ServerStop(StopCase):
    def test_server_sleep_is_stopped_and_command_line_works(self):
        f = self.server()
        r = actions.do(self.sys, self.cfg, f)
        self.assertTrue(r.done, r.why)
        self.assertEqual(self.sys.stopped, [self.p.pid])
        self.assertTrue(self.gone())
        bin_dir = os.path.join(self.tmp, "bin")
        os.makedirs(bin_dir)
        out = stub(bin_dir, "vite")
        res = sh(r.undo, cwd=self.tmp, path_dir=bin_dir)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(Path(out).read_text(encoding="utf-8").splitlines(), [self.folder, "--port", "5173"])

    def test_server_command_differs_is_not_touched(self):
        f = self.server()
        self.sys.procs = [Proc(self.p.pid, 1, os.getuid(), OLD, "vite --port 9999")]
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertEqual(self.sys.stopped, [])
        self.assertTrue(self.alive())

    def test_server_already_gone_is_skipped(self):
        f = self.server()
        self.sys.procs = [Proc(4242, 1, os.getuid(), OLD, "other")]
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("already gone", r.why)

    def test_guard_start_time_match(self):
        # Guard: removing the line marked `# guard: start-time match` in actions.py makes this fail.
        # The re-check still sees the old process; the pid changes hands just before the signal.
        f = self.server()
        self.sys.later = [Proc(self.p.pid, 1, os.getuid(), OLD + timedelta(minutes=3), "vite --port 5173")]
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertEqual(self.sys.stopped, [])
        self.assertTrue(self.alive())

    def test_lock_held_gives_busy_and_nothing_done(self):
        f = self.server()
        self.cfg["lock_wait_s"] = 0
        lib = str(Path(__file__).resolve().parents[1] / "lib")
        code = ("import sys, time; sys.path.insert(0, %r); from agent_health import settings\n"
                "with settings.lock(0):\n    print('held', flush=True); time.sleep(1.5)\n") % lib
        holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, universal_newlines=True)
        self.addCleanup(holder.wait)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        with self.assertRaises(settings.Busy):
            actions.do(self.sys, self.cfg, f)
        self.assertEqual(self.sys.stopped, [])
        self.assertTrue(self.alive())


# ---------- worktrees and branches: real git in temp folders ----------

class GitAct(Home):
    repo_name = "repo"

    def setUp(self):
        Home.setUp(self)
        self.root = os.path.join(self.tmp, "w")
        self.repo = os.path.join(self.root, self.repo_name)
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "f.txt").write_text("1\n")
        git(self.repo, "add", ".")
        old = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%S+0000")
        git(self.repo, "commit", "-q", "-m", "c1", date=old)
        self.archive = os.path.join(self.tmp, "arch ive")
        os.makedirs(self.archive)
        self.sys = RecSys()
        self.cfg = {"watch": [self.root], "days_old": 14, "archive": self.archive, "run_id": "R1",
                    "keep_branches": ["main", "master", "develop", "release/*"], "lock_wait_s": 1}

    def add_wt(self, name):
        path = os.path.join(self.root, name)
        git(self.repo, "worktree", "add", "-q", "-b", "b-" + name.replace(" ", "_"), path)
        age_log(worktree_log(path), 15)
        return path

    def wt_offer(self, path):
        f = [x for x in worktrees.run(self.sys, self.cfg) if x.path == path and x.kind == "offer"]
        self.assertEqual(len(f), 1)
        return f[0]

    def add_branch(self, name):
        git(self.repo, "branch", name)
        age_log(branch_log(self.repo, name), 15)

    def br_offer(self, name):
        f = [x for x in branches.run(self.sys, self.cfg) if x.item.get("name") == name and x.kind == "offer"]
        self.assertEqual(len(f), 1)
        return f[0]


class WorktreeMove(GitAct):
    repo_name = "re po's \u00e9"

    def test_odd_names_move_and_undo_line_brings_them_back(self):
        for name in ODD:
            with self.subTest(name=name):
                p = self.add_wt(name)
                f = self.wt_offer(p)
                r = actions.do(self.sys, self.cfg, f)
                self.assertTrue(r.done, r.why)
                self.assertFalse(os.path.exists(p))
                dest = os.path.join(self.archive, self.repo_name, name)
                self.assertTrue(os.path.isdir(dest))
                res = sh(r.undo)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(sh("git status", cwd=p).returncode, 0)

    def test_destination_that_exists_gets_a_number(self):
        p = self.add_wt("wt")
        os.makedirs(os.path.join(self.archive, self.repo_name, "wt"))
        r = actions.do(self.sys, self.cfg, self.wt_offer(p))
        self.assertTrue(r.done, r.why)
        self.assertTrue(os.path.exists(os.path.join(self.archive, self.repo_name, "wt-2", ".git")))
        self.assertEqual(sh(r.undo).returncode, 0)
        self.assertTrue(os.path.isdir(p))

    def test_refused_move_is_skipped_never_forced(self):
        p = self.add_wt("wt")
        f = self.wt_offer(p)
        real = self.sys.git

        def refuse(repo, *args):
            if "move" in args:
                raise SysError("git worktree move failed: exit 128 refused")
            return real(repo, *args)

        self.sys.git = refuse
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("refused", r.why)
        self.assertTrue(os.path.isdir(p))
        for args in self.sys.git_args:
            self.assertNotIn("--force", args)
            self.assertNotIn("-f", args)

    def test_guard_recheck_dirty_file_added_after_report(self):
        # Guard: removing the line marked `# guard: re-check` in actions.py makes this fail.
        p = self.add_wt("wt")
        f = self.wt_offer(p)
        Path(p, "f.txt").write_text("changed\n")
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("changed since the report", r.why)
        self.assertTrue(os.path.isdir(p))

    def test_archive_unset_is_refused(self):
        p = self.add_wt("wt")
        f = self.wt_offer(p)
        self.cfg["archive"] = None
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("archive", r.why)
        self.assertTrue(os.path.isdir(p))

    def test_guard_same_disk_archive_on_another_disk_is_refused(self):
        # Guard: removing the line marked `# guard: same disk` in actions.py makes this fail.
        p = self.add_wt("wt")
        f = self.wt_offer(p)
        arch = self.archive
        with mock.patch.object(actions, "_dev", lambda path: 2 if path.startswith(arch) else 1):
            r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("disk", r.why)
        self.assertTrue(os.path.isdir(p))


class BranchArchive(GitAct):
    def sha(self, ref):
        return git(self.repo, "rev-parse", ref)

    def test_branch_is_saved_then_removed_and_undo_restores(self):
        name = "it's-\u00e9t\u00e9"
        self.add_branch(name)
        sha = self.sha(name)
        r = actions.do(self.sys, self.cfg, self.br_offer(name))
        self.assertTrue(r.done, r.why)
        self.assertEqual(self.sha("refs/archive/R1/" + name), sha)
        self.assertEqual(git(self.repo, "branch", "--list", name), "")
        res = sh(r.undo)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self.sha("refs/heads/" + name), sha)

    def test_foo_then_foo_bar_in_a_later_run(self):
        self.add_branch("foo")
        self.assertTrue(actions.do(self.sys, self.cfg, self.br_offer("foo")).done)
        self.add_branch("foo/bar")
        self.cfg["run_id"] = "R2"
        r = actions.do(self.sys, self.cfg, self.br_offer("foo/bar"))
        self.assertTrue(r.done, r.why)
        self.assertTrue(self.sha("refs/archive/R1/foo"))
        self.assertTrue(self.sha("refs/archive/R2/foo/bar"))
        self.assertEqual(sh(r.undo).returncode, 0)
        self.assertEqual(self.sha("refs/heads/foo/bar"), self.sha("refs/archive/R2/foo/bar"))

    def test_ref_cannot_be_written_branch_stays(self):
        self.add_branch("foo")
        f = self.br_offer("foo")
        git(self.repo, "update-ref", "refs/archive/R1", self.sha("main"))  # a ref where a folder must go
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertEqual(self.sha("refs/heads/foo"), f.item["sha"])

    def test_guard_read_back(self):
        # Guard: removing the line marked `# guard: read-back` in actions.py makes this fail.
        self.add_branch("foo")
        f = self.br_offer("foo")
        real = self.sys.git

        def lying(repo, *args):
            if any(a.startswith("refs/archive/") and a.endswith("^{commit}") for a in args):
                return "0" * 40 + "\n"
            return real(repo, *args)

        self.sys.git = lying
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertEqual(self.sha("refs/heads/foo"), f.item["sha"])

    def test_branch_d_refusing_off_default_head_is_skipped(self):
        # HEAD sits on a branch made before foo's commit, so `git branch -d foo` refuses: skipped, not forced.
        git(self.repo, "branch", "other")
        Path(self.repo, "g.txt").write_text("2\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "c2")
        self.add_branch("foo")
        git(self.repo, "checkout", "-q", "other")
        f = self.br_offer("foo")
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("refused", r.why)
        self.assertEqual(self.sha("refs/heads/foo"), f.item["sha"])
        for args in self.sys.git_args:
            self.assertNotIn("-D", args)


# ---------- test logs ----------

class LogMove(Home):
    def setUp(self):
        Home.setUp(self)
        self.projects = os.path.join(self.tmp, "projects")
        self.name = "-private-tmp-it's \u00e9"
        self.src = os.path.join(self.projects, self.name)
        os.makedirs(self.src)
        Path(self.src, "a.jsonl").write_text("x\n")
        self.archive = os.path.join(self.tmp, "arch ive")
        os.makedirs(self.archive)
        self.sys = FakeSys()
        self.sys.now_value = NOW
        self.sys.log_dirs = [{"name": self.name, "path": self.src, "bytes": 2, "newest": NOW - timedelta(days=20)}]
        self.cfg = {"archive": self.archive, "days_old": 14, "lock_wait_s": 1, "claude_dir": self.tmp}

    def offer(self):
        f = [x for x in logs.run(self.sys, self.cfg, None) if x.kind == "offer"]
        self.assertEqual(len(f), 1)
        return f[0]

    def test_logs_renamed_into_archive_and_undo_restores(self):
        r = actions.do(self.sys, self.cfg, self.offer())
        self.assertTrue(r.done, r.why)
        self.assertFalse(os.path.exists(self.src))
        self.assertTrue(os.path.isfile(os.path.join(self.archive, "logs", self.name, "a.jsonl")))
        res = sh(r.undo)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.src, "a.jsonl")))

    def test_logs_archive_unset_is_refused(self):
        f = self.offer()
        self.cfg["archive"] = None
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertTrue(os.path.isdir(self.src))

    def test_not_an_offer_is_refused(self):
        f = self.offer()
        f.kind = "info"
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertTrue(os.path.isdir(self.src))


if __name__ == "__main__":
    unittest.main()
