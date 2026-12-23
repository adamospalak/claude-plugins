"""Defects a review of 0.2.0 found, each reproduced here before its fix."""
from __future__ import annotations

import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_lifecycle import ID, row  # noqa: E402
from test_report import SECRET, cfg_for, load_cli, orphan_world  # noqa: E402
from test_setup import FakeRun, SetupBase  # noqa: E402
from agent_health import actions, lifecycle, report, settings, setup  # noqa: E402
from agent_health.checks import repos  # noqa: E402
from agent_health.model import Finding  # noqa: E402
from fakes import FakeSys  # noqa: E402


class SkipMatching(unittest.TestCase):
    def test_wrong_letter_case_still_skips_on_a_disk_that_ignores_case(self):
        with tempfile.TemporaryDirectory() as t:
            os.makedirs(t + "/Code/Old/r/.git")
            if not os.path.isdir(t + "/code/old"):
                self.skipTest("this disk tells upper and lower case apart")
            cfg = {"watch": [t], "ignore": [t + "/code/old"]}
            self.assertEqual(repos.find(cfg), ([], []))
            self.assertTrue(settings.ignored(cfg, t + "/Code/Old/r"))
            self.assertFalse(settings.ignored(cfg, t + "/Code"))

    def test_one_folder_as_text_is_one_folder(self):
        cfg = {"ignore": "/home/u/old"}
        self.assertTrue(settings.ignored(cfg, "/home/u/old/x"))
        self.assertFalse(settings.ignored(cfg, "/home/u/live"))

    def test_each_kind_of_path_counts_in_the_report_and_at_cleanup(self):
        for field in ("cwd", "path", "repo"):
            f = Finding("orphans", "orphans:x", "offer", "x", path="/live", item={field: "/skip/a"})
            with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": t}), \
                    mock.patch("agent_health.checks.orphans.run", return_value=[f]):
                cfg = cfg_for(t, ignore=["/skip"])
                self.assertEqual(report.run_all(FakeSys(), cfg, only="orphans").findings, [], field)
                self.assertIn("folder you skip", actions.do(FakeSys(), cfg, f).why, field)

    def test_a_server_whose_folder_is_unknown_is_not_offered_when_folders_are_skipped(self):
        fs = orphan_world()
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": t}):
            before = [f for f in report.run_all(fs, cfg_for(t), only="orphans").findings if f.kind == "offer"]
            self.assertEqual(len(before), 1)
            fs.cwds = {}
            cfg = cfg_for(t, ignore=["/home/u/" + SECRET])
            after = report.run_all(fs, cfg, only="orphans").findings
            self.assertEqual([f.kind for f in after], ["not_offered"])
            self.assertFalse(actions.do(fs, cfg, before[0]).done)
        self.assertEqual(fs.stopped, [])


class Answers(SetupBase):
    def test_lists_must_be_lists_and_folders_full_paths(self):
        for bad in ({"ignore": "/x/old"}, {"watch": "/x"}, {"private_words": "zebra"}, {"notify_command": "ping"},
                    {"ignore": ["Code/Old"]}, {"watch": ["code"]}, {"private_folders": ["work"]}, {"ignore": [3]}):
            with self.assertRaises(setup.SetupError, msg=str(bad)):
                setup.plan(dict(self.answers, **bad))


class FailRun(FakeRun):
    """launchctl bootstrap fails `times` times (every time when None)."""

    def __init__(self, times=None, exc=None):
        FakeRun.__init__(self)
        self.left, self.exc = times, exc

    def __call__(self, argv, timeout=None, cwd=None):
        FakeRun.__call__(self, argv, timeout, cwd)
        if "bootstrap" in argv and (self.left is None or self.left > 0):
            if self.left is not None:
                self.left -= 1
            if self.exc:
                raise self.exc
            return 5, "", "Input/output error"
        return 0, "", ""


class FailedUpdate(SetupBase):
    def setUp(self):
        SetupBase.setUp(self)
        p = mock.patch.object(setup, "RETRY_S", 0)
        p.start()
        self.addCleanup(p.stop)
        self.install()
        s = settings.load()
        s["app_version"] = "0.0.1"
        settings.save(s)
        self.plist = next(self.agents.glob("*.plist"))
        old = plistlib.loads(self.plist.read_bytes())
        old["ProgramArguments"][1] = "/old/copy"
        self.plist.write_bytes(plistlib.dumps(old))

    def update(self, run):
        return setup.update(runner=run, agents_dir=str(self.agents))

    def test_the_old_job_is_put_back_and_the_error_says_so(self):
        run = FailRun(times=setup.TRIES)
        with self.assertRaisesRegex(setup.SetupError, "the job you had is back on"):
            self.update(run)
        self.assertEqual(plistlib.loads(self.plist.read_bytes())["ProgramArguments"][1], "/old/copy")
        self.assertEqual(settings.load()["app_version"], "0.0.1")

    def test_when_nothing_loads_the_error_says_the_job_is_off(self):
        with self.assertRaisesRegex(setup.SetupError, "weekly job is off"):
            self.update(FailRun())
        self.assertIsNotNone(setup.stale(settings.load(), str(self.agents)))

    def test_a_launchctl_that_hangs_is_an_error_not_a_crash(self):
        with self.assertRaises(setup.SetupError):
            self.update(FailRun(exc=subprocess.TimeoutExpired(["launchctl"], 30)))

    def test_a_short_failure_is_tried_again(self):
        self.update(FailRun(times=1))
        self.assertEqual(settings.load()["app_version"], setup.plugin_version())

    def test_a_first_install_that_fails_leaves_no_job_file(self):
        self.plist.rename(self.root / "aside")
        with self.assertRaisesRegex(setup.SetupError, "weekly job is off"):
            setup.install(setup.plan({}), runner=FailRun(), agents_dir=str(self.agents))
        self.assertEqual(list(self.agents.glob("*.plist")), [])


