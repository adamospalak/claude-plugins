"""Folders to skip: never searched, never offered, never cleaned, and always counted in the report."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_report import NOW, cfg_for, orphan_world, rep, SECRET  # noqa: E402
from agent_health import actions, report, settings  # noqa: E402
from agent_health.checks import repos  # noqa: E402
from agent_health.model import Finding  # noqa: E402
from fakes import Proc  # noqa: E402


class Ignored(unittest.TestCase):
    def test_folder_itself_and_inside_but_not_a_longer_name(self):
        cfg = {"ignore": ["/home/u/old/"]}
        self.assertTrue(settings.ignored(cfg, "/home/u/old"))
        self.assertTrue(settings.ignored(cfg, "/home/u/old/x/y"))
        self.assertFalse(settings.ignored(cfg, "/home/u/older"))
        self.assertFalse(settings.ignored(cfg, ""))
        self.assertFalse(settings.ignored({}, "/home/u/old"))

    def test_symlink_to_a_skipped_folder_is_skipped(self):
        with tempfile.TemporaryDirectory() as t:
            os.mkdir(t + "/real")
            os.symlink(t + "/real", t + "/link")
            self.assertTrue(settings.ignored({"ignore": [t + "/link"]}, t + "/real/x"))
            self.assertTrue(settings.ignored({"ignore": [t + "/real"]}, t + "/link/x"))


class Search(unittest.TestCase):
    def test_skipped_folders_are_not_even_listed(self):
        with tempfile.TemporaryDirectory() as t:
            for p in ("a/.git", "old/b/.git", "old/c"):
                os.makedirs(os.path.join(t, p))
            seen = []
            real = os.listdir
            with mock.patch.object(repos.os, "listdir", lambda p: (seen.append(str(p)), real(p))[1]):
                found, bad = repos.find({"watch": [t], "ignore": [t + "/old"]})
        self.assertEqual([os.path.basename(f) for f in found], ["a"])
        self.assertEqual(bad, [])
        self.assertFalse([p for p in seen if "/old" in p])

    def test_a_watched_folder_that_is_skipped_finds_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(t + "/a/.git")
            self.assertEqual(repos.find({"watch": [t], "ignore": [t]}), ([], []))


class Reports(unittest.TestCase):
    def test_servers_and_worktrees_in_skipped_folders_are_left_out(self):
        wt = Finding("worktrees", "worktrees:/home/u/old/wt", "offer", "wt", path="/home/u/old/wt",
                     item={"path": "/home/u/old/wt", "repo": "/home/u/live"})
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch("agent_health.checks.worktrees.run", return_value=[wt]):
            r = report.run_all(orphan_world(), cfg_for(tmp, ignore=["/home/u/" + SECRET, "/home/u/old"]))
        self.assertEqual({f.check for f in r.findings if f.kind == "offer"}, {"logs"})
        self.assertIn("Skipped folders  2 (your setting)", report.text(r, host="T", when="x"))
        self.assertNotIn(SECRET, report.text(r, host="T", when="x", details=True))

    def test_the_count_survives_saving_and_old_reports_still_load(self):
        r = rep([])
        r.skipped = 3
        import json
        self.assertEqual(report._from_dict(json.loads(report.to_json(r))).skipped, 3)
        self.assertEqual(report._from_dict({"id": "a", "at": "b", "findings": []}).skipped, 0)

    def test_no_line_when_none_are_set(self):
        self.assertNotIn("Skipped folders", report.text(rep([]), host="T", when="x"))


class Clean(unittest.TestCase):
    def test_a_folder_skipped_after_the_report_is_not_touched(self):
        fs = orphan_world()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": tmp + "/h"}):
            f = [x for x in report.run_all(fs, cfg_for(tmp)).findings if x.check == "orphans"][0]
            res = actions.do(fs, cfg_for(tmp, ignore=["/home/u/" + SECRET]), f)
        self.assertFalse(res.done)
        self.assertIn("folder you skip", res.why)
        self.assertEqual(fs.stopped, [])


if __name__ == "__main__":
    unittest.main()
