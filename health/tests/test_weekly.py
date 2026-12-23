from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import report, settings, store, weekly  # noqa: E402
from fakes import FakeSys  # noqa: E402

FAIL_LINE = "health: the weekly check failed."


class FakeRun:
    """Stands in for every program the weekly job starts: claude, osascript, the notify command.
    Nothing is run; each call is recorded."""

    def __init__(self, doctor=None):
        self.calls = []
        self.doctor = doctor  # (rc, stdout) or an exception to raise for claude

    def __call__(self, argv, timeout=None, cwd=None):
        self.calls.append({"argv": list(argv), "timeout": timeout, "cwd": cwd})
        if os.path.basename(argv[0]) == "claude" or "claude" in os.path.basename(argv[0]):
            d = self.doctor
            if isinstance(d, BaseException):
                raise d
            if d is None:
                d = (0, json.dumps({"is_error": False, "result": "Plan mode is on, so I changed nothing. All good."}))
            return d[0], d[1], ""
        return 0, "", ""

    def named(self, base):
        return [c for c in self.calls if os.path.basename(c["argv"][0]) == base]

    def notes(self):
        return [c["argv"][-1] for c in self.named("osascript")]


class WeeklyBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.watch = self.root / "watch"
        self.watch.mkdir()
        self.env = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": str(self.home)})
        self.env.start()
        self.quiet = mock.patch("sys.stdout", new_callable=io.StringIO)
        self.quiet.start()
        self.claude = self.root / "bin" / "claude"
        self.claude.parent.mkdir()
        self.claude.write_text("#!/bin/sh\nexit 0\n")
        self.claude.chmod(0o755)

    def tearDown(self):
        self.quiet.stop()
        self.env.stop()
        self.tmp.cleanup()

    def cfg(self, **kw):
        c = settings.defaults()
        c.update({"watch": [str(self.watch)], "doctor": True, "paths": {"claude": str(self.claude)}})
        c.update(kw)
        return c

    def weekly_text(self):
        files = sorted(p for p in (self.home / "weekly").glob("*.txt") if p.name != "latest.txt")
        self.assertEqual(len(files), 1)
        return files[0].read_text(encoding="utf-8")


