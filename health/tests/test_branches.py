from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health.checks import branches, repos, worktrees  # noqa: E402
from test_worktrees import GitCase, age_log, branch_log, git, worktree_log  # noqa: E402


class BranchTests(GitCase):
    def mkb(self, name, days=15):
        git(self.repo, "branch", name)
        if days is not None:
            age_log(branch_log(self.repo, name), days)

    def keys(self, fnd):
        return {f.key: f for f in fnd}

    def test_merged_and_old_is_offered(self):
        self.mkb("feat1")
        k = self.keys(branches.run(self.sys, self.cfg))
        f = k["branches:%s:feat1" % self.repo]
        self.assertEqual(f.kind, "offer")
        self.assertGreater(f.age_days, 14)

    def test_made_today_from_old_commit_gives_nothing(self):
        self.mkb("fresh", days=None)
        self.assertEqual(branches.run(self.sys, self.cfg), [])

    def test_checked_out_gives_nothing(self):
        self.add_wt("wt1", branch="inuse", days=15)
        age_log(branch_log(self.repo, "inuse"), 30)
        fnd = branches.run(self.sys, self.cfg)
        self.assertNotIn("branches:%s:inuse" % self.repo, self.keys(fnd))

    def test_keep_list_and_release_slash_give_nothing(self):
        for n in ["develop", "release/1", "master"]:
            self.mkb(n, days=40)
        self.assertEqual(branches.run(self.sys, self.cfg), [])

    def test_unmerged_gives_nothing(self):
        self.mkb("wip")
        git(self.repo, "checkout", "-q", "wip")
        Path(self.repo, "g").write_text("g")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-q", "-m", "c2")
        git(self.repo, "checkout", "-q", "main")
        age_log(branch_log(self.repo, "wip"), 30)
        self.assertEqual(branches.run(self.sys, self.cfg), [])

    def test_no_reflog_gives_nothing(self):
        self.mkb("nolog", days=None)
        Path(branch_log(self.repo, "nolog")).write_text("")
        self.assertEqual(branches.run(self.sys, self.cfg), [])

    def test_no_default_branch_unchecked_others_run(self):
        other = os.path.join(self.root, "other")
        os.makedirs(other)
        git(other, "init", "-q", "-b", "trunk")
        Path(other, "a").write_text("a")
        git(other, "add", ".")
        git(other, "commit", "-q", "-m", "x")
        self.mkb("feat1")
        fnd = branches.run(self.sys, self.cfg)
        self.assertEqual([f.kind for f in fnd if f.path == other], ["unchecked"])
        self.assertEqual(self.keys(fnd)["branches:%s:feat1" % self.repo].kind, "offer")

    def test_missing_watched_folder_is_unchecked(self):
        fnd = branches.run(self.sys, dict(self.cfg, watch=[os.path.join(self.root, "unplugged")]))
        self.assertEqual([(f.kind, f.check) for f in fnd], [("unchecked", "branches")])

    def test_odd_branch_names(self):
        for n in ["it's", "\u00e9t\u00e9", "a/b'c"]:
            self.mkb(n)
        k = self.keys(branches.run(self.sys, self.cfg))
        for n in ["it's", "\u00e9t\u00e9", "a/b'c"]:
            self.assertEqual(k["branches:%s:%s" % (self.repo, n)].kind, "offer", n)

    def test_last_used_reads_reflog_newest_entry(self):
        self.mkb("x", days=10)
        d = worktrees.last_used(self.sys, self.repo, "refs/heads/x")
        self.assertAlmostEqual((self.sys.now() - d).total_seconds() / 86400, 10, delta=0.01)
        Path(branch_log(self.repo, "x")).write_text("")
        self.assertIsNone(worktrees.last_used(self.sys, self.repo, "refs/heads/x"))


if __name__ == "__main__":
    unittest.main()
