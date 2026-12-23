"""Setup keeps the job honest: archive folder, launcher, one-setting changes, plugin updated or removed, runs that stop."""
from __future__ import annotations

import io
import json
import os
import plistlib
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_setup import FakeRun, SetupBase, tree  # noqa: E402
from test_weekly import FakeRun as WeeklyRun, WeeklyBase  # noqa: E402
from test_report import load_cli  # noqa: E402
from fakes import FakeSys  # noqa: E402
from agent_health import lifecycle, settings, setup, weekly  # noqa: E402

ID = "health@some-market"


def row(version, path="/cache/health", pid=ID):
    return {"id": pid, "version": version, "installPath": path, "scope": "local", "enabled": False}


class Archive(SetupBase):
    def test_install_creates_the_archive_folder_and_print_says_so(self):
        self.assertIn("Create the archive folder: %s" % self.archive, setup.show(setup.plan(self.answers)))
        self.assertFalse(self.archive.exists())
        self.install()
        self.assertTrue(self.archive.is_dir())

    def test_update_creates_a_missing_archive_folder(self):
        self.install()
        self.archive.rmdir()
        setup.update(runner=FakeRun(), agents_dir=str(self.agents))
        self.assertTrue(self.archive.is_dir())

    def test_archive_on_another_disk_stops_setup_before_anything_is_written(self):
        watch = self.root / "code"
        watch.mkdir()
        self.answers["watch"] = [str(watch)]
        with mock.patch.object(setup, "_disk", lambda p: 1 if str(p) == str(watch) else 2):
            with self.assertRaisesRegex(setup.SetupError, "another disk"):
                self.install()
        self.assertFalse(self.home.exists())
        self.assertFalse(self.archive.exists())

    def test_no_archive_is_a_note_and_a_relative_one_an_error(self):
        self.answers["archive"] = None
        self.assertTrue([n for n in setup.plan(self.answers)["notes"] if "archive" in n])
        self.answers["archive"] = "old"
        with self.assertRaises(setup.SetupError):
            setup.plan(self.answers)


class OneSetting(SetupBase):
    def test_changing_one_setting_keeps_the_rest(self):
        self.answers["private_words"] = ["zebra"]
        self.install()
        s = setup.plan({"when": "Fri 08:00"})["settings"]
        self.assertEqual((s["when"], s["watch"], s["private_words"], s["doctor"]),
                         ("Fri 08:00", ["/home/u/code"], ["zebra"], True))
        self.assertEqual(s["paths"]["git"], "/usr/bin/git")
        self.assertNotEqual(s["paths"].get("claude"), "/home/u/bin/claude")  # not there: looked for again

    def test_null_puts_a_setting_back_to_its_default(self):
        self.answers["notify_command"] = ["ping"]
        self.answers["days_old"] = 30
        self.install()
        s = setup.plan({"notify_command": None, "days_old": None})["settings"]
        self.assertIsNone(s["notify_command"])
        self.assertEqual(s["days_old"], 14)

    def test_home_folder_sign_is_expanded(self):
        s = setup.plan(dict(self.answers, watch=["~/code"], ignore=["~/code/old"]))["settings"]
        self.assertEqual(s["watch"], [os.path.expanduser("~/code")])
        self.assertEqual(s["ignore"], [os.path.expanduser("~/code/old")])

    def test_a_skip_folder_that_does_not_exist_is_a_note(self):
        p = setup.plan(dict(self.answers, ignore=[str(self.root / "nope")]))
        self.assertTrue([n for n in p["notes"] if "nope" in n])


