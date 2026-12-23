from __future__ import annotations

import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import settings, setup, weekly  # noqa: E402


class FakeRun:
    """Stands in for launchctl and osascript: records each call, runs nothing."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, timeout=None, cwd=None):
        self.calls.append(list(argv))
        return 0, "", ""

    def named(self, base):
        return [c for c in self.calls if os.path.basename(c[0]) == base]


def tree(folder: Path) -> list:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*")) if folder.exists() else []


class SetupBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.agents = self.root / "LaunchAgents"
        self.archive = self.root / "archive"
        self.env = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": str(self.home)})
        self.env.start()
        self.answers = {"watch": ["/home/u/code"], "archive": str(self.archive), "when": "Wed 18:30",
                        "doctor": True, "paths": {"claude": "/home/u/bin/claude", "git": "/usr/bin/git"}}

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def install(self):
        run = FakeRun()
        p = setup.plan(self.answers)
        setup.install(p, runner=run, agents_dir=str(self.agents))
        return run, p


class Setup(SetupBase):
    def test_print_changes_nothing(self):
        from test_report import load_cli
        cli = load_cli()
        af = self.root / "answers.json"
        af.write_text(json.dumps(self.answers))
        run = FakeRun()
        out = io.StringIO()
        with mock.patch.object(setup, "_default_runner", run), redirect_stdout(out):
            rc = cli.main(["setup", "--print", "--answers", str(af)])
        self.assertEqual(rc, 0)
        self.assertEqual(run.calls, [])
        self.assertFalse(self.home.exists())
        self.assertFalse(self.agents.exists())
        self.assertIn("StartCalendarInterval", out.getvalue())
        self.assertIn("/usr/bin/python3", out.getvalue())

    def test_plan_writes_nothing(self):
        setup.plan(self.answers)
        self.assertFalse(self.home.exists())

    def test_install_writes_settings(self):
        self.install()
        saved = settings.load()
        self.assertEqual(saved["watch"], ["/home/u/code"])
        self.assertEqual(saved["when"], "Wed 18:30")
        self.assertEqual(saved["paths"]["claude"], "/home/u/bin/claude")
        self.assertEqual(saved["app_version"], setup.plugin_version())

    def test_install_copies_the_app_into_home(self):
        self.install()
        app = self.home / "app" / setup.plugin_version()
        self.assertTrue((app / "scripts" / "health").is_file())
        self.assertTrue((app / "lib" / "agent_health" / "weekly.py").is_file())
        self.assertTrue((app / ".claude-plugin" / "plugin.json").is_file())
        self.assertFalse((app / "tests").exists())

    def test_install_plist_passes_plutil_lint_with_the_chosen_time(self):
        run, p = self.install()
        plists = list(self.agents.glob("*.plist"))
        self.assertEqual(len(plists), 1)
        lint = subprocess.run(["/usr/bin/plutil", "-lint", str(plists[0])], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(lint.returncode, 0, lint.stdout + lint.stderr)
        data = plistlib.loads(plists[0].read_bytes())
        self.assertEqual(data["StartCalendarInterval"], {"Weekday": 3, "Hour": 18, "Minute": 30})
        app = self.home / "app" / setup.plugin_version()
        self.assertEqual(data["ProgramArguments"], ["/usr/bin/python3", str(app / "scripts" / "health"), "weekly"])
        self.assertEqual(data["EnvironmentVariables"]["AGENT_HEALTH_HOME"], str(self.home))

    def test_install_loads_through_launchctl_and_sends_a_test_notification(self):
        run, p = self.install()
        boots = [c for c in run.named("launchctl") if c[1] == "bootstrap"]
        self.assertEqual(len(boots), 1)
        self.assertEqual(boots[0][2], "gui/%d" % os.getuid())
        self.assertEqual(boots[0][3], str(self.agents / (setup.LABEL + ".plist")))
        notes = run.named("osascript")
        self.assertEqual(len(notes), 1)
        self.assertTrue(notes[0][-1].startswith("health:"))

    def test_remove_unloads_and_moves_the_plist_to_the_archive(self):
        self.install()
        run = FakeRun()
        renamed = []
        real = os.rename

        def spy(a, b):
            renamed.append((a, b))
            return real(a, b)

        with mock.patch.object(setup.os, "rename", spy):
            where = setup.remove(runner=run, agents_dir=str(self.agents))
        outs = [c for c in run.named("launchctl") if c[1] == "bootout"]
        self.assertEqual(outs, [["/bin/launchctl", "bootout", "gui/%d/%s" % (os.getuid(), setup.LABEL)]])
        self.assertEqual(list(self.agents.glob("*.plist")), [])
        self.assertTrue(Path(where).is_file())
        self.assertTrue(where.startswith(str(self.archive)))
        self.assertEqual(len(renamed), 1)

    def test_check_says_when_installed_copy_is_older(self):
        msg = setup.stale(dict(settings.defaults(), app_version="0.0.1"))
        self.assertIn("0.0.1", msg)
        self.assertIn("health setup --update", msg)
        self.assertIsNone(setup.stale(dict(settings.defaults(), app_version=setup.plugin_version())))
        self.assertIsNone(setup.stale(settings.defaults()))

    def test_cli_check_prints_the_stale_line(self):
        from fakes import FakeSys
        from test_report import load_cli
        cli = load_cli()
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["check"], machine=FakeSys(), cfg=dict(settings.defaults(), app_version="0.0.1"))
        self.assertIn("health setup --update", out.getvalue())

    def test_update_copies_the_new_version_and_reloads(self):
        self.install()
        s = settings.load()
        s["app_version"] = "0.0.1"
        settings.save(s)
        run = FakeRun()
        setup.update(runner=run, agents_dir=str(self.agents))
        self.assertEqual(settings.load()["app_version"], setup.plugin_version())
        self.assertEqual([c[1] for c in run.named("launchctl")], ["bootout", "bootstrap"])


if __name__ == "__main__":
    unittest.main()
