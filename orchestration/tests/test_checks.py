import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "lib"))

from orch import checks  # noqa: E402

SAMPLE = HERE / "fixtures" / "jobs" / "2026-01-01-sample"
PHASES = ["intake", "design", "plan", "verify", "closeout"]


class ChecksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.job = self.root / "docs" / "jobs" / "2026-01-01-sample"
        shutil.copytree(str(SAMPLE), str(self.job))
        (self.root / "test_jobs.py").write_text("x = 1\n", encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _edit(self, name, old, new):
        f = self.job / name
        t = f.read_text(encoding="utf-8")
        self.assertIn(old, t)
        f.write_text(t.replace(old, new), encoding="utf-8")

    def _plan(self):
        return checks.check("plan", self.job)

    def test_sample_job_passes_all_five_phases(self):
        for phase in PHASES:
            self.assertEqual(checks.check(phase, SAMPLE), [], phase)

    def test_copied_sample_passes_in_a_repo(self):
        for phase in PHASES:
            self.assertEqual(checks.check(phase, self.job), [], phase)

    def test_plan_check_flags_placeholder(self):
        self._edit("plan.md", "Add the greeting.", "TBD")
        probs = self._plan()
        self.assertTrue(any("placeholder" in p and "TBD" in p for p in probs), probs)

    def test_plan_check_flags_shared_file_in_checkpoint(self):
        self._edit("plan.md", "- Create: `greeting_test.py`", "- Modify: `test_jobs.py`")
        self._edit("plan.md", "- Tasks: T-1\n", "- Tasks: T-1, T-2\n")
        probs = self._plan()
        self.assertTrue(any("test_jobs.py" in p and "T-1" in p and "T-2" in p for p in probs), probs)

    def test_plan_check_flags_criterion_without_proof(self):
        self._edit("plan.md", "- AC-2: `python3 -m unittest`", "- AC-2: it is checked")
        probs = self._plan()
        self.assertTrue(any("AC-2" in p for p in probs), probs)

    def test_plan_check_flags_missing_budget(self):
        self._edit("plan.md", "- Budget: 40 tool calls in total", "- Budget: as many as needed")
        probs = self._plan()
        self.assertTrue(any("budget" in p.lower() for p in probs), probs)

    def test_plan_check_flags_missing_stop_condition(self):
        self._edit("plan.md", "- Stop: two red checks in a row", "- Note: none")
        self.assertTrue(any("stop" in p.lower() for p in self._plan()))

    def test_plan_check_flags_missing_modify_path(self):
        self._edit("plan.md", "- Modify: `test_jobs.py`", "- Modify: `ghost.py`")
        self.assertTrue(any("ghost.py" in p for p in self._plan()))

    def test_plan_check_flags_open_blocking_question(self):
        self._edit("plan.md", "blocks-build: no | status: answered",
                   "blocks-build: yes | status: open")
        self.assertTrue(any("Q-1" in p for p in self._plan()))

    def test_plan_check_flags_task_without_proof_command(self):
        self._edit("plan.md", "- Proof: `python3 -m unittest greeting_test`", "- Proof: it works")
        self.assertTrue(any("T-1" in p for p in self._plan()))

    def test_intake_check_requires_size_value(self):
        self._edit("intake.md", "## Size\n\nsmall", "## Size\n\nhuge")
        probs = checks.check("intake", self.job)
        self.assertTrue(any("Size" in p for p in probs), probs)

    def test_intake_check_requires_pick(self):
        self._edit("intake.md", "Pick: A", "Maybe A")
        self.assertTrue(any("Pick" in p for p in checks.check("intake", self.job)))

    def test_design_check_flags_untagged_research(self):
        self._edit("design.md", "- FOUND: test_jobs.py holds one value (source: test_jobs.py:1, 2026-01-01)",
                   "- test_jobs.py holds one value")
        self.assertTrue(checks.check("design", self.job))

    def test_verify_check_flags_missing_criterion_row(self):
        self._edit("verify.md", "- AC-2: pass", "- AC-9: pass")
        self.assertTrue(any("AC-2" in p for p in checks.check("verify", self.job)))

    def test_closeout_check_flags_empty_section(self):
        self._edit("closeout.md", "Nothing else.", "")
        self.assertTrue(any("Left" in p for p in checks.check("closeout", self.job)))

    def test_unknown_phase_raises(self):
        with self.assertRaises(ValueError):
            checks.check("nope", self.job)


if __name__ == "__main__":
    unittest.main()
