"""audit compare tests. Every run goes through tests/fake_claude, never the real claude."""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from lib import compare  # noqa: E402

FAKE = str(HERE / "fake_claude")
REPO = HERE.parent.parent


def tree(root: Path) -> set:
    out = set()
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d not in (".git", "__pycache__")]
        out.update(os.path.join(dp, f) for f in fn)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cmp-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stage_tmp = self.tmp / "stage"
        self.stage_tmp.mkdir()
        self.log = self.tmp / "calls.log"
        env = {"AUDIT_CLAUDE_BIN": FAKE, "FAKE_CLAUDE_LOG": str(self.log),
               "CLAUDE_PLUGIN_DATA": str(self.tmp / "data")}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        t = mock.patch.object(tempfile, "tempdir", str(self.stage_tmp))
        t.start()
        self.addCleanup(t.stop)
        old = os.getcwd()
        os.chdir(str(self.tmp))
        self.addCleanup(os.chdir, old)

    def plugin(self, name, interrupt=False) -> Path:
        d = self.tmp / name
        (d / ".claude-plugin").mkdir(parents=True)
        (d / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": name, "version": "0.0.1"}))
        (d / "skills" / "hello").mkdir(parents=True)
        (d / "skills" / "hello" / "SKILL.md").write_text("---\nname: hello\n---\nSay hello.\n")
        if interrupt:
            (d / "INTERRUPT").write_text("")
        return d

    def cases(self, spec: dict, grader="regex") -> Path:
        root = self.tmp / "work" / "cases"
        for name, expect in spec.items():
            c = root / name
            (c / "graders").mkdir(parents=True, exist_ok=True)
            (c / "prompt.md").write_text("---\nmax_turns: 4\n---\n\nGreet me.\n")
            (c / "graders" / "criteria.md").write_text("---\ntype: %s\npattern: X\n---\n" % grader)
            if expect is not None:
                (c / "expect.json").write_text(json.dumps(expect))
        return root

    def args(self, a, b=None, cases=None, runs=1, plain=False, yes=True, setup=None):
        return SimpleNamespace(a=str(a), b=str(b) if b else None, plain=plain, setup=setup,
                               cases=str(cases) if cases else None, runs=runs, yes=yes)

    def run_cli(self, args, stdin="y\n"):
        out = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO(stdin)), redirect_stdout(out):
            code = compare.cli(args)
        return code, out.getvalue()

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(x) for x in self.log.read_text().splitlines()]


