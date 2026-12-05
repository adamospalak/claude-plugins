import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

from orch import jobs, messages, records  # noqa: E402

PLAN = ("# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Tasks\n\n### T-1: do it\n- Create: `a.py`\n"
        "- Proof: `true`\n\n## Run rules\n\n- Budget: 30 tool calls\n\n## Approval\n\n\n\n## Progress\n\n"
        "plan: x\n")
ORCH = str(PLUGIN / "scripts" / "orch")


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp


class MessagesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = os.path.realpath(self.tmp.name)
        self.job = jobs.new_job(self.cwd, "demo", "words")

    def tearDown(self):
        self.tmp.cleanup()

    def test_send_writes_message_record(self):
        rec = messages.send(self.cwd, self.job.name, "note", "hello", "peer")
        self.assertEqual(rec["type"], "message")
        self.assertEqual(rec["body"], {"to_job": self.job.name, "kind": "note", "text": "hello", "sender": "peer"})
        with self.assertRaises(ValueError):
            messages.send(self.cwd, self.job.name, "bogus", "x", "peer")

    def test_unhandled_filters_job_and_kind(self):
        a = messages.send(self.cwd, self.job.name, "note", "n", "p")
        b = messages.send(self.cwd, self.job.name, "stop", "s", "p")
        messages.send(self.cwd, "other-job", "stop", "s", "p")
        self.assertEqual([m["id"] for m in messages.unhandled(self.cwd, self.job.name)], [a["id"], b["id"]])
        self.assertEqual([m["id"] for m in messages.unhandled(self.cwd, self.job.name, "stop")], [b["id"]])

    def test_receipt_link_handles_message(self):
        m = messages.send(self.cwd, self.job.name, "note", "n", "p")
        records.write_record("receipt", {"STATE": "PARTIAL"}, cwd=self.cwd, links=[m["id"]])
        self.assertEqual(messages.unhandled(self.cwd, self.job.name), [])

    def test_send_and_receipt_link_cli(self):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", CLAUDE_CODE_SESSION_ID="s-9")
        p = subprocess.run([sys.executable, ORCH, "send", self.job.name, "--kind", "stop", "--from", "peer"],
                           input="please stop", cwd=self.cwd, env=env, capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stderr)
        msgs = messages.unhandled(self.cwd, self.job.name, "stop")
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["body"]["text"], "please stop")
        self.assertEqual(msgs[0]["body"]["sender"], "peer")
        bad = subprocess.run([sys.executable, ORCH, "send", self.job.name, "--kind", "x", "--from", "p"],
                             input="t", cwd=self.cwd, env=env, capture_output=True, text=True)
        self.assertEqual(bad.returncode, 2)
        # receipt --link
        (self.job / "plan.md").write_text(PLAN, encoding="utf-8")
        from orch import brief
        b = brief.write_brief(self.job, "T-1", model="m", calls=10, kind="build")
        rtext = ("STATE: PARTIAL\nSCOPE: x\nDELIVERABLE: /x\nDID: nothing\nFOUND: nothing\n"
                 "DID NOT DO: all\nRESIDUE: none\nCHANGED: none\n")
        p = subprocess.run([sys.executable, ORCH, "receipt", "-", "--brief", str(b), "--link", msgs[0]["id"],
                            "--link", "other-id"], input=rtext, cwd=self.cwd, env=env,
                           capture_output=True, text=True)
        out = p.stdout + p.stderr
        if p.returncode == 0:
            r = records.read_records("receipt", self.cwd)[-1]
            self.assertIn(msgs[0]["id"], r["links"])
            self.assertIn("other-id", r["links"])
            self.assertEqual(messages.unhandled(self.cwd, self.job.name, "stop"), [])
        else:
            self.fail("receipt failed: " + out)


if __name__ == "__main__":
    unittest.main()
