import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from orch import approval, jobs  # noqa: E402


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp

PLAN = (
    "# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Decisions\n\nUse A.\n\n"
    "## Tasks\n\n### T-1: do it\n- Create: `a.py`\n- Proof: `true`\n\n## Run rules\n\n"
    "- Budget: 30 tool calls\n- Stop: on red\n\n## Approval\n\n\n\n## Progress\n\nplan: x\n\n## Deferred\n\nnone\n")


class ApprovalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _job(self):
        job = jobs.new_job(self.cwd, "demo", "my words")
        (job / "plan.md").write_text(PLAN, encoding="utf-8")
        return job

    def test_only_the_offered_yes_counts(self):
        job = self._job()
        for answer in ("Yes, but do NOT start yet", "yes but change the budget first", "Approve? not sure", "Yes, go", "No", ""):
            rec = self._record(job, answer=answer)
            self.assertFalse(rec["body"]["approved"], answer)
            self.assertFalse(approval.valid(self.cwd, job)[0], answer)
        for answer in ("Yes", " yes "):
            self.assertTrue(self._record(job, answer=answer)["body"]["approved"], answer)

    def _record(self, job, answer="Yes", channel="AskUserQuestion", **kw):
        return approval.record(self.cwd, job, scope="plan", shown="summary", question="Approve?",
                               options=["Yes", "No"], answer=answer, channel=channel,
                               session_id="s1", **kw)

    def test_approval_valid_until_covered_edit(self):
        job = self._job()
        rec = self._record(job)
        self.assertTrue(rec["body"]["approved"])
        self.assertEqual(approval.valid(self.cwd, job), (True, []))
        plan = job / "plan.md"
        plan.write_text(PLAN.replace("do it", "do it better"), encoding="utf-8")
        self.assertEqual(approval.valid(self.cwd, job), (True, []))
        plan.write_text(PLAN.replace("Use A.", "Use B."), encoding="utf-8")
        self.assertEqual(approval.valid(self.cwd, job), (False, ["Decisions"]))

    def test_no_approval_and_declined(self):
        job = self._job()
        self.assertEqual(approval.valid(self.cwd, job), (False, ["no approval"]))
        self._record(job, answer="No, wait")
        self.assertEqual(approval.valid(self.cwd, job), (False, ["no approval"]))
        self._record(job, answer="anything", channel="ExitPlanMode")
        self.assertEqual(approval.valid(self.cwd, job), (True, []))

    def test_contract_approval_covers_contract_bytes(self):
        contract = Path(self.cwd) / "contract.md"
        contract.write_text("TASK: x\n", encoding="utf-8")
        rec = approval.record(self.cwd, None, scope="contract", shown="s", question="q", options=["Approve"],
                              answer="approve", channel="AskUserQuestion", session_id="s1", contract=contract)
        self.assertTrue(rec["body"]["approved"])
        self.assertEqual(len(rec["body"]["contract_sha256"]), 64)
        self.assertEqual(approval.valid(self.cwd, None, "contract"), (True, []))
        contract.write_text("TASK: y\n", encoding="utf-8")
        self.assertEqual(approval.valid(self.cwd, None, "contract"), (False, ["contract"]))


if __name__ == "__main__":
    unittest.main()