class CompareTests(Base):
    def test_prints_plan_and_waits(self):
        a, b = self.plugin("pa"), self.plugin("pb")
        cases = self.cases({"greet": None})
        code, out = self.run_cli(self.args(a, b, cases, runs=3, yes=False), stdin="n\n")
        self.assertEqual(self.calls(), [])
        self.assertIn("cases: 1", out)
        self.assertIn("total runs: 6", out)
        self.assertIn("expected cost: unknown", out)
        self.assertEqual(list(self.stage_tmp.iterdir()), [])
        self.assertFalse((self.tmp / "work" / "results").exists())
        self.assertNotEqual(code, 0)

    def test_eval_exit_1_with_results_is_read(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": {"with": [False]}})
        with mock.patch.dict(os.environ, {"FAKE_EVAL_THRESHOLD_EXIT": "1"}):
            code, out = self.run_cli(self.args(a, cases=str(cases), runs=1))
        self.assertEqual(code, 0, out)
        self.assertIn("greet", out)

    def test_results_never_in_repo(self):
        before = tree(REPO)
        cases = self.cases({"greet": None})
        code, out = self.run_cli(self.args(REPO / "audit", REPO / "audit", cases, runs=2))
        self.assertEqual(code, 0)
        self.assertEqual(tree(REPO), before)
        self.assertEqual(len(self.calls()), 2)
        self.assertEqual(list(self.stage_tmp.iterdir()), [])
        self.assertTrue(any((self.tmp / "work" / "results").rglob("*.json")))

    def test_sample_cases_outside_git_results_beside_folder(self):
        a = self.plugin("pa")
        (a / "evals" / "greet" / "graders").mkdir(parents=True)
        (a / "evals" / "greet" / "prompt.md").write_text("Greet me.\n")
        code, _ = self.run_cli(self.args(a))
        self.assertEqual(code, 0)
        self.assertTrue(any((a / "results").rglob("*.json")))
        self.assertFalse((self.tmp / "data" / "compare").exists())

    def test_pass_k(self):
        a, b = self.plugin("pa"), self.plugin("pb")
        cases = self.cases({"greet": {"with": [True, True, True]}})
        code, _ = self.run_cli(self.args(a, cases=cases, runs=3))
        self.assertEqual(code, 0)
        ra = next((self.tmp / "work" / "results").rglob("a.json"))
        cases2 = self.cases({"greet": {"with": [True, True, False]}})
        self.run_cli(self.args(b, cases=cases2, runs=3))
        rb = sorted((self.tmp / "work" / "results").rglob("a.json"))[-1]
        table = compare.compare_table(ra, rb)
        c = table["cases"]["greet"]
        self.assertEqual(c["a"]["passes"], 3)
        self.assertEqual(c["a"]["pass_k"], 1)
        self.assertEqual(c["b"]["passes"], 2)
        self.assertEqual(c["b"]["pass_k"], 0)
        self.assertAlmostEqual(c["b"]["pass_rate"], 2 / 3)
        self.assertEqual(c["a"]["tokens_per_pass"], 15)
        self.assertEqual(c["b"]["tokens_per_pass"], 22.5)
        self.assertEqual(c["a"]["seconds_per_pass"], 2)
        self.assertAlmostEqual(table["cost_usd"], 0.006)

    def test_interrupt_cleans_temp(self):
        a, b = self.plugin("pa"), self.plugin("pb", interrupt=True)
        cases = self.cases({"greet": None})
        code, out = self.run_cli(self.args(a, b, cases))
        self.assertEqual(code, 130)
        self.assertEqual(list(self.stage_tmp.iterdir()), [])
        res = [p for p in (self.tmp / "work" / "results").rglob("*.json") if "aggregate" not in p.name]
        self.assertEqual(len(res), 1)           # side A's results kept, nothing partial for B
        self.assertNotIn("passes", out)         # no table printed

    def test_one_result_set_per_side(self):
        a, b = self.plugin("pa"), self.plugin("pb")
        cases = self.cases({"greet": None, "other": None})
        code, out = self.run_cli(self.args(a, b, cases))
        self.assertEqual(code, 0)
        files = [p for p in (self.tmp / "work" / "results").rglob("*") if p.is_file()]
        main = [p for p in files if not p.name.endswith("-aggregate.json")]
        self.assertEqual(len(main), 2)
        self.assertEqual(len(files), 4)
        self.assertIn("greet", out)
        self.assertIn("other", out)

    def test_llm_graded_marked_uncalibrated(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": None}, grader="llm")
        code, out = self.run_cli(self.args(a, cases=cases))
        self.assertIn("judge not calibrated", out)
        res = next((self.tmp / "work" / "results").rglob("a.json"))
        self.assertTrue(compare.compare_table(res, None)["cases"]["greet"]["judge_not_calibrated"])

    def test_regex_graded_not_marked(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": None})
        code, out = self.run_cli(self.args(a, cases=cases))
        self.assertNotIn("judge not calibrated", out)

    def test_no_publish_always_passed(self):
        a, b = self.plugin("pa"), self.plugin("pb")
        cases = self.cases({"greet": None})
        self.run_cli(self.args(a, b, cases, runs=2))
        self.run_cli(self.args(a, cases=cases, runs=2, plain=True))
        calls = self.calls()
        self.assertEqual(len(calls), 3)
        for c in calls:
            argv = c["argv"]
            self.assertIn("--no-publish", argv)
            self.assertIn("--trust-plugin", argv)
            self.assertEqual(argv[:2], ["plugin", "eval"])
            self.assertEqual(argv[argv.index("--runs") + 1], "2")
            self.assertEqual(c["stdin"], "")
        self.assertEqual([c["argv"][c["argv"].index("--ablation") + 1] for c in calls],
                         ["none", "none", "with-without"])

    def test_plain_compares_with_against_without(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": {"with": [True], "without": [False]}})
        code, out = self.run_cli(self.args(a, cases=cases, plain=True))
        res = next((self.tmp / "work" / "results").rglob("a.json"))
        c = compare.compare_table(res, None)["cases"]["greet"]
        self.assertEqual(c["a"]["pass_rate"], 1)
        self.assertEqual(c["b"]["pass_rate"], 0)
        self.assertIsNone(c["b"]["tokens_per_pass"])

    def test_tokens_unknown_without_trace(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": None})
        self.run_cli(self.args(a, cases=cases))
        res = next((self.tmp / "work" / "results").rglob("a.json"))
        d = json.loads(res.read_text())
        for run in d["cases"][0]["arms"]["with"]:
            run.pop("tokens", None)
            run["tracePath"] = str(self.tmp / "gone.jsonl")
        res.write_text(json.dumps(d))
        self.assertIsNone(compare.compare_table(res, None)["cases"]["greet"]["a"]["tokens_per_pass"])

    def test_expected_cost_from_past_results(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": None})
        self.run_cli(self.args(a, cases=cases, runs=2))
        plan = compare.plan_runs([a, a], cases, 2)
        self.assertEqual(plan["total_runs"], 4)
        self.assertAlmostEqual(plan["expected_cost_usd"], 0.004)

    def test_setup_missing_arm_file_is_usage_error(self):
        code, out = self.run_cli(self.args(self.plugin("pa"), setup="no-such-arm.json"))
        self.assertEqual(code, 2)
        self.assertIn("arm file unreadable", out)

    def test_stage_is_outside_repo(self):
        cases = self.cases({"greet": None})
        s = compare.stage(REPO / "audit", cases)
        try:
            self.assertTrue((s / "evals" / "greet" / "prompt.md").exists())
            self.assertFalse(any((p / ".git").exists() for p in [s, *s.parents]))
        finally:
            shutil.rmtree(s)


def init_repo(path: Path) -> Path:
    import subprocess
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(path), "init", "-q"], check=True, capture_output=True)
    return path.resolve()


class FixTests(Base):
    def test_staged_cases_match_plan(self):
        a = self.plugin("pa")
        for n in ("own1", "own2"):
            (a / "evals" / n).mkdir(parents=True)
            (a / "evals" / n / "prompt.md").write_text("x\n")
        cases = self.cases({"greet": None})
        plan = compare.plan_runs([a], cases, 1)
        staged = compare.stage(a, cases)
        try:
            self.assertEqual([c.name for c in compare.case_dirs(staged / "evals")], ["greet"])
            self.assertEqual(len(compare.case_dirs(staged / "evals")) * 1, plan["total_runs"])
        finally:
            shutil.rmtree(staged)
        self.assertTrue((a / "evals" / "own1" / "prompt.md").exists())

    def test_staged_own_evals_kept_without_cases_flag(self):
        a = self.plugin("pa")
        (a / "evals" / "own1").mkdir(parents=True)
        (a / "evals" / "own1" / "prompt.md").write_text("x\n")
        staged = compare.stage(a, a / "evals")
        try:
            self.assertEqual([c.name for c in compare.case_dirs(staged / "evals")], ["own1"])
        finally:
            shutil.rmtree(staged)

    def records(self, repo):
        from lib import recording
        sys.path.insert(0, str(REPO / "audit" / "vendor"))
        from orch import records
        return records.read_records(recording.RTYPE, str(repo))

    def test_writes_one_record_per_side(self):
        repo = init_repo(self.tmp / "repo")
        os.chdir(str(repo))
        a, b = self.plugin("pa"), self.plugin("pb")
        cases = self.cases({"greet": {"with": [True, False]}})
        code, _ = self.run_cli(self.args(a, b, cases, runs=2))
        self.assertEqual(code, 0)
        recs = [r for r in self.records(repo) if r["body"].get("measured") == "compare-side"]
        self.assertEqual(sorted(r["body"]["side"] for r in recs), ["a", "b"])
        body = recs[0]["body"]
        self.assertEqual(body["cases"], 1)
        self.assertEqual(body["runs"], 2)
        for k in ("passes", "pass_rate", "pass_k", "tokens_per_pass", "seconds_per_pass",
                  "harness_cost_usd", "judge_not_calibrated", "results_path"):
            self.assertIn(k, body)
        self.assertTrue(body["results_path"].endswith(".json"))

    def test_no_record_when_go_declined(self):
        repo = init_repo(self.tmp / "repo")
        os.chdir(str(repo))
        a, b = self.plugin("pa"), self.plugin("pb")
        cases = self.cases({"greet": None})
        code, _ = self.run_cli(self.args(a, b, cases, runs=1, yes=False), stdin="n\n")
        self.assertEqual(code, 1)
        self.assertFalse((repo / ".records").exists())
        self.assertFalse((self.tmp / "data").exists())

    def test_record_outside_git_goes_to_plugin_data_restricted(self):
        a = self.plugin("pa")
        cases = self.cases({"greet": None})
        code, _ = self.run_cli(self.args(a, cases=cases, runs=1))
        self.assertEqual(code, 0)
        found = list((self.tmp / "data").glob("*/audit_result/*.json"))
        self.assertEqual(len(found), 1)
        self.assertEqual(json.loads(found[0].read_text())["sensitivity"], "restricted")

    def test_results_never_inside_a_git_repo(self):
        import hashlib
        repo = init_repo(self.tmp / "gitrepo")
        for name in ("cases", "evals"):
            cd = repo / name
            cd.mkdir()
            got = compare.results_root(cd)
            digest = hashlib.sha256(str(cd.resolve()).encode()).hexdigest()[:12]
            self.assertEqual(got, self.tmp / "data" / "compare" / digest)
        free = self.tmp / "free" / "evals"
        free.mkdir(parents=True)
        self.assertEqual(compare.results_root(free), free.parent / "results")
        odd = self.tmp / "free" / "stuff"
        odd.mkdir()
        self.assertEqual(compare.results_root(odd), odd.parent / "results")

    def test_setup_oserror_prints_one_line(self):
        from lib import setup_runner
        arm = self.tmp / "arm.json"
        (self.tmp / "setup").mkdir()
        arm.write_text(json.dumps({"name": "m", "folder": str(self.tmp / "setup"),
                                   "run_root": str(self.tmp / "runs"), "config": "own", "env": {}}))
        cases = self.cases({"greet": None})
        plug = self.plugin("pa")
        for exc in (shutil.Error("boom"), OSError("disk")):
            with mock.patch.object(setup_runner, "run_setup", side_effect=exc):
                code, out = self.run_cli(self.args(plug, cases=cases, setup=str(arm)))
            self.assertEqual(code, 1)
            self.assertEqual(len(out.strip().splitlines()[-1:]), 1)
            self.assertNotIn("Traceback", out)


if __name__ == "__main__":
    unittest.main()
