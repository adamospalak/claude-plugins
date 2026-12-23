from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import report, settings  # noqa: E402
from agent_health.model import Finding  # noqa: E402
from fakes import FakeSys, Proc  # noqa: E402

NOW = datetime(2026, 1, 20, 12, 0, 0, tzinfo=timezone.utc)
SECRET = "zebra-project-7"


def load_cli():
    loader = importlib.machinery.SourceFileLoader("health_cli", str(PLUGIN / "scripts" / "health"))
    spec = importlib.util.spec_from_loader("health_cli", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def offer(check, name, **kw):
    return Finding(check, "%s:%s" % (check, name), "offer", name, path="/home/u/%s/%s" % (SECRET, name), **kw)


def rep(findings):
    return report.Report("20260120T120000Z", "2026-01-20T12:00:00+00:00", findings)


def orphan_world():
    """A fake machine with one old dev server, nothing else; watch folder missing is avoided."""
    fs = FakeSys()
    fs.now_value = NOW
    fs.procs = [Proc(1, 0, 0, NOW - timedelta(days=9), "/sbin/launchd"),
                Proc(300, 1, 501, NOW - timedelta(days=3), "python3 -m http.server 8000")]
    fs.cwds = {300: "/home/u/%s" % SECRET}
    fs.agent_rows = []
    fs.log_dirs = [{"name": "-tmp-a", "path": "/home/u/.claude/projects/-tmp-a", "bytes": 1000,
                    "newest": NOW - timedelta(days=30)}]
    return fs


def cfg_for(tmp, **kw):
    c = settings.defaults()
    c.update({"uid": 501, "claude_dir": tmp, "watch": [], "host": "me"})
    c.update(kw)
    return c


class RunAllTests(unittest.TestCase):
    def test_runs_all_five_checks_and_builds_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = report.run_all(orphan_world(), cfg_for(tmp))
        self.assertEqual({f.check for f in r.findings if f.kind == "offer"}, {"orphans", "logs"})
        self.assertTrue(r.id)
        self.assertEqual(r.at, NOW.isoformat())

    def test_only_runs_one_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = report.run_all(orphan_world(), cfg_for(tmp), only="orphans")
        self.assertEqual({f.check for f in r.findings}, {"orphans"})

    def test_unknown_only_name_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                report.run_all(orphan_world(), cfg_for(tmp), only="nope")

    def test_one_check_raising_does_not_stop_the_others(self):
        # Removing the try/except around each check in run_all makes this fail.
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("agent_health.checks.orphans.run", side_effect=RuntimeError("boom")):
                r = report.run_all(orphan_world(), cfg_for(tmp))
        bad = [f for f in r.findings if f.kind == "unchecked" and f.check == "orphans"]
        self.assertEqual(len(bad), 1)
        self.assertIn("boom", bad[0].why)
        self.assertTrue([f for f in r.findings if f.check == "logs" and f.kind == "offer"])

    def test_a_check_that_returns_not_a_list_is_unchecked(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch("agent_health.checks.logs.run", return_value=None):
                r = report.run_all(orphan_world(), cfg_for(tmp))
        self.assertTrue([f for f in r.findings if f.check == "logs" and f.kind == "unchecked"])


class TextTests(unittest.TestCase):
    def sample(self):
        return rep([offer("sessions", "s1", age_days=3), offer("sessions", "s2", age_days=4),
                    offer("orphans", "o1", age_days=9), offer("worktrees", "w1"), offer("branches", "b1"),
                    Finding("logs", "logs:total", "info", "Session logs", size_bytes=5 * 1024 ** 3,
                            item={"total_bytes": 5 * 1024 ** 3, "change_bytes": 1024 ** 3}),
                    Finding("worktrees", "worktrees:x", "not_offered", "x", why="unsaved work")])

    def test_one_line_per_group_and_not_checked_always_present(self):
        t = report.text(self.sample(), host="Testbox", when="Tue 20 Jan")
        lines = t.splitlines()
        self.assertTrue(lines[0].startswith("HEALTH  Testbox  health check, Tue 20 Jan"))
        self.assertIn("4 things to clean up", lines[0])
        for n, label in ((1, "Quiet sessions"), (2, "Old servers"), (3, "Merged worktrees"), (4, "Merged branches")):
            self.assertEqual(len([ln for ln in lines if ln.startswith("%d  " % n) and label in ln]), 1, label)
        self.assertEqual([ln for ln in lines if ln.startswith("Not checked")], ["Not checked  nothing"])
        self.assertTrue([ln for ln in lines if ln.startswith("For info")])
        self.assertTrue([ln for ln in lines if ln.startswith("Not offered")])
        self.assertIn('Say "clean up" and pick numbers.', t)

    def test_no_item_lines_without_details(self):
        t = report.text(self.sample(), host="Testbox", when="x")
        self.assertNotIn(SECRET, t)
        self.assertNotIn("s1", t.replace("sessions", ""))

    def test_details_lists_items(self):
        t = report.text(self.sample(), host="Testbox", when="x", details=True)
        self.assertIn(SECRET + "/s1", t)

    def test_nothing_to_clean_text(self):
        t = report.text(rep([]), host="Testbox", when="x")
        self.assertIn("nothing to clean up", t.splitlines()[0])
        self.assertNotIn('Say "clean up"', t)
        self.assertIn("Not checked  nothing", t)

    def test_unchecked_shows_on_not_checked_line(self):
        r = rep([Finding("branches", "branches:r", "unchecked", "Could not check this repo", why="could not run: x")])
        t = report.text(r, host="Testbox", when="x")
        self.assertEqual([ln for ln in t.splitlines() if ln.startswith("Not checked")], ["Not checked  branches"])


class LineTests(unittest.TestCase):
    def test_four_things(self):
        r = rep([offer("sessions", "a"), offer("orphans", "b"), offer("worktrees", "c"), offer("branches", "d")])
        self.assertEqual(report.line(r, 0), 'health: 4 things to clean up. Open Claude and say "clean up".')

    def test_one_thing_is_singular(self):
        self.assertEqual(report.line(rep([offer("logs", "a")]), 0),
                         'health: 1 thing to clean up. Open Claude and say "clean up".')

    def test_things_count_groups_not_items(self):
        r = rep([offer("sessions", "a"), offer("sessions", "b"), offer("sessions", "c")])
        self.assertIn("1 thing to clean up", report.line(r, 0))

    def test_waiting_after_two_ignored_weeks(self):
        r = rep([offer("sessions", "a")])
        self.assertNotIn("waiting", report.line(r, 1))
        self.assertTrue(report.line(r, 2).endswith("(waiting 2 weeks)"))
        self.assertTrue(report.line(r, 3).endswith("(waiting 3 weeks)"))

    def test_nothing(self):
        self.assertEqual(report.line(rep([]), 0), "health: nothing to clean up.")
        self.assertEqual(report.line(rep([Finding("logs", "logs:total", "info", "t")]), 5), "health: nothing to clean up.")

    def test_unchecked_wins_and_says_so(self):
        r = rep([offer("sessions", "a"), Finding("orphans", "orphans:unchecked", "unchecked", "x", why="y")])
        self.assertTrue(report.line(r, 0).startswith("health: 1 check could not run."))
        r2 = rep([Finding("orphans", "o:u", "unchecked", "x"), Finding("branches", "b:u", "unchecked", "x")])
        self.assertEqual(report.line(r2, 0), "health: 2 checks could not run.")

    def test_never_contains_a_fixture_name_path_or_the_mac_name(self):
        r = rep([offer("sessions", SECRET), Finding("orphans", "o:u", "unchecked", SECRET, why=SECRET + " /home/u/x",
                                                    path="/home/u/" + SECRET)])
        out = report.line(r, 2)
        for bad in (SECRET, "/home", "zebra", "Testbox"):
            self.assertNotIn(bad, out)


class StoreTests(unittest.TestCase):
    def test_json_round_trip_and_save_load(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": tmp}):
            r = rep([offer("sessions", "a", size_bytes=7, age_days=1.5, item={"pid": 3})])
            self.assertEqual(json.loads(report.to_json(r))["id"], r.id)
            path = report.save(r)
            self.assertEqual(Path(path), Path(tmp) / "reports" / (r.id + ".json"))
            back = report.load(r.id)
            self.assertEqual(back, r)
            self.assertEqual(report.latest().id, r.id)

    def test_load_rejects_a_path_as_id(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": tmp}):
            with self.assertRaises(ValueError):
                report.load("../settings")

    def test_latest_is_none_when_nothing_saved(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": tmp}):
            self.assertIsNone(report.latest())


class CliTests(unittest.TestCase):
    def go(self, argv, fs=None, cfg=None, tmp=None):
        cli = load_cli()
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": t}):
            c = cfg or cfg_for(tmp or t)
            with redirect_stdout(out), redirect_stderr(err):
                code = cli.main(argv, machine=fs or orphan_world(), cfg=c)
        return code, out.getvalue(), err.getvalue()

    def test_exit_1_when_something_to_clean(self):
        code, out, _ = self.go(["check", "--line"])
        self.assertEqual(code, 1)
        self.assertEqual(out.strip(), 'health: 2 things to clean up. Open Claude and say "clean up".')

    def test_exit_0_when_nothing(self):
        fs = orphan_world()
        fs.log_dirs = []
        fs.procs = fs.procs[:1]
        code, out, _ = self.go(["check", "--line"], fs=fs)
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "health: nothing to clean up.")

    def test_exit_3_wins_over_1_and_line_says_so(self):
        fs = orphan_world()
        fs.fail = {"launchd_pids": "launchctl gone"}  # orphans cannot run; logs still offers
        code, out, _ = self.go(["check", "--line"], fs=fs)
        self.assertEqual(code, 3)
        self.assertIn("1 check could not run", out)

    def test_check_prints_text_without_details_and_with(self):
        code, out, _ = self.go(["check"])
        self.assertIn("Not checked", out)
        self.assertNotIn("Old dev server", out)
        self.assertNotIn(SECRET, out)
        _, out2, _ = self.go(["check", "--details"])
        self.assertIn("Old dev server", out2)
        self.assertIn(SECRET, out2)

    def test_full_check_saves_its_report_and_only_does_not(self):
        cli = load_cli()
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": t}):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                cli.main(["check", "--json"], machine=orphan_world(), cfg=cfg_for(t))
            rid = json.loads(out.getvalue())["id"]
            self.assertEqual(report.load(rid).id, rid)
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                cli.main(["check", "--only", "orphans"], machine=orphan_world(), cfg=cfg_for(t))
            self.assertEqual(len(list(Path(t, "reports").glob("*.json"))), 1)

    def test_not_offered_line_gives_its_reasons(self):
        r = report.Report("x", "2026-01-05T09:00:00+00:00", [
            Finding("worktrees", "worktrees:a", "not_offered", "a", why="not merged into main"),
            Finding("worktrees", "worktrees:b", "not_offered", "b", why="not merged into main"),
            Finding("worktrees", "worktrees:c", "not_offered", "c", why="used recently (3 days ago)")])
        line = [ln for ln in report.text(r).splitlines() if ln.startswith("Not offered")][0]
        self.assertEqual(line, "Not offered  3 worktrees (2 not merged into main, 1 used recently)")

    def test_muted_item_leaves_the_count(self):
        # Removing `findings = _apply_mutes(findings)` in report.run_all makes this fail.
        from agent_health import store
        cli = load_cli()
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": t}):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                cli.main(["check", "--json"], machine=orphan_world(), cfg=cfg_for(t))
            first = [f for f in json.loads(out.getvalue())["findings"] if f["kind"] == "offer"]
            target = [f for f in first if f["check"] == "orphans"][0]
            self.assertTrue(store.mute(target["key"], "leave it running", cfg_for(t)))
            with redirect_stdout(io.StringIO()) as out2, redirect_stderr(io.StringIO()):
                cli.main(["check", "--json"], machine=orphan_world(), cfg=cfg_for(t))
            after = {f["key"]: f for f in json.loads(out2.getvalue())["findings"]}
            self.assertEqual(after[target["key"]]["kind"], "not_offered")
            self.assertEqual(after[target["key"]]["why"], "muted")

    def test_json_output_parses(self):
        code, out, _ = self.go(["check", "--json"])
        self.assertEqual(code, 1)
        self.assertEqual({f["check"] for f in json.loads(out)["findings"] if f["kind"] == "offer"}, {"orphans", "logs"})

    def test_only_runs_one_check(self):
        code, out, _ = self.go(["check", "--only", "logs", "--json"])
        self.assertEqual({f["check"] for f in json.loads(out)["findings"]}, {"logs"})

    def test_bad_usage_exits_2(self):
        for argv in (["check", "--only", "nope"], ["check", "--json", "--line"], ["check", "--frob"]):
            code, _, _ = self.go(argv)
            self.assertEqual(code, 2, argv)

    def test_unreadable_sessions_file_exits_2(self):
        code, _, err = self.go(["check", "--sessions", "/home/u/does-not-exist.json"])
        self.assertEqual(code, 2)
        self.assertTrue(err)

    def test_sessions_file_adds_other_host_info(self):
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "s.json"
            p.write_text(json.dumps([{"id": "q1", "host": "other", "name": "remote one", "state": "idle"}]))
            code, out, _ = self.go(["check", "--only", "sessions", "--json", "--sessions", str(p)])
        info = [f for f in json.loads(out)["findings"] if f["kind"] == "info"]
        self.assertEqual(len(info), 1)
        self.assertEqual(code, 0)

    def test_checks_lists_every_check(self):
        code, out, _ = self.go(["checks"])
        self.assertEqual(code, 0)
        for name in ("sessions", "orphans", "worktrees", "branches", "logs"):
            self.assertIn(name, out)

    def test_script_runs_as_a_process_without_touching_the_machine(self):
        r = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "health"), "checks"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn("logs", r.stdout)
        r = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "health"), "check", "--only", "x"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 2)


if __name__ == "__main__":
    unittest.main()