class Weekly(WeeklyBase):
    def test_order_is_check_save_records_doctor_send_notify(self):
        order = []
        run = FakeRun()

        def spy(name, real):
            def f(*a, **k):
                order.append(name)
                return real(*a, **k)
            return f

        def spy_run(argv, timeout=None, cwd=None):
            base = os.path.basename(argv[0])
            order.append("doctor" if base == "claude" else "notify" if base == "osascript" else base)
            return run(argv, timeout, cwd)

        with mock.patch.object(report, "run_all", spy("check", report.run_all)), \
                mock.patch.object(report, "save", spy("save", report.save)), \
                mock.patch.object(store, "sync", spy("records", store.sync)), \
                mock.patch.object(store, "send", spy("send", store.send)):
            weekly.run(FakeSys(), self.cfg(), runner=spy_run)
        self.assertEqual(order, ["check", "save", "records", "doctor", "send", "notify"])

    def test_crash_still_notifies_failed(self):
        run = FakeRun()
        with mock.patch.object(report, "run_all", side_effect=RuntimeError("boom")):
            rc = weekly.run(FakeSys(), self.cfg(), runner=run)
        self.assertNotEqual(rc, 0)
        self.assertEqual(run.notes(), [FAIL_LINE])

    def test_crash_in_records_still_notifies_failed(self):
        run = FakeRun()
        with mock.patch.object(store, "sync", side_effect=OSError("disk full")):
            weekly.run(FakeSys(), self.cfg(), runner=run)
        self.assertEqual(run.notes(), [FAIL_LINE])

    def test_doctor_failing_is_could_not_run_and_rest_stands(self):
        run = FakeRun(doctor=(1, "not json"))
        rc = weekly.run(FakeSys(), self.cfg(), runner=run)
        text = self.weekly_text()
        self.assertIn("/doctor: could not run", text)
        self.assertIn("HEALTH", text)
        self.assertEqual(len(list((self.home / "reports").glob("*.json"))), 1)
        self.assertEqual(len(run.notes()), 1)
        self.assertNotEqual(run.notes()[0], FAIL_LINE)
        self.assertEqual(rc, 3)  # FakeSys has no processes, so the sessions check could not run; doctor adds nothing

    def test_doctor_error_result_is_could_not_run(self):
        run = FakeRun(doctor=(0, json.dumps({"is_error": True, "result": "budget"})))
        weekly.run(FakeSys(), self.cfg(), runner=run)
        self.assertIn("/doctor: could not run", self.weekly_text())

    def test_doctor_past_300s_is_could_not_run(self):
        run = FakeRun(doctor=subprocess.TimeoutExpired(["claude"], 300))
        weekly.run(FakeSys(), self.cfg(), runner=run)
        self.assertEqual(run.named("claude")[0]["timeout"], 300)
        self.assertIn("/doctor: could not run", self.weekly_text())
        self.assertNotEqual(run.notes(), [FAIL_LINE])

    def test_doctor_runs_in_plan_mode_with_cap_in_first_watched_folder(self):
        run = FakeRun()
        weekly.run(FakeSys(), self.cfg(), runner=run)
        c = run.named("claude")[0]
        self.assertEqual(c["argv"][1:3], ["-p", "/doctor"])
        for flag, val in (("--permission-mode", "plan"), ("--max-budget-usd", "1"), ("--output-format", "json")):
            self.assertEqual(c["argv"][c["argv"].index(flag) + 1], val)
        self.assertEqual(c["cwd"], str(self.watch))
        text = self.weekly_text()
        self.assertIn("All good.", text)
        self.assertIn("advice", text)

    def test_doctor_off_runs_no_claude(self):
        run = FakeRun()
        weekly.run(FakeSys(), self.cfg(doctor=False), runner=run)
        self.assertEqual(run.named("claude"), [])

    def test_claude_missing_from_path_but_stored_works(self):
        run = FakeRun()
        empty = self.root / "emptybin"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            weekly.run(FakeSys(), self.cfg(), runner=run)
        self.assertEqual(run.named("claude")[0]["argv"][0], str(self.claude))
        self.assertNotIn("could not", self.weekly_text().split("/doctor", 1)[1])

    def test_stored_claude_gone_is_could_not_check_and_rest_stands(self):
        run = FakeRun()
        gone = str(self.root / "moved" / "claude")
        weekly.run(FakeSys(), self.cfg(paths={"claude": gone}), runner=run)
        self.assertEqual(run.named("claude"), [])
        text = self.weekly_text()
        self.assertIn("/doctor: could not check", text)
        self.assertIn("HEALTH", text)
        self.assertEqual(len(run.notes()), 1)
        self.assertNotEqual(run.notes()[0], FAIL_LINE)

    def test_no_claude_anywhere_is_could_not_check(self):
        run = FakeRun()
        empty = self.root / "emptybin"
        empty.mkdir()
        with mock.patch.dict(os.environ, {"PATH": str(empty)}):
            weekly.run(FakeSys(), self.cfg(paths={}), runner=run)
        self.assertEqual(run.named("claude"), [])
        self.assertIn("/doctor: could not check", self.weekly_text())

    def test_notify_text_is_an_argument_never_in_the_script(self):
        evil = 'health: 1 thing" & (do shell script "touch /tmp/x") & "'
        run = FakeRun()
        with mock.patch.object(report, "line", return_value=evil):
            weekly.run(FakeSys(), self.cfg(doctor=False), runner=run)
        osa = run.named("osascript")
        self.assertEqual(len(osa), 1)
        argv = osa[0]["argv"]
        self.assertEqual(argv[0], "/usr/bin/osascript")
        self.assertEqual(argv[-1], evil)
        script = [argv[i + 1] for i, a in enumerate(argv[:-1]) if a == "-e"]
        self.assertIn("on run argv", script)
        for part in script:
            self.assertNotIn("touch", part)
        self.assertEqual(len(argv), 1 + 2 * len(script) + 1)

    def test_notify_command_gets_the_line_as_its_argument(self):
        run = FakeRun()
        with mock.patch.object(report, "line", return_value="health: nothing to clean up."):
            weekly.run(FakeSys(), self.cfg(doctor=False, notify_command=["/home/u/bin/ping", "--to", "phone"]), runner=run)
        pings = run.named("ping")
        self.assertEqual(pings[0]["argv"], ["/home/u/bin/ping", "--to", "phone", "health: nothing to clean up."])

    def test_cli_weekly_runs_with_the_fakes(self):
        from test_report import load_cli
        cli = load_cli()
        run = FakeRun()
        with mock.patch.object(weekly, "_default_runner", run):
            rc = cli.main(["weekly"], machine=FakeSys(), cfg=self.cfg(doctor=False))
        self.assertIn(rc, (0, 1, 3))
        self.assertEqual(len(run.notes()), 1)


