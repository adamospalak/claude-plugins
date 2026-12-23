from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health.checks import branches, worktrees  # noqa: E402
from agent_health.system import Proc, Sys  # noqa: E402

GENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.com",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.com", GIT_CONFIG_GLOBAL="/dev/null",
            GIT_CONFIG_SYSTEM="/dev/null")


def git(cwd, *args, date=None):
    env = dict(GENV)
    if date:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = date
    r = subprocess.run(["git", "-C", cwd] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, env=env)
    if r.returncode != 0:
        raise AssertionError("git %s: %s" % (args, r.stderr))
    return r.stdout.strip()


def age_log(logfile, days):
    """Rewrite every timestamp in a reflog file to `days` ago (git's own log dates)."""
    ts = int((datetime.now(timezone.utc) - timedelta(days=days)).timestamp())
    p = Path(logfile)
    p.write_text(re.sub(r"> \d+ ([+-]\d{4})(?=\t|\n|$)", lambda m: "> %d %s" % (ts, m.group(1)), p.read_text(encoding="utf-8")),
                 encoding="utf-8")


def empty_log(logfile):
    Path(logfile).write_text("")  # no entries, nothing removed


def worktree_log(wt):
    return os.path.join(git(wt, "rev-parse", "--absolute-git-dir"), "logs", "HEAD")


def branch_log(repo, name):
    return os.path.join(repo, ".git", "logs", "refs", "heads", name)


class RecSys(Sys):
    """Real Sys (real git) that records git calls and fakes the process list."""

    def __init__(self):
        Sys.__init__(self)
        self.git_args = []
        self.proc_list = [Proc(1, 0, 0, datetime(2020, 1, 1, tzinfo=timezone.utc), "x")]
        self.cwd_map = {}

    def git(self, repo, *args):
        self.git_args.append(args)
        return Sys.git(self, repo, *args)

    def ps(self):
        return list(self.proc_list)

    def cwd(self, pid):
        return self.cwd_map.get(pid)

    def all_cwds(self):
        return dict(self.cwd_map)


class GitCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = os.path.realpath(self._td.name)
        self.repo = os.path.join(self.root, "repo")
        os.makedirs(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        Path(self.repo, "f.txt").write_text("1\n")
        git(self.repo, "add", ".")
        self.old = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%S+0000")
        git(self.repo, "commit", "-q", "-m", "c1", date=self.old)
        self.sys = RecSys()
        self.cfg = {"watch": [self.root], "days_old": 14, "archive": None,
                    "keep_branches": ["main", "master", "develop", "release/*"]}

    def add_wt(self, name, branch=None, days=15):
        path = os.path.join(self.root, name)
        git(self.repo, "worktree", "add", "-q", "-b", branch or "b-" + name.replace(" ", "_"), path)
        if days is not None:
            age_log(worktree_log(path), days)
        return path

    def by_path(self, fnd, path):
        return [f for f in fnd if f.path == path]


class WorktreeTests(GitCase):
    def test_merged_clean_old_is_offered(self):
        p = self.add_wt("wt1", days=15)
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual([x.kind for x in f], ["offer"])
        self.assertEqual(f[0].key, "worktrees:" + p)
        self.assertGreater(f[0].age_days, 14)

    def test_made_today_from_old_commit_is_never_offered(self):
        # The commit is 60 days old but the worktree was made just now. The line whose removal makes this
        # fail: `used = last_used(sys, repo, path)` in worktrees.py (age from the reflog, not the commit date).
        p = self.add_wt("fresh", days=None)
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(len(f), 1)
        self.assertNotEqual(f[0].kind, "offer")

    def test_no_reflog_is_not_offered_age_unknown(self):
        p = self.add_wt("nolog", days=None)
        empty_log(worktree_log(p))
        # git reads the branch's log when a worktree's own HEAD log is empty, so empty that too
        empty_log(branch_log(self.repo, "b-nolog"))
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("age unknown", f[0].why)

    def test_prunable_worktree_does_not_hide_the_others(self):
        # Seen on a real Mac: a scratch worktree whose .git link is gone (git marks it prunable) made the
        # whole repo "could not check". Removing the prunable branch in worktrees.py makes this fail.
        lost = self.add_wt("lost")
        os.unlink(os.path.join(lost, ".git"))  # the test's own temp folder
        Path(lost, ".venv").mkdir()
        good = self.add_wt("good", days=15)
        fnd = worktrees.run(self.sys, self.cfg)
        self.assertEqual([f.kind for f in fnd if f.kind == "unchecked"], [])
        self.assertEqual([x.kind for x in self.by_path(fnd, good)], ["offer"])
        lost_f = self.by_path(fnd, lost)
        self.assertEqual(lost_f[0].kind, "not_offered")
        self.assertIn("prunable", lost_f[0].why)

    def test_uncommitted_file_not_offered(self):
        p = self.add_wt("dirty")
        Path(p, "f.txt").write_text("changed\n")
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("uncommitted", f[0].why)

    def test_untracked_file_not_offered(self):
        p = self.add_wt("untr")
        Path(p, "new.txt").write_text("x\n")
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("untracked", f[0].why)

    def test_locked_not_offered(self):
        p = self.add_wt("lk")
        git(self.repo, "worktree", "lock", p)
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("locked", f[0].why)

    def test_unmerged_not_offered(self):
        p = self.add_wt("un")
        Path(p, "g.txt").write_text("g\n")
        git(p, "add", ".")
        git(p, "commit", "-q", "-m", "c2")
        age_log(worktree_log(p), 20)
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("not merged", f[0].why)

    def test_process_working_inside_not_offered(self):
        p = self.add_wt("busy")
        self.sys.proc_list.append(Proc(4242, 1, 0, datetime(2020, 1, 1, tzinfo=timezone.utc), "node x"))
        self.sys.cwd_map[4242] = os.path.join(p, "sub")
        f = self.by_path(worktrees.run(self.sys, self.cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("process", f[0].why)

    def test_already_in_archive_not_offered(self):
        arch = os.path.join(self.root, "archive")
        os.makedirs(arch)
        p = os.path.join(arch, "repo", "old")
        os.makedirs(os.path.dirname(p))
        git(self.repo, "worktree", "add", "-q", "-b", "bold", p)
        age_log(worktree_log(p), 30)
        cfg = dict(self.cfg, archive=arch)
        f = self.by_path(worktrees.run(self.sys, cfg), p)
        self.assertEqual(f[0].kind, "not_offered")
        self.assertIn("archive", f[0].why)

    def test_no_default_branch_unchecked_others_run(self):
        other = os.path.join(self.root, "other")
        os.makedirs(other)
        git(other, "init", "-q", "-b", "trunk")
        Path(other, "a").write_text("a")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "x")
        p = self.add_wt("wt1")
        fnd = worktrees.run(self.sys, self.cfg)
        self.assertIn("unchecked", [f.kind for f in fnd if f.key.endswith(other) or f.path == other])
        self.assertEqual([f.kind for f in self.by_path(fnd, p)], ["offer"])

    def test_missing_watched_folder_is_unchecked(self):
        gone = os.path.join(self.root, "unplugged")
        fnd = worktrees.run(self.sys, dict(self.cfg, watch=[gone]))
        self.assertEqual([(f.kind, f.check) for f in fnd], [("unchecked", "worktrees")])

    def test_odd_names_found_with_exact_path(self):
        paths = [self.add_wt(n, branch="b%d" % i) for i, n in enumerate(["my tree", "it's", "\u00e9t\u00e9"])]
        fnd = worktrees.run(self.sys, self.cfg)
        for p in paths:
            self.assertEqual([f.kind for f in self.by_path(fnd, p)], ["offer"], p)

    def test_every_git_call_has_no_optional_locks(self):
        self.add_wt("wt1")
        worktrees.run(self.sys, self.cfg)
        branches.run(self.sys, self.cfg)
        self.assertTrue(self.sys.git_args)
        for a in self.sys.git_args:
            self.assertEqual(a[0], "--no-optional-locks", a)

    def test_default_branch_origin_head_then_main_then_master(self):
        self.assertEqual(worktrees.default_branch(self.sys, self.repo), "main")
        git(self.repo, "branch", "-m", "main", "master")
        self.assertEqual(worktrees.default_branch(self.sys, self.repo), "master")
        git(self.repo, "branch", "-m", "master", "trunk")
        self.assertIsNone(worktrees.default_branch(self.sys, self.repo))

    def test_default_branch_prefers_origin_head(self):
        git(self.repo, "branch", "dev")
        git(self.repo, "update-ref", "refs/remotes/origin/dev", "dev")
        git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/dev")
        self.assertEqual(worktrees.default_branch(self.sys, self.repo), "dev")


if __name__ == "__main__":
    unittest.main()
