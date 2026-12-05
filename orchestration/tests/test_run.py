import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

from orch import approval, claims, jobs  # noqa: E402

ORCH = str(PLUGIN / "scripts" / "orch")

PLAN = (
    "# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Decisions\n\nUse A.\n\n"
    "## Tasks\n\n### T-1: do it\n- Create: `a.py`\n- Proof: `true`\n\n## Run rules\n\n"
    "- Budget: 30 tool calls\n\n## Approval\n\n\n\n## Progress\n\nplan: x\n\n## Deferred\n\nnone\n")

BLOCKED = ("STATE: BLOCKED\nQUESTIONS: Which storage? Recommended: sqlite.\n"
           "QUESTIONS: Ship it now? Recommended: no.\nRESIDUE: none")

STUB = """#!%s
import json, os, sys
with open(os.environ["STUB_ARGV"], "w") as f:
    json.dump(sys.argv[1:], f)
with open(os.environ["STUB_ARGV"] + ".cwd", "w") as f:
    f.write(os.getcwd())
print(json.dumps({"type": "result", "result": os.environ["STUB_RESULT"]}))
""" % sys.executable


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp


class RunTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = self.tmp.name
        self.stubdir = tempfile.TemporaryDirectory()
        self.stub = os.path.join(self.stubdir.name, "claude")
        with open(self.stub, "w") as f:
            f.write(STUB)
        os.chmod(self.stub, 0o755)
        self.argv_file = os.path.join(self.stubdir.name, "argv.json")

    def tearDown(self):
        self.tmp.cleanup()
        self.stubdir.cleanup()

    def orch(self, *args, result=BLOCKED, session=None):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
                   ORCH_CLAUDE_BIN=self.stub, STUB_ARGV=self.argv_file, STUB_RESULT=result)
        env.pop("CLAUDE_PLUGIN_DATA", None)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        env.pop("CLAUDE_SESSION_ID", None)
        if session:
            env["CLAUDE_CODE_SESSION_ID"] = session
        return subprocess.run([ORCH] + list(args), cwd=self.cwd, env=env, capture_output=True, text=True)

    def stub_ran(self):
        return os.path.exists(self.argv_file)

    def _job_with_plan(self):
        job = jobs.new_job(self.cwd, "demo", "build a thing")
        (job / "plan.md").write_text(PLAN, encoding="utf-8")
        return job

    def test_run_request_returns_blocked_with_questions(self):
        r = self.orch("run", "--request", "add a settings page")
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertIn("STATE: BLOCKED", r.stdout)
        self.assertIn("Recommended: sqlite", r.stdout)
        recs = list((Path(self.cwd) / ".records" / "receipt").glob("*.json"))
        self.assertEqual(len(recs), 1)
        body = json.loads(recs[0].read_text())["body"]
        self.assertEqual(body["channel"], "headless")
        self.assertIsNone(body["agent_id"])
        self.assertEqual(body["STATE"], "BLOCKED")

    def test_run_exit_codes_for_complete_and_other(self):
        self.assertEqual(self.orch("run", "--request", "x", result="STATE: COMPLETE").returncode, 0)
        self.assertEqual(self.orch("run", "--request", "x", result="no receipt at all").returncode, 1)

    def test_run_passes_plugin_dir_and_auto_mode(self):
        self.orch("run", "--request", "add a settings page")
        argv = json.load(open(self.argv_file))
        self.assertEqual(argv[0], "-p")
        self.assertIn("add a settings page", argv[1])
        self.assertIn("never take your own recommendation", argv[1].lower())
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "auto")
        self.assertEqual(os.path.realpath(argv[argv.index("--plugin-dir") + 1]), str(PLUGIN.resolve()))
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        self.assertEqual(os.path.realpath(open(self.argv_file + ".cwd").read()),
                         os.path.realpath(self.cwd))

    def test_run_job_refuses_without_approval(self):
        job = self._job_with_plan()
        r = self.orch("run", "--job", job.name)
        self.assertEqual(r.returncode, 1)
        self.assertFalse(self.stub_ran())
        self.assertIn("no approval", r.stdout + r.stderr)

    def test_run_job_runs_with_valid_approval_and_refuses_after_change(self):
        job = self._job_with_plan()
        approval.record(self.cwd, job, scope="plan", shown="s", question="q", options=["Yes"],
                        answer="Yes", channel="AskUserQuestion", session_id="s1")
        r = self.orch("run", "--job", job.name, result="STATE: COMPLETE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(job.name, json.load(open(self.argv_file))[1])
        os.unlink(self.argv_file)
        (job / "plan.md").write_text(PLAN.replace("Use A.", "Use B."), encoding="utf-8")
        r = self.orch("run", "--job", job.name)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Decisions", r.stdout + r.stderr)
        self.assertFalse(self.stub_ran())

    def test_run_contract_requires_matching_approval(self):
        c = Path(self.cwd) / "t.md"
        c.write_text("TASK: x\n", encoding="utf-8")
        r = self.orch("run", "--contract", str(c))
        self.assertEqual(r.returncode, 1)
        self.assertFalse(self.stub_ran())
        approval.record(self.cwd, None, scope="contract", shown="s", question="q", options=["Yes"],
                        answer="Yes", channel="AskUserQuestion", session_id="s1", contract=c)
        r = self.orch("run", "--contract", str(c))
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn(str(c.resolve()), json.load(open(self.argv_file))[1])
        os.unlink(self.argv_file)
        c.write_text("TASK: changed\n", encoding="utf-8")
        r = self.orch("run", "--contract", str(c))
        self.assertEqual(r.returncode, 1)
        self.assertFalse(self.stub_ran())

    def test_resume_respects_claim(self):
        job = self._job_with_plan()
        claims.claim(self.cwd, job.name, "other-session")
        r = self.orch("resume", job.name, session="mine")
        self.assertEqual(r.returncode, 1)
        self.assertIn("other-session", r.stdout + r.stderr)
        self.assertFalse(self.stub_ran())

    def test_resume_runs_skill_for_latest_phase(self):
        job = jobs.new_job(self.cwd, "demo", "words")
        r = self.orch("resume", job.name, session="mine", result="STATE: COMPLETE")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        prompt = json.load(open(self.argv_file))[1]
        self.assertIn("orchestration:intake", prompt)
        self.assertIn(job.name, prompt)


if __name__ == "__main__":
    unittest.main()