if __name__ == "__main__":
    unittest.main()


class WeeksWaiting(WeeklyBase):
    """The notification adds "(waiting N weeks)" once a weekly report has been ignored (DESIGN 4)."""

    def _r(self, i, offers=True):
        from agent_health.model import Finding
        fs = [Finding("orphans", "orphans:x", "offer", "x")] if offers else []
        return report.Report("2026010%dT090000Z" % i, "2026-01-0%dT09:00:00+00:00" % i, fs)

    def test_counts_ignored_weeks_and_resets_on_nothing(self):
        from agent_health import weekly
        self.assertEqual(weekly.weeks_waiting(self._r(1)), 1)
        self.assertEqual(weekly.weeks_waiting(self._r(2)), 2)
        self.assertTrue(report.line(self._r(3), weekly.weeks_waiting(self._r(3))).endswith("(waiting 3 weeks)"))
        self.assertEqual(weekly.weeks_waiting(self._r(4, offers=False)), 0)
        self.assertEqual(weekly.weeks_waiting(self._r(5)), 1)

    def test_a_cleanup_resets_the_count(self):
        from agent_health import weekly
        weekly.weeks_waiting(self._r(1))
        weekly.weeks_waiting(self._r(2))
        with mock.patch.object(store, "records_all", lambda: [{"time": "2026-01-02T12:00:00Z", "body": {"state": "cleaned"}}]):
            self.assertEqual(weekly.weeks_waiting(self._r(3)), 1)


class WeeklyWaitsForCleanup(WeeklyBase):
    """Review Focus 5: the weekly job fires while a cleanup runs. It waits on the lock, then says so and stops."""

    def test_busy_lock_stops_the_weekly_run_and_says_so(self):
        # Removing the settings.lock around weekly._run makes this fail.
        import subprocess
        import sys as _sys
        from agent_health import weekly
        lib = str(Path(__file__).resolve().parents[1] / "lib")
        code = ("import sys, time; sys.path.insert(0, %r); from agent_health import settings\n"
                "with settings.lock(0):\n    print('held', flush=True); time.sleep(1.5)\n") % lib
        holder = subprocess.Popen([_sys.executable, "-c", code], stdout=subprocess.PIPE, universal_newlines=True)
        self.addCleanup(holder.wait)
        self.assertEqual(holder.stdout.readline().strip(), "held")
        run = FakeRun()
        rc = weekly.run(FakeSys(), self.cfg(lock_wait_s=0, doctor=False), runner=run)
        self.assertEqual(rc, 3)
        self.assertEqual(run.notes(), [weekly.BUSY_LINE])
        self.assertFalse((self.home / "reports").exists() and any((self.home / "reports").iterdir()))
