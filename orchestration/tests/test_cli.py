import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

from orch import jobs, records  # noqa: E402

ORCH = str(PLUGIN / "scripts" / "orch")
FIXTURE_JOB = PLUGIN / "tests" / "fixtures" / "jobs" / "2026-01-01-sample"

PLAN = (
    "# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Decisions\n\nUse A.\n\n"
    "## Tasks\n\n### T-1: do it\n- Create: `a.py`\n- Proof: `true`\n\n## Run rules\n\n"
    "- Budget: 30 tool calls\n- Stop: on red\n\n## Approval\n\n\n\n## Progress\n\nplan: x\n\n## Deferred\n\nnone\n")


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def orch(self, *args, stdin="", session=None):
        env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1")
        env.pop("CLAUDE_PLUGIN_DATA", None)
        env.pop("CLAUDE_CODE_SESSION_ID", None)
        env.pop("CLAUDE_SESSION_ID", None)
        if session:
            env["CLAUDE_CODE_SESSION_ID"] = session
        return subprocess.run([ORCH] + list(args), cwd=self.cwd, input=stdin, env=env,
                              capture_output=True, text=True)

    def _job(self):
        job = jobs.new_job(self.cwd, "demo", "my words")
        (job / "plan.md").write_text(PLAN, encoding="utf-8")
        return job

    def test_check_exit_codes(self):
        job = self._job()
        bad = self.orch("check", "intake", job.name)
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertTrue(bad.stdout.strip())
        usage = self.orch("check", "nonsense", job.name)
        self.assertEqual(usage.returncode, 2)
        none = self.orch("check", "intake", "no-such-job")
        self.assertEqual(none.returncode, 2)
        sample = Path(self.cwd) / "docs" / "jobs" / FIXTURE_JOB.name
        sample.mkdir(parents=True)
        for f in FIXTURE_JOB.iterdir():
            (sample / f.name).write_bytes(f.read_bytes())
        ok = self.orch("check", "intake", sample.name)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

    def test_brief_then_receipt_roundtrip(self):
        job = self._job()
        b = self.orch("brief", job.name, "T-1", "--model", "sonnet", "--calls", "20", "--kind", "build")
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        brief = b.stdout.strip()
        self.assertTrue(Path(brief).exists() or (Path(self.cwd) / brief).exists())
        receipt = Path(self.cwd) / "r.md"
        receipt.write_text("STATE: COMPLETE\nKIND: build\nCHANGED: a.py\nFOUND: x (a.py:1)\n", encoding="utf-8")
        r = self.orch("receipt", str(receipt), "--brief", brief)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rid = r.stdout.strip().split()[-1]
        recs = records.read_records("receipt", self.cwd)
        self.assertEqual([x["id"] for x in recs], [rid])
        self.assertEqual(recs[0]["body"]["STATE"], "COMPLETE")
        receipt.write_text("STATE: MAYBE\n", encoding="utf-8")
        self.assertEqual(self.orch("receipt", str(receipt), "--brief", brief).returncode, 1)
        v = self.orch("verdict", rid, "--accept", "--why", "looks right")
        self.assertEqual(v.returncode, 0, v.stdout + v.stderr)
        verdicts = records.read_records("verdict", self.cwd)
        self.assertEqual(len(verdicts), 1)
        self.assertEqual(verdicts[0]["links"], [rid])
        self.assertEqual(verdicts[0]["body"]["verdict"], "accept")
        self.assertEqual(self.orch("verdict", "nope", "--accept", "--why", "x").returncode, 1)

    def test_orch_refuses_approval_record(self):
        job = self._job()
        r = self.orch("approval", "record", job.name)
        self.assertEqual(r.returncode, 2)
        self.assertIn("hook", r.stderr)
        self.assertEqual(records.read_records("approval", self.cwd), [])
        ok = self.orch("approval", "request", job.name, "--scope", "plan")
        self.assertEqual(ok.returncode, 0, ok.stderr)
        data = json.loads(ok.stdout)
        self.assertEqual(data["question"], "Approve the plan for job %s?" % job.name)
        self.assertEqual(data["options"], ["Yes, approve (Recommended)", "Not yet"])
        self.assertIn("AC-1: it works", data["shown"])
        on_disk = json.loads((job / ".approval-request.json").read_text())
        self.assertEqual(on_disk["scope"], "plan")
        self.assertEqual(on_disk["job"], job.name)
        self.assertEqual(on_disk["yes_label"], "Yes, approve (Recommended)")
        shown = self.orch("approval", "request", job.name, "--scope", "plan", stdin="custom text")
        self.assertEqual(json.loads(shown.stdout)["shown"], "custom text")

    def test_context_reads_last_usage(self):
        t = Path(self.cwd) / "t.jsonl"
        lines = [
            {"type": "assistant", "message": {"usage": {"input_tokens": 1, "cache_read_input_tokens": 2,
                                                         "cache_creation_input_tokens": 3}}},
            {"type": "assistant", "message": {"usage": {"input_tokens": 100, "cache_read_input_tokens": 20000,
                                                         "cache_creation_input_tokens": 300}}},
            {"type": "user", "message": {"content": "hi"}},
        ]
        t.write_text("\n".join(json.dumps(x) for x in lines) + "\nnot json\n", encoding="utf-8")
        r = self.orch("context", "--transcript", str(t))
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertEqual(data["tokens"], 20400)
        self.assertEqual(data["hard_line"], 180000)
        w = self.orch("context", "--transcript", str(t), "--window", "100000")
        self.assertEqual(json.loads(w.stdout)["hard_line"], 90000)
        # a huge transcript: only the tail is read
        big = Path(self.cwd) / "big.jsonl"
        with open(str(big), "w") as f:
            f.write(json.dumps(lines[0]) + "\n")
            f.write(("x" * 1000 + "\n") * 5000)
            f.write(json.dumps(lines[1]) + "\n")
        self.assertEqual(json.loads(self.orch("context", "--transcript", str(big)).stdout)["tokens"], 20400)

    def test_claim_uses_claude_code_session_id(self):
        job = self._job()
        first = self.orch("claim", job.name, session="sess-aaa")
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        second = self.orch("claim", job.name, session="sess-bbb")
        self.assertEqual(second.returncode, 1, second.stdout + second.stderr)
        self.assertIn("sess-aaa", second.stdout)

    def test_status_lists_jobs_and_phase(self):
        job = self._job()
        self.orch("claim", job.name)
        self.orch("approval", "request", job.name, "--scope", "plan")
        r = self.orch("status")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(job.name, r.stdout)
        self.assertIn("plan", r.stdout)
        self.assertIn("claim", r.stdout)
        self.assertIn("approval request", r.stdout)


if __name__ == "__main__":
    unittest.main()
