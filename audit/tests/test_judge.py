from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from lib import judge  # noqa: E402

STUB = str(HERE / "fake_claude_p")
# judge-runs.py is a private bench driver that lives outside this repo; point JUDGE_RUNS_TOOL at it to run this test.
DRIVER = os.environ.get("JUDGE_RUNS_TOOL", "")
GOOD = {"solved": "yes", "in_scope": "yes", "out_of_scope": [], "quality": 4, "risk": "low", "reason": "fine"}


class JudgeTest(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.tmp = Path(self.td.name)
        self.addCleanup(self.td.cleanup)
        self.log = self.tmp / "calls.log"
        p = mock.patch.dict(os.environ, {"FAKE_CLAUDE_LOG": str(self.log)})
        p.start()
        self.addCleanup(p.stop)

    def test_prompt_has_rubric_task_change_reference(self):
        p = judge.build_prompt("RUBRIC-TEXT", "TASK-TEXT", "CHANGE-TEXT", "REF-TEXT")
        self.assertTrue(p.startswith("RUBRIC-TEXT"))
        self.assertLess(p.index("TASK-TEXT"), p.index("CHANGE-TEXT"))
        self.assertLess(p.index("CHANGE-TEXT"), p.index("REF-TEXT"))
        self.assertIn("one accepted answer, not the only one", p)

    def test_long_change_cut_with_note(self):
        p = judge.build_prompt("R", "T", "x" * 200000, "F")
        self.assertLess(len(p), 160000)
        self.assertIn("the change was cut", p)
        self.assertNotIn("the change was cut", judge.build_prompt("R", "T", "short", "F"))

    def test_good_reply_parsed(self):
        with mock.patch.dict(os.environ, {"FAKE_P_JUDGE": "Here: " + json.dumps(GOOD)}):
            r = judge.judge_one("prompt", STUB, dict(os.environ))
        self.assertIsNone(r["error"])
        self.assertEqual((r["solved"], r["quality"], r["risk"]), ("yes", 4, "low"))
        self.assertEqual(r["costUsd"], 0.002)

    def test_bad_reply_returns_error(self):
        with mock.patch.dict(os.environ, {"FAKE_P_JUDGE": "no json here"}):
            r = judge.judge_one("prompt", STUB, dict(os.environ))
        self.assertIn("not JSON", r["error"])
        with mock.patch.dict(os.environ, {"FAKE_P_JUDGE": json.dumps(dict(GOOD, quality=7))}):
            r = judge.judge_one("prompt", STUB, dict(os.environ))
        self.assertIn("quality", r["error"])
        with mock.patch.dict(os.environ, {"FAKE_P_SLEEP": "3"}):
            r = judge.judge_one("prompt", STUB, dict(os.environ), timeout=1)
        self.assertEqual(r["error"], "timeout")

    def test_runs_outside_repo_with_no_tools(self):
        with mock.patch.dict(os.environ, {"FAKE_P_JUDGE": json.dumps(GOOD)}):
            judge.judge_one("the prompt", STUB, dict(os.environ))
        call = json.loads(self.log.read_text().splitlines()[0])
        argv = call["argv"]
        self.assertEqual(argv[:8], ["-p", "--model", "opus", "--output-format", "json", "--tools", "", "--"])  # a prompt after --tools is read as a tool name
        self.assertEqual(argv[-1], "the prompt")
        self.assertEqual(call["stdin"], "")
        cwd = Path(call["cwd"]).resolve()
        self.assertFalse(cwd.exists())
        self.assertFalse(any((q / ".git").exists() for q in [cwd] + list(cwd.parents)))

    @unittest.skipUnless(DRIVER and os.path.isfile(DRIVER), "JUDGE_RUNS_TOOL not set: the private bench driver is not in this repo")
    def test_driver_transcripts_and_results(self):
        cases = self.tmp / "cases"
        (cases / "t1" / "t1").mkdir(parents=True)
        (cases / "t1" / "t1" / "prompt.md").write_text("---\nmax_turns: 3\n---\n\nDo the T1 thing.\n")
        (cases / "t1-ref").mkdir()
        (cases / "t1-ref" / "fix.patch").write_text("REFPATCH\n")
        rubric = self.tmp / "RUBRIC.md"
        rubric.write_text("---\nprovenance: x\n---\n\nRUBRIC BODY\n")
        tr = self.tmp / "tr"
        tr.mkdir()
        (tr / "R03.md").write_text("# R03, task t1\n\nCHANGE-FROM-TRANSCRIPT\n")
        res = self.tmp / "res"
        (res / "art" / "t1-1").mkdir(parents=True)
        (res / "art" / "t1-1" / "diff.patch").write_text("CHANGE-FROM-DIFF\n")
        setup = res / "setup.json"
        setup.write_text(json.dumps({"arm": "SECRETARM", "cases": [
            {"name": "t1", "arms": {"with": [{"artifacts": "art/t1-1"}]}}]}))
        env = dict(os.environ, AUDIT_CLAUDE_BIN=STUB, FAKE_P_JUDGE=json.dumps(GOOD))
        out1, out2 = self.tmp / "o1", self.tmp / "o2"

        def run(*args):
            return subprocess.run([sys.executable, DRIVER, "--rubric", str(rubric), "--cases", str(cases),
                                   *args], env=env, capture_output=True, text=True, cwd=str(self.tmp))

        r = run("--transcripts", str(tr), "--out", str(out1))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads((out1 / "R03.json").read_text())
        self.assertEqual(got["solved"], "yes")
        self.assertIn("R03 yes", r.stdout)
        self.assertIn("total cost", r.stdout)
        r = run("--results", str(setup), "--out", str(out2))
        self.assertEqual(r.returncode, 0, r.stderr)
        tag = hashlib.sha256(str(setup.resolve()).encode()).hexdigest()[:8]
        self.assertTrue((out2 / ("%s-t1-1.json" % tag)).is_file())
        prompts = [json.loads(l)["argv"][-1] for l in self.log.read_text().splitlines()]
        self.assertEqual(len(prompts), 2)
        prompts.sort(key=lambda q: "CHANGE-FROM-DIFF" in q)
        self.assertTrue(prompts[0].startswith("RUBRIC BODY"))
        self.assertNotIn("provenance", prompts[0])
        self.assertIn("Do the T1 thing.", prompts[0])
        self.assertNotIn("max_turns", prompts[0])
        self.assertIn("CHANGE-FROM-TRANSCRIPT", prompts[0])
        self.assertIn("REFPATCH", prompts[0])
        self.assertIn("CHANGE-FROM-DIFF", prompts[1])
        self.assertFalse(any("SECRETARM" in p for p in prompts))
        # rerun skips; --force reruns
        run("--results", str(setup), "--out", str(out2))
        self.assertEqual(len(self.log.read_text().splitlines()), 2)
        run("--results", str(setup), "--out", str(out2), "--force")
        self.assertEqual(len(self.log.read_text().splitlines()), 3)


if __name__ == "__main__":
    unittest.main()
