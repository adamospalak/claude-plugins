from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import settings  # noqa: E402
from agent_health.checks import logs  # noqa: E402
from agent_health.system import Sys, SysError  # noqa: E402
from fakes import FakeSys  # noqa: E402

NOW = datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
MB = 1024 * 1024


def folder(name, days, size=MB):
    return {"name": name, "path": "/home/u/.claude/projects/" + name, "bytes": size,
            "newest": NOW - timedelta(days=days)}


def run(rows, last=None, **cfg):
    fs = FakeSys()
    fs.now_value = NOW
    fs.log_dirs = rows
    c = settings.defaults()
    c.update(cfg)
    return logs.run(fs, c, last)


def kinds(fs_list):
    return sorted((f.kind, f.item.get("name", "")) for f in fs_list if f.kind != "info")


class LogTests(unittest.TestCase):
    def test_each_temp_prefix_untouched_14_days_is_offered(self):
        for name in ("-private-tmp-a", "-tmp-b", "-private-var-folders-c"):
            out = run([folder(name, 15)])
            self.assertEqual([f.kind for f in out if f.kind != "info"], ["offer"], name)

    def test_boundary_is_14_days(self):
        self.assertEqual(kinds(run([folder("-tmp-a", 13.9)])), [])
        self.assertEqual([k for k, _ in kinds(run([folder("-tmp-a", 14)]))], ["offer"])

    def test_recent_temp_folder_is_not_offered(self):
        self.assertEqual(kinds(run([folder("-tmp-a", 2)])), [])

    def test_other_folders_only_count_in_the_total(self):
        out = run([folder("-home-u-work-app", 400, 5 * MB), folder("-tmpfoo", 400), folder("-x-tmp-y", 400)])
        self.assertEqual(kinds(out), [])
        info = [f for f in out if f.kind == "info"]
        self.assertEqual(len(info), 1)
        self.assertEqual(info[0].item["total_bytes"], 7 * MB)

    def test_total_includes_offered_folders_and_change_since_last(self):
        out = run([folder("-tmp-a", 30, 2 * MB), folder("-home-u-x", 1, 3 * MB)], last={"total_bytes": 4 * MB})
        info = [f for f in out if f.kind == "info"][0]
        self.assertEqual(info.item["total_bytes"], 5 * MB)
        self.assertEqual(info.item["change_bytes"], MB)

    def test_no_last_means_no_change_figure(self):
        info = [f for f in run([folder("-tmp-a", 30)]) if f.kind == "info"][0]
        self.assertIsNone(info.item["change_bytes"])

    def test_offer_carries_what_cleanup_needs(self):
        f = [x for x in run([folder("-tmp-a", 20, 4 * MB)]) if x.kind == "offer"][0]
        self.assertEqual(f.check, "logs")
        self.assertEqual(f.key, "logs:-tmp-a")
        self.assertEqual(f.size_bytes, 4 * MB)
        self.assertEqual(f.item["path"], "/home/u/.claude/projects/-tmp-a")
        self.assertGreaterEqual(f.age_days, 20)

    def test_days_old_setting_is_used(self):
        self.assertEqual([k for k, _ in kinds(run([folder("-tmp-a", 8)], days_old=7))], ["offer"])

    def test_unreadable_log_folder_is_unchecked_not_empty(self):
        fs = FakeSys()
        fs.now_value = NOW
        fs.fail = {"log_folders": "no permission"}
        out = logs.run(fs, settings.defaults(), None)
        self.assertEqual([f.kind for f in out], ["unchecked"])
        self.assertIn("no permission", out[0].why)


class SysLogFolderTests(unittest.TestCase):
    def make(self, tmp):
        proj = Path(tmp) / "projects"
        (proj / "-tmp-a" / "sub").mkdir(parents=True)
        (proj / "-tmp-a" / "x.jsonl").write_bytes(b"a" * 10)
        (proj / "-tmp-a" / "sub" / "y.jsonl").write_bytes(b"b" * 5)
        old = NOW.timestamp() - 86400 * 30
        os.utime(str(proj / "-tmp-a" / "x.jsonl"), (old, old))
        return Sys(claude_dir=tmp)

    def test_sizes_and_newest_by_stat_without_opening_any_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            s = self.make(tmp)
            with mock.patch("builtins.open", side_effect=AssertionError("a log was opened")), \
                    mock.patch("io.open", side_effect=AssertionError("a log was opened")):
                rows = s.log_folders()
            self.assertEqual([r["name"] for r in rows], ["-tmp-a"])
            self.assertEqual(rows[0]["bytes"], 15)
            self.assertTrue(rows[0]["newest"].tzinfo is not None)
            self.assertEqual(rows[0]["path"], str(Path(tmp) / "projects" / "-tmp-a"))

    def test_missing_projects_folder_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(SysError):
                Sys(claude_dir=tmp).log_folders()


if __name__ == "__main__":
    unittest.main()