class Downgrade(SetupBase):
    def test_an_older_plugin_does_not_replace_a_newer_job(self):
        self.install()
        s = settings.load()
        s["app_version"] = "9.9.9"
        settings.save(s)
        for go in (lambda: setup.update(runner=FakeRun(), agents_dir=str(self.agents)),
                   lambda: setup.install(setup.plan({}), runner=FakeRun(), agents_dir=str(self.agents))):
            with self.assertRaisesRegex(setup.SetupError, "9.9.9.*[Rr]estart Claude Code"):
                go()
        self.assertEqual(settings.load()["app_version"], "9.9.9")

    def test_after_a_removal_an_older_version_can_be_installed(self):
        self.install()
        setup.remove(runner=FakeRun(), agents_dir=str(self.agents))
        s = settings.load()
        s["app_version"] = "9.9.9"
        settings.save(s)
        setup.install(setup.plan({}), runner=FakeRun(), agents_dir=str(self.agents))
        self.assertEqual(settings.load()["app_version"], setup.plugin_version())

    def test_update_prints_the_version(self):
        self.install()
        out = io.StringIO()
        with mock.patch.object(setup, "_agents_dir", lambda a=None: self.agents), \
                mock.patch.object(setup, "_default_runner", FakeRun()), redirect_stdout(out):
            self.assertEqual(load_cli().main(["setup", "--update"]), 0)
        self.assertIn("the weekly job now runs health %s" % setup.plugin_version(), out.getvalue())


class Gone(SetupBase):
    def test_same_plugin_from_another_marketplace_is_not_gone(self):
        fs = FakeSys()
        fs.plugin_rows = [row("0.2.0", pid="health@new-place")]
        s = lifecycle.state(fs, {"plugin_id": ID}, "0.2.0")
        self.assertEqual(s.name, "unknown")
        self.assertIn("health@new-place", s.why)

    def test_a_custom_claude_folder_reaches_the_weekly_job(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/home/u/cfg"}):
            p = setup.plan(self.answers)
        self.assertEqual(p["plist"]["EnvironmentVariables"]["CLAUDE_CONFIG_DIR"], "/home/u/cfg")
        self.assertEqual(p["settings"]["claude_dir"], "/home/u/cfg")
        with mock.patch.dict(os.environ):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertNotIn("CLAUDE_CONFIG_DIR", setup.plan(self.answers)["plist"]["EnvironmentVariables"])

    def test_the_saved_id_is_kept_while_it_still_holds(self):
        fs = FakeSys()
        fs.plugin_rows = [row("1", str(setup.PLUGIN))]
        s = setup.plan(self.answers, machine=fs)["settings"]
        settings.save(s)
        fs.plugin_rows = [row("1", "/elsewhere")]  # now run from a checkout
        self.assertEqual(setup.plan({}, machine=fs)["settings"]["plugin_id"], ID)
        fs.fail["plugins"] = "no"
        self.assertEqual(setup.plan({}, machine=fs)["settings"]["plugin_id"], ID)


class MissedAfterReinstall(SetupBase):
    def test_a_recent_reinstall_starts_the_count_again(self):
        self.install()
        d = self.home / "weekly"
        d.mkdir()
        now = datetime.now(timezone.utc)
        (d / "history.jsonl").write_text(json.dumps({"at": (now - timedelta(days=60)).isoformat()}) + "\n")
        self.assertIsNone(setup.missed(now, str(self.agents)))


class RemoveAcrossDisks(SetupBase):
    def test_the_job_file_still_leaves_launchagents(self):
        self.install()
        real = os.rename

        def rename(a, b):
            if str(b).startswith(str(self.archive)):
                raise OSError(18, "Cross-device link")
            return real(a, b)

        with mock.patch.object(setup.os, "rename", rename):
            where = setup.remove(runner=FakeRun(), agents_dir=str(self.agents))
        self.assertTrue(where.startswith(str(self.home)))
        self.assertEqual(list(self.agents.glob("*.plist")), [])


class UndoCommand(unittest.TestCase):
    def test_a_program_with_a_space_in_its_path_starts_again(self):
        with tempfile.TemporaryDirectory() as t:
            prog = Path(t) / "My App" / "serve it"
            prog.parent.mkdir()
            prog.write_text('#!/bin/sh\necho "ran $1 $2"\n')
            prog.chmod(0o755)
            line = "/bin/sh -c " + actions.shlex.quote(actions.restart("%s --port 80" % prog))
            r = subprocess.run(["/bin/sh", "-c", line], stdout=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.stdout, "ran --port 80\n")

    def test_other_commands_are_left_alone(self):
        self.assertEqual(actions.restart("npx -y some-mcp"), "npx -y some-mcp")
        self.assertEqual(actions.restart("/bin/sleep 5"), "/bin/sleep 5")


class Docs(unittest.TestCase):
    def test_readme_shows_no_bare_health_command_to_run(self):
        t = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        for bare in ("`health setup --remove`", "`health history`", "`health setup --update`"):
            self.assertNotIn(bare, t)


if __name__ == "__main__":
    unittest.main()
