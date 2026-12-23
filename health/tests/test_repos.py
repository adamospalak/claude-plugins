from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health.checks import repos  # noqa: E402


class ReposTests(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = os.path.realpath(self._td.name)

    def mk(self, *parts):
        p = os.path.join(self.root, *parts)
        os.makedirs(p, exist_ok=True)
        return p

    def test_finds_repos_and_skips_junk_folders(self):
        a = self.mk("a", ".git")
        self.mk("deep", "x", "b", ".git")
        self.mk("node_modules", "pkg", ".git")
        self.mk(".venv", "lib", ".git")
        found, fnd = repos.find({"watch": [self.root]})
        self.assertEqual(fnd, [])
        self.assertEqual(sorted(found), sorted([os.path.dirname(a), os.path.join(self.root, "deep", "x", "b")]))

    def test_depth_limit_is_five(self):
        self.mk("1", "2", "3", "4", "ok", ".git")      # repo at depth 5
        self.mk("1", "2", "3", "4", "5", "too", ".git")  # depth 6
        found, _ = repos.find({"watch": [self.root]})
        self.assertEqual(found, [os.path.join(self.root, "1", "2", "3", "4", "ok")])

    def test_linked_worktree_file_is_not_a_repo(self):
        d = self.mk("wt")
        Path(d, ".git").write_text("gitdir: /home/u/x/.git/worktrees/wt\n")
        found, _ = repos.find({"watch": [self.root]})
        self.assertEqual(found, [])

    def test_missing_watched_folder_is_unchecked(self):
        gone = os.path.join(self.root, "unplugged")
        found, fnd = repos.find({"watch": [gone]})
        self.assertEqual(found, [])
        self.assertEqual([f.kind for f in fnd], ["unchecked"])
        self.assertEqual(fnd[0].path, gone)

    def test_unreadable_watched_folder_is_unchecked_not_clean(self):
        # A folder that exists but cannot be listed (permissions, or a LaunchAgent with no Files and Folders
        # access) once read as nothing to clean up. Removing the unreadable list in repos.find makes this fail.
        locked = os.path.join(self.root, "locked")
        os.makedirs(os.path.join(locked, "inner"))
        os.chmod(locked, 0)
        self.addCleanup(os.chmod, locked, 0o755)
        if os.access(locked, os.R_OK):
            self.skipTest("running as a user that can read every folder")
        found, fnd = repos.find({"watch": [locked]})
        self.assertEqual(found, [])
        self.assertEqual([f.kind for f in fnd], ["unchecked"])
        self.assertIn("cannot be listed", fnd[0].why)

    def test_unreadable_folder_below_a_watched_one_is_unchecked(self):
        self.mk("ok", ".git")
        sub = os.path.join(self.root, "sub")
        os.makedirs(sub)
        os.chmod(sub, 0)
        self.addCleanup(os.chmod, sub, 0o755)
        if os.access(sub, os.R_OK):
            self.skipTest("running as a user that can read every folder")
        found, fnd = repos.find({"watch": [self.root]})
        self.assertEqual(len(found), 1)
        self.assertEqual([(f.kind, f.path) for f in fnd], [("unchecked", sub)])

    def test_odd_names_found_with_exact_path(self):
        names = ["my tree", "it's", "\u00e9t\u00e9"]
        for n in names:
            self.mk(n, ".git")
        found, _ = repos.find({"watch": [self.root]})
        self.assertEqual(sorted(found), sorted(os.path.join(self.root, n) for n in names))


if __name__ == "__main__":
    unittest.main()
