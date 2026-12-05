import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from orch import jobs  # noqa: E402


def _words():
    block = "line one, with  double  spaces\n\n\n  indented line\ttab\n"
    out = ""
    while len(out) < 5000:
        out += block
    return out[:5000]


class JobsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def _full_job(self):
        job = jobs.new_job(self.cwd, "demo", "my words\n\nsecond para")
        (job / "plan.md").write_text(
            "# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Decisions\n\nUse A.\n\n"
            "## Tasks\n\nT-1 do it\n\n## Checkpoints\n\nC-1\n\n## Proof\n\nAC-1: `true`\n\n"
            "## Run rules\n\nBudget: 30 calls\nStop: on red\n\n## Open questions\n\nnone\n\n"
            "## Approval\n\n\n\n## Progress\n\nplan: x\n\n## Deferred\n\nnone\n",
            encoding="utf-8",
        )
        return job

    def test_new_job_saves_words_verbatim(self):
        words = _words()
        self.assertEqual(len(words), 5000)
        job = jobs.new_job(self.cwd, "dump", words)
        self.assertTrue(job.is_dir())
        self.assertEqual(job.parent, Path(self.cwd) / "docs" / "jobs")
        raw = (job / "intake.md").read_bytes().decode("utf-8")
        self.assertIn(words, raw)
        self.assertEqual(jobs.words(job), words)
        self.assertEqual(list(jobs.sections(job / "intake.md")),
                         ["Size", "His words", "Intent", "Approaches", "His answers"])

    def test_find_and_list_jobs(self):
        a = jobs.new_job(self.cwd, "alpha", "x")
        self.assertEqual(jobs.find_job(self.cwd, a.name), a)
        self.assertEqual(jobs.find_job(self.cwd, "alpha"), a)
        self.assertEqual(jobs.list_jobs(self.cwd), [a])
        with self.assertRaises(FileNotFoundError):
            jobs.find_job(self.cwd, "nope")
        with self.assertRaises(FileExistsError):
            jobs.new_job(self.cwd, "alpha", "y")

    def test_latest_phase_follows_files(self):
        job = jobs.new_job(self.cwd, "p", "w")
        self.assertEqual(jobs.latest_phase(job), "intake")
        (job / "design.md").write_text("## Why\n\nx\n", encoding="utf-8")
        self.assertEqual(jobs.latest_phase(job), "design")
        (job / "plan.md").write_text("## Approval\n\n\n", encoding="utf-8")
        self.assertEqual(jobs.latest_phase(job), "plan")
        (job / "plan.md").write_text("## Approval\n\napproved 2026-01-01\n", encoding="utf-8")
        self.assertEqual(jobs.latest_phase(job), "build")
        (job / "closeout.md").write_text("## Built\n\nx\n", encoding="utf-8")
        self.assertEqual(jobs.latest_phase(job), "closeout")

    def test_append_progress_only_touches_progress(self):
        job = self._full_job()
        before = (job / "plan.md").read_text(encoding="utf-8")
        jobs.append_progress(job, "C-1 done, check ok, abc123")
        after = (job / "plan.md").read_text(encoding="utf-8")
        b, a = jobs.sections(job / "plan.md"), None
        self.assertIn("C-1 done, check ok, abc123", b["Progress"])
        self.assertTrue(b["Progress"].startswith("plan: x"))
        self.assertEqual(before.split("## Progress")[0], after.split("## Progress")[0])
        self.assertEqual(before.split("## Deferred")[1], after.split("## Deferred")[1])

    def test_hash_ignores_tasks_progress_deferred(self):
        job = self._full_job()
        h = jobs.covered_hash(job)
        p = (job / "plan.md").read_text(encoding="utf-8")
        p = p.replace("T-1 do it", "T-1 do it differently").replace("plan: x", "plan: y")
        p = p.replace("## Deferred\n\nnone", "## Deferred\n\nDW-1 later")
        (job / "plan.md").write_text(p, encoding="utf-8")
        self.assertEqual(jobs.covered_hash(job), h)
        self.assertEqual(jobs.changed_covered_sections(job, jobs.covered_parts(job)), [])

    def test_hash_changes_on_goal_decisions_runrules_words(self):
        for old, new, name in [
            ("AC-1: it works", "AC-1: it works fast", "Goal and done"),
            ("Use A.", "Use B.", "Decisions"),
            ("Budget: 30 calls", "Budget: 60 calls", "Run rules"),
            ("my words", "my other words", "His words"),
        ]:
            job = self._full_job() if name != "His words" else self._full_job()
            parts = jobs.covered_parts(job)
            h = jobs.covered_hash(job)
            target = job / ("intake.md" if name == "His words" else "plan.md")
            t = target.read_text(encoding="utf-8").replace(old, new)
            target.write_text(t, encoding="utf-8")
            self.assertNotEqual(jobs.covered_hash(job), h, name)
            self.assertEqual(jobs.changed_covered_sections(job, parts), [name])
            for p in job.iterdir():
                p.unlink()
            job.rmdir()

    def test_whitespace_only_edit_keeps_hash(self):
        job = self._full_job()
        h = jobs.covered_hash(job)
        p = (job / "plan.md").read_text(encoding="utf-8").replace("Use A.", "Use   A.\n\n")
        (job / "plan.md").write_text(p, encoding="utf-8")
        self.assertEqual(jobs.covered_hash(job), h)

    def test_new_job_writes_observe_since(self):
        cfg_path = Path(self.cwd) / ".claude" / "orchestration.json"
        self.assertFalse(cfg_path.exists())
        jobs.new_job(self.cwd, "demo", "words")
        import json
        self.assertTrue(json.loads(cfg_path.read_text())["observe_since"])


if __name__ == "__main__":
    unittest.main()