class Launcher(SetupBase):
    def test_launcher_runs_the_installed_copy_from_any_folder(self):
        self.install()
        r = subprocess.run([str(self.home / "health"), "checks"], cwd="/", stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, universal_newlines=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("worktrees", r.stdout)

    def test_install_and_update_refuse_to_run_from_the_jobs_own_copy(self):
        self.install()
        before = tree(self.home)
        for flag in ("--update", "--install"):
            r = subprocess.run([str(self.home / "health"), "setup", flag], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, universal_newlines=True)
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn("own copy", r.stderr)
        self.assertEqual(tree(self.home), before)


class Stale(SetupBase):
    def old(self):
        return dict(settings.load(), app_version="0.0.1")

    def test_message_is_a_command_that_runs_as_printed(self):
        self.install()
        msg = setup.stale(self.old(), agents_dir=str(self.agents))
        self.assertIn("0.0.1", msg)
        self.assertIn("python3 %s setup --update" % (setup.PLUGIN / "scripts" / "health"), msg)

    def test_quiet_once_the_job_was_removed(self):
        self.install()
        setup.remove(runner=FakeRun(), agents_dir=str(self.agents))
        self.assertIsNone(setup.stale(self.old(), agents_dir=str(self.agents)))

    def test_a_job_that_belongs_to_another_health_home_is_not_ours(self):
        self.install()
        plist = next(self.agents.glob("*.plist"))
        d = plistlib.loads(plist.read_bytes())
        d["EnvironmentVariables"]["AGENT_HEALTH_HOME"] = "/elsewhere"
        plist.write_bytes(plistlib.dumps(d))
        self.assertIsNone(setup.installed(str(self.agents)))


class MissedRuns(SetupBase):
    def at(self, days):
        return datetime.now(timezone.utc) + timedelta(days=days)

    def ran(self, when):
        d = self.home / "weekly"
        d.mkdir(parents=True, exist_ok=True)
        (d / "history.jsonl").write_text(json.dumps({"id": "x", "at": when.isoformat(), "offers": 0}) + "\nnot json\n")

    def age(self, days):
        p = next(self.agents.glob("*.plist"))
        t = self.at(-days).timestamp()
        os.utime(str(p), (t, t))

    def test_says_when_the_last_run_is_over_eight_days_old(self):
        self.install()
        self.age(40)
        self.ran(self.at(-16))
        self.assertIn("16 days ago", setup.missed(self.at(0), str(self.agents)))
        self.ran(self.at(-3))
        self.assertIsNone(setup.missed(self.at(0), str(self.agents)))

    def test_never_ran_counts_from_the_install(self):
        self.install()
        self.assertIsNone(setup.missed(self.at(0), str(self.agents)))
        self.age(12)
        self.assertIn("never", setup.missed(self.at(0), str(self.agents)))

    def test_quiet_when_no_job_is_installed(self):
        self.ran(self.at(-90))
        self.assertIsNone(setup.missed(self.at(0), str(self.agents)))

    def test_check_prints_both_lines(self):
        self.install()
        self.age(40)
        out = io.StringIO()
        with mock.patch.object(setup, "_agents_dir", lambda a=None: self.agents), redirect_stdout(out):
            fs = FakeSys()
            fs.now_value = self.at(0)
            load_cli().main(["check"], machine=fs, cfg=dict(settings.load(), app_version="0.0.1"))
        self.assertIn("setup --update", out.getvalue())
        self.assertIn("weekly job has never finished a run", out.getvalue())


class PluginId(SetupBase):
    def test_id_is_found_by_the_folder_it_runs_from(self):
        fs = FakeSys()
        fs.plugin_rows = [row("9", "/other", "health@other"), row("1", str(setup.PLUGIN))]
        self.assertEqual(setup.plan(self.answers, machine=fs)["settings"]["plugin_id"], ID)

    def test_not_from_a_marketplace_or_unreadable_gives_no_id(self):
        fs = FakeSys()
        fs.plugin_rows = [row("9", "/other")]
        self.assertIsNone(setup.plan(self.answers, machine=fs)["settings"]["plugin_id"])
        fs.fail["plugins"] = "no"
        self.assertIsNone(setup.plan(self.answers, machine=fs)["settings"]["plugin_id"])


class State(unittest.TestCase):
    def state(self, rows=None, fail=None, pid=ID, have="0.2.0"):
        fs = FakeSys()
        fs.plugin_rows = rows or []
        if fail:
            fs.fail["plugins"] = fail
        return lifecycle.state(fs, {"plugin_id": pid}, have)

    def test_same(self):
        self.assertEqual(self.state([row("0.2.0")]).name, "same")

    def test_older_plugin_is_not_an_update(self):
        self.assertEqual(self.state([row("0.1.0")]).name, "same")

    def test_newer_takes_the_newest_of_two_installs(self):
        s = self.state([row("0.3.0", "/c/3"), row("0.10.0", "/c/10"), row("99", "/x", "health@other")])
        self.assertEqual((s.name, s.version, s.path), ("newer", "0.10.0", "/c/10"))

    def test_gone_only_from_a_list_that_was_read(self):
        self.assertEqual(self.state([row("1", pid="x@y")]).name, "gone")
        self.assertEqual(self.state([]).name, "gone")
        self.assertEqual(self.state(fail="exit 1").name, "unknown")

    def test_no_id_is_unknown_never_gone(self):
        self.assertEqual(self.state([row("9")], pid=None).name, "unknown")

    def test_disabled_is_not_gone(self):
        self.assertEqual(self.state([dict(row("0.2.0"), enabled=False)]).name, "same")


class WeeklyTells(WeeklyBase):
    def go(self, rows=None, fail=None, pid=ID):
        fs, run = FakeSys(), WeeklyRun()
        fs.plugin_rows = rows or []
        if fail:
            fs.fail["plugins"] = fail
        weekly.run(fs, self.cfg(doctor=False, plugin_id=pid), runner=run)
        return run.notes()[0], (self.home / "weekly" / "latest.txt").read_text()

    def test_newer(self):
        note, text = self.go([row("99.0", "/c/it's 99")])
        self.assertIn('Update ready: say "update health".', note)
        self.assertNotIn("/c/", note)
        self.assertIn("python3 '/c/it'\"'\"'s 99/scripts/health' setup --update", text)

    def test_gone(self):
        note, text = self.go([])
        self.assertIn("Plugin removed, weekly job still on.", note)
        self.assertIn("%s setup --remove" % (self.home / "health"), text)

    def test_unreadable_says_so_in_the_report_only(self):
        note, text = self.go(fail="exit 1")
        self.assertNotIn("lugin", note)
        self.assertIn("Could not check the plugin's version", text)
        self.assertIn("exit 1", text)

    def test_same_adds_nothing(self):
        note, text = self.go([row(setup.plugin_version())])
        self.assertNotIn("pdate", note)
        self.assertNotIn("lugin", text)

    def test_title_is_weekly_check(self):
        self.assertIn("weekly check,", self.go([])[1].splitlines()[0])


class RemoveFromCopy(SetupBase):
    def test_remove_still_works_from_the_jobs_own_copy(self):
        self.install()
        app = next((self.home / "app").iterdir())
        with mock.patch.object(setup, "PLUGIN", app):
            self.assertTrue(setup.remove(runner=FakeRun(), agents_dir=str(self.agents)))
        self.assertEqual(list(self.agents.glob("*.plist")), [])
        self.assertTrue((self.home / "settings.json").exists())


if __name__ == "__main__":
    unittest.main()
