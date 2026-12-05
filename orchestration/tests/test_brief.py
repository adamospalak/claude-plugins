import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from orch import brief, jobs  # noqa: E402


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp

PLAN = (
    "# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Decisions\n\nUse A.\n\n"
    "## Tasks\n\n### T-1: Add greeting\n- Create: `a.py` `b.py`\n- Modify: `c.py:10-20`\n"
    "- Test: `test_a.py`\n- Read first: `c.py`\n- Proof: `python3 -m unittest`\n\n## Run rules\n\n"
    "- Budget: 30 tool calls\n\n## Approval\n\n## Progress\n\nplan: x\n")


class BriefTest(unittest.TestCase):
    def test_brief_has_all_fields_and_kind(self):
        tmp = make_repo()
        self.addCleanup(tmp.cleanup)
        job = jobs.new_job(tmp.name, "demo", "words")
        (job / "plan.md").write_text(PLAN, encoding="utf-8")
        path = brief.write_brief(job, "T-1", model="sonnet", calls=30, kind="build")
        self.assertEqual(path, job / "briefs" / "T-1.md")
        lines = path.read_text(encoding="utf-8").split("\n")
        self.assertEqual(lines[0], "Brief: %s/T-1" % job.name)
        b = brief.parse_brief(path)
        for f in ("TASK", "KIND", "FILES", "READ FIRST", "INTERFACES", "DONE-WHEN", "MUST NOT ASSUME",
                  "BOUNDS", "GIT", "BUDGET", "REPORT", "ESCALATE"):
            self.assertIn(f, b)
        self.assertEqual(b["KIND"], "build")
        self.assertEqual(b["FILES"], ["a.py", "b.py", "c.py", "test_a.py"])
        self.assertIn("python3 -m unittest", b["DONE-WHEN"])
        self.assertIn("AC-1", b["DONE-WHEN"])
        self.assertIn("forbidden", b["GIT"])
        self.assertIn("30", b["BUDGET"])
        with self.assertRaises(ValueError):
            brief.write_brief(job, "T-1", model="sonnet", calls=30, kind="bogus")


if __name__ == "__main__":
    unittest.main()
