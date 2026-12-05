from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from lib import compare, setup_runner  # noqa: E402

STUB = str(Path(__file__).resolve().parent / "fake_claude_p")


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): (p.read_text() if p.is_file() else None) for p in sorted(root.rglob("*"))}


class SetupRunnerTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)
        self.log = self.tmp / "calls.log"
        patch = mock.patch.dict(os.environ, {"FAKE_CLAUDE_LOG": str(self.log)})
        patch.start()
        self.addCleanup(patch.stop)
        self.folder = self.tmp / "setup"
        self.folder.mkdir()
        (self.folder / "CLAUDE.md").write_text("rules\n")
        self.run_root = self.tmp / "runs"
        self.arm = {"name": "mine", "folder": str(self.folder), "run_root": str(self.run_root),
                    "config": "own", "env": {"ARM_TEST": "yes"}}

    def case(self, name="greet", graders=None, front="max_turns: 4\ntimeoutSeconds: 60\n", cases=None):
        cases = cases or self.tmp / "work" / "cases"
        c = cases / name
        (c / "graders").mkdir(parents=True, exist_ok=True)
        (c / "prompt.md").write_text("---\n%s---\n\nGreet me.\n" % front)
        for gname, body in (graders if graders is not None else {"g": "type: regex\npattern: ok\ntarget: last_message\n"}).items():
            (c / "graders" / (gname + ".md")).write_text("---\n%s---\n\ncriteria text\n" % body)
        return cases

    def calls(self):
        return [json.loads(l) for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def run_it(self, cases, runs=1, arm=None):
        return setup_runner.run_setup(arm or self.arm, cases, runs, claude=STUB, dest=self.tmp / "out")

    def git_folder(self):
        import subprocess
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base"]):
            subprocess.run(["git", "-C", str(self.folder)] + args, check=True, capture_output=True)

    def one(self, cases, env=None, runs=1):
        with mock.patch.dict(os.environ, env or {}):
            return json.loads(self.run_it(cases, runs=runs).read_text())

    def test_diff_saved_with_commits_and_untracked(self):
        self.git_folder()
        cases = self.case(graders={"c": "type: command\nrun: echo graderfile > added_by_grader.txt\n"})
        res = self.one(cases, {"FAKE_P_COMMIT": "from_commit.txt", "FAKE_P_WRITE": "untracked.txt"})
        run = res["cases"][0]["arms"]["with"][0]
        self.assertEqual(run["artifacts"], "runs/greet/1")
        self.assertEqual(len(run["startCommit"]), 40)
        patch = (self.tmp / "out" / "runs" / "greet" / "1" / "diff.patch").read_text()
        self.assertIn("from_commit.txt", patch)
        self.assertIn("untracked.txt", patch)
        self.assertNotIn("added_by_grader.txt", patch)

    def test_suite_and_baseline_saved(self):
        cases = self.case(front="suite: echo out; echo err 1>&2; exit 3\n")
        res = self.one(cases, runs=2)
        out = self.tmp / "out"
        self.assertEqual((out / "baseline" / "greet" / "suite.txt").read_text().splitlines()[0], "exit 3")
        txt = (out / "runs" / "greet" / "2" / "suite.txt").read_text()
        self.assertEqual(txt.splitlines()[0], "exit 3")
        self.assertIn("out", txt)
        self.assertIn("err", txt)
        runs = res["cases"][0]["arms"]["with"]
        self.assertEqual([r["suiteExit"] for r in runs], [3, 3])
        self.assertEqual(res["arm"], "mine")
        self.assertEqual(res["args"], [])
        cases2 = self.case("slow", front="suiteTimeoutSeconds: 1\nsuite: sleep 5\n", cases=self.tmp / "c2")
        res2 = self.one(cases2)
        self.assertEqual((out / "runs" / "slow" / "1" / "suite.txt").read_text().splitlines()[0], "timeout")
        self.assertIsNone(res2["cases"][0]["arms"]["with"][0]["suiteExit"])

    def test_command_grader_output_saved(self):
        cases = self.case(graders={"c": "type: command\nrun: echo hello; exit 2\n"})
        self.one(cases)
        lines = (self.tmp / "out" / "runs" / "greet" / "1" / "grader-c.txt").read_text().splitlines()
        self.assertEqual(lines[0], "2")
        self.assertIn("hello", lines)

    def test_log_cost_from_session_log(self):
        cfg = self.tmp / "cfg"
        self.arm["config"] = str(cfg)
        res = self.one(self.case(), {"FAKE_P_SESSION_DIR": str(cfg)})
        run = res["cases"][0]["arms"]["with"][0]
        self.assertEqual(run["logTokens"], 1100)
        self.assertAlmostEqual(run["logCostUsd"], (1000 * 4.0 + 100 * 20.0) / 1e6)
        self.arm["config"] = str(self.tmp / "empty")
        self.assertIsNone(self.one(self.case(cases=self.tmp / "c3"))["cases"][0]["arms"]["with"][0]["logCostUsd"])

    def test_no_git_copy_still_runs(self):
        res = self.one(self.case(front="suite: true\n"))
        run = res["cases"][0]["arms"]["with"][0]
        self.assertIsNone(run["startCommit"])
        self.assertTrue(run["passed"])
        self.assertFalse((self.tmp / "out" / "runs" / "greet" / "1" / "diff.patch").exists())
        self.assertEqual(run["suiteExit"], 0)

    def test_arm_env_applied(self):
        cases = self.case()
        self.run_it(cases)
        c = self.calls()[0]
        self.assertEqual(c["arm_test"], "yes")
        self.assertIsNone(c["config_dir"])
        self.assertEqual(c["argv"][:5], ["-p", "--output-format", "json", "--max-turns", "4"])
        self.assertEqual(c["argv"][5], "Greet me.")
        self.assertEqual(c["stdin"], "")
        self.assertTrue(str(Path(c["cwd"]).resolve()).startswith(str(self.run_root.resolve())))

    def test_arm_args_before_prompt(self):
        self.arm["args"] = ["--permission-mode", "auto", "--max-budget-usd", "3"]
        self.run_it(self.case())
        argv = self.calls()[0]["argv"]
        self.assertEqual(argv[5:9], ["--permission-mode", "auto", "--max-budget-usd", "3"])
        self.assertEqual(argv[-1], "Greet me.")

    def test_arm_args_must_be_text_list(self):
        p = self.tmp / "bad-arm.json"
        p.write_text(json.dumps(dict(self.arm, args="--x")))
        with self.assertRaises(ValueError):
            setup_runner.load_arm(p)

    def test_config_path_sets_config_dir(self):
        self.arm["config"] = str(self.tmp / "cfg")
        self.run_it(self.case())
        self.assertEqual(self.calls()[0]["config_dir"], str(self.tmp / "cfg"))

    def test_fresh_copy_per_run(self):
        cases = self.case()
        with mock.patch.dict(os.environ, {"FAKE_P_WRITE": "scratch.txt"}):
            before = tree(self.folder)
            self.run_it(cases, runs=2)
        self.assertEqual(tree(self.folder), before)
        cwds = [c["cwd"] for c in self.calls()]
        self.assertEqual(len(cwds), 2)
        self.assertNotEqual(cwds[0], cwds[1])
        self.assertEqual(list(self.run_root.iterdir()), [])  # copies removed after grading

    def test_source_folder_unchanged(self):
        cases = self.case(graders={"f": "type: file_exists\npath: scratch.txt\n"})
        with mock.patch.dict(os.environ, {"FAKE_P_WRITE": "scratch.txt"}):
            before = tree(self.folder)
            res = json.loads(self.run_it(cases).read_text())
        self.assertEqual(tree(self.folder), before)
        self.assertTrue(res["cases"][0]["arms"]["with"][0]["passed"])

    def graded(self, graders, env=None):
        cases = self.case(graders=graders, cases=self.tmp / ("w%d" % len(list(self.tmp.iterdir()))) / "cases")
        with mock.patch.dict(os.environ, env or {}):
            res = json.loads(self.run_it(cases).read_text())
        return res["cases"][0]["arms"]["with"][0]

    def test_mechanical_grader_pass_fail(self):
        ok = self.graded({"r": "type: regex\npattern: ok\ntarget: last_message\n"})
        self.assertTrue(ok["passed"])
        self.assertFalse(self.graded({"r": "type: regex\npattern: nope\ntarget: last_message\n"})["passed"])
        self.assertFalse(self.graded({"r": "type: regex\npattern: ok\nmatch: not_contains\n"})["passed"])
        self.assertTrue(self.graded({"r": "type: regex\npattern: OK\nflags: i\n"})["passed"])
        self.assertFalse(self.graded({"f": "type: file_exists\npath: missing.txt\n"})["passed"])
        self.assertTrue(self.graded({"f": "type: file_exists\npath: CLAUDE.md\n"})["passed"])

    def test_command_grader(self):
        self.assertTrue(self.graded({"c": "type: command\nrun: test -f CLAUDE.md\n"})["passed"])
        self.assertFalse(self.graded({"c": "type: command\nrun: test -f nothing\n"})["passed"])

    def test_llm_grader_marked_uncalibrated(self):
        cases = self.case(graders={"j": "type: llm\n"})
        path = self.run_it(cases)
        res = json.loads(path.read_text())
        self.assertTrue(res["cases"][0]["arms"]["with"][0]["passed"])
        self.assertIn("llm", [g["type"] for g in res["cases"][0]["graders"]])
        judge = [c for c in self.calls() if "--model" in c["argv"]][0]
        self.assertEqual(judge["argv"][:6], ["-p", "--model", "opus", "--output-format", "json", judge["argv"][5]])
        table = compare.compare_table(path, None)
        self.assertTrue(table["cases"]["greet"]["judge_not_calibrated"])
        with mock.patch.dict(os.environ, {"FAKE_P_JUDGE": "FAIL"}):
            self.assertFalse(json.loads(self.run_it(cases).read_text())["cases"][0]["arms"]["with"][0]["passed"])

    def test_unknown_grader_skipped_not_passed(self):
        run = self.graded({"x": "type: vibes\n"})
        self.assertFalse(run["passed"])
        self.assertTrue(run["graders"][0].get("skipped"))

    def test_results_shape_matches_compare(self):
        cases = self.case("a", cases=None)
        self.case("b", graders={"r": "type: regex\npattern: nope\n"}, cases=cases)
        path = self.run_it(cases, runs=2)
        self.assertEqual(path.parent, self.tmp / "out")
        res = json.loads(path.read_text())
        run = res["cases"][0]["arms"]["with"][0]
        # duration is the runner's own clock; claude -p's duration_ms is kept as harnessDurationSeconds
        self.assertEqual((run["costUsd"], run["harnessDurationSeconds"], run["turns"]), (0.002, 1.5, 3))
        self.assertGreater(run["durationSeconds"], 0)
        self.assertLess(run["durationSeconds"], 60)
        self.assertEqual(run["tokens"], 135)
        table = compare.compare_table(path, None)
        self.assertEqual(table["cases"]["a"]["a"]["passes"], 2)
        self.assertEqual(table["cases"]["b"]["a"]["passes"], 0)
        self.assertEqual(table["cases"]["a"]["a"]["tokens_per_pass"], 135)
        self.assertAlmostEqual(table["cost_usd"], 0.008)

    def test_default_dest_is_private_results_root(self):
        cases = self.case()
        path = setup_runner.run_setup(self.arm, cases, 1, claude=STUB)
        self.assertEqual(path.parent.parent, compare.results_root(cases))

    def test_error_run_not_passed(self):
        run = self.graded({"r": "type: regex\npattern: ok\n"}, env={"FAKE_P_ERROR": "1"})
        self.assertFalse(run["passed"])
        self.assertTrue(run["error"])

    def test_timeout_not_passed_and_copy_removed(self):
        cases = self.case(front="timeoutSeconds: 1\n")
        with mock.patch.dict(os.environ, {"FAKE_P_SLEEP": "5"}):
            res = json.loads(self.run_it(cases).read_text())
        self.assertFalse(res["cases"][0]["arms"]["with"][0]["passed"])
        self.assertEqual(list(self.run_root.iterdir()), [])

    def test_interrupt_removes_copy_keeps_results(self):
        cases = self.case("a")
        self.case("b", cases=cases)
        real = setup_runner._claude_p
        n = {"i": 0}

        def boom(*a, **k):
            n["i"] += 1
            if n["i"] == 2:
                raise KeyboardInterrupt
            return real(*a, **k)
        with mock.patch.object(setup_runner, "_claude_p", boom):
            with self.assertRaises(KeyboardInterrupt):
                self.run_it(cases)
        self.assertEqual(list(self.run_root.iterdir()), [])
        saved = json.loads((self.tmp / "out" / "setup.json").read_text())
        self.assertEqual(len(saved["cases"][0]["arms"]["with"]), 1)
        self.assertTrue(saved["partial"])

    def test_load_arm_validates(self):
        p = self.tmp / "arm.json"
        p.write_text(json.dumps(self.arm))
        self.assertEqual(setup_runner.load_arm(p)["name"], "mine")
        for bad in ({"env": {"A": 1}}, {"name": ""}, {"folder": str(self.tmp / "nope")}, {"config": ""}, {"run_root": None}):
            p.write_text(json.dumps({**self.arm, **bad}))
            with self.assertRaises(ValueError):
                setup_runner.load_arm(p)
        p.write_text("{not json")
        with self.assertRaises(ValueError):
            setup_runner.load_arm(p)

    def test_run_root_inside_folder_refused(self):
        for rr in (self.folder, self.folder / "runs" / "deep"):
            p = self.tmp / "arm.json"
            p.write_text(json.dumps({"name": "m", "folder": str(self.folder), "run_root": str(rr),
                                     "config": "own"}))
            with self.assertRaises(ValueError) as cm:
                setup_runner.load_arm(p)
            self.assertIn("run_root", str(cm.exception))
        ok = self.tmp / "arm2.json"
        ok.write_text(json.dumps({"name": "m", "folder": str(self.folder), "run_root": str(self.run_root),
                                  "config": "own"}))
        self.assertEqual(setup_runner.load_arm(ok)["name"], "m")

    def test_setup_cli_run_root_inside_folder_exit_2(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        p = self.tmp / "arm.json"
        p.write_text(json.dumps({"name": "m", "folder": str(self.folder), "run_root": str(self.folder / "r"),
                                 "config": "own"}))
        out = io.StringIO()
        with redirect_stdout(out):
            code = compare.cli(SimpleNamespace(a=None, b=None, plain=False, setup=str(p), cases=None,
                                               runs=1, yes=True))
        self.assertEqual(code, 2)
        self.assertIn("run_root", out.getvalue())

    def test_setup_writes_one_record(self):
        import io
        import subprocess
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        repo = self.tmp / "repo"
        repo.mkdir()
        subprocess.run(["git", "-C", str(repo), "init", "-q"], check=True, capture_output=True)
        cases = self.case()
        old = os.getcwd()
        os.chdir(str(repo))
        self.addCleanup(os.chdir, old)
        env = {"AUDIT_CLAUDE_BIN": STUB, "CLAUDE_PLUGIN_DATA": str(self.tmp / "data")}
        arm = self.tmp / "arm.json"
        arm.write_text(json.dumps(dict(self.arm, env={})))
        with mock.patch.dict(os.environ, env), redirect_stdout(io.StringIO()):
            code = compare.cli(SimpleNamespace(a=None, b=None, plain=False, setup=str(arm), cases=str(cases),
                                               runs=2, yes=True))
        self.assertEqual(code, 0)
        found = list((repo / ".records" / "audit_result").glob("*.json"))
        self.assertEqual(len(found), 1)
        body = json.loads(found[0].read_text())["body"]
        self.assertEqual(body["measured"], "compare-side")
        self.assertEqual(body["runs"], 2)
        self.assertEqual(body["passes"], 2)


class SetupCliTest(unittest.TestCase):
    def test_cli_prints_plan_and_table(self):
        import io
        from contextlib import redirect_stdout
        from types import SimpleNamespace
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
                os.environ, {"AUDIT_CLAUDE_BIN": STUB, "CLAUDE_PLUGIN_DATA": td + "/data"}):
            tmp = Path(td)
            old = os.getcwd()
            os.chdir(td)
            self.addCleanup(os.chdir, old)
            (tmp / "setup").mkdir()
            arm = tmp / "arm.json"
            arm.write_text(json.dumps({"name": "mine", "folder": str(tmp / "setup"), "run_root": str(tmp / "runs"),
                                       "config": "own", "env": {}}))
            c = tmp / "work" / "cases" / "greet"
            (c / "graders").mkdir(parents=True)
            (c / "prompt.md").write_text("Greet me.\n")
            (c / "graders" / "g.md").write_text("---\ntype: regex\npattern: ok\n---\n")
            args = SimpleNamespace(a=None, b=None, plain=False, setup=str(arm), cases=str(tmp / "work" / "cases"),
                                   runs=2, yes=False)
            for stdin, code in (("n\n", 1), ("y\n", 0)):
                out = io.StringIO()
                with mock.patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out):
                    self.assertEqual(compare.cli(args), code)
                text = out.getvalue()
                self.assertIn("cases: 1", text)
                self.assertIn("runs per case: 2", text)
                self.assertIn("arm: mine", text)
                self.assertIn("run root: %s" % (tmp / "runs"), text)
            self.assertIn("greet side A: passes 2/2", text)
            self.assertTrue((tmp / "work" / "results").is_dir())


if __name__ == "__main__":
    unittest.main()
