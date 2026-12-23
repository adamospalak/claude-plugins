from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
CLI = str(PLUGIN / "scripts" / "progress")
sys.path.insert(0, str(PLUGIN / "scripts"))
import render as render_mod  # noqa: E402


def sample(**over):
    d = {
        "project": "Plugin build", "due": "Jan 9", "finished_when": "both plugins pass the clean room",
        "categories": [{"name": "Build", "count": {"done": 5, "total": 10, "unit": "steps"}, "stages": [
            {"name": "A  Core", "done": 100},
            {"name": "B  Cleanup", "done": 0, "open_agent_steps": 2, "open_your_steps": 0}]}],
        "outstanding": [{"item": "Approve the plan", "owner": "you"}],
        "source": "counted from plan.md, 5 of 10 checkpoints",
    }
    d.update(over)
    return d


def stage(name="S", done=50, agent=0, you=0):
    return {"name": name, "done": done, "open_agent_steps": agent, "open_your_steps": you}


def one(agent=0, you=0):
    return {"project": "P", "finished_when": "x", "outstanding": [],
            "categories": [{"name": "C", "stages": [stage("S", 50, agent, you)]}]}


class Render(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name

    def run_cli(self, data, **env):
        e = {k: v for k, v in os.environ.items()
             if not k.startswith("PROGRESS_") and k != "CLAUDE_PLUGIN_DATA"}
        e["HOME"] = self.home
        e.update(env)
        return subprocess.run([sys.executable, CLI, "render"], input=json.dumps(data),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, env=e)

    def test_every_bar_starts_in_one_column(self):
        r = self.run_cli(sample())
        self.assertEqual(r.returncode, 0, r.stderr)
        cols = {l.index("\u2588") if "\u2588" in l else l.index("\u2591")
                for l in r.stdout.splitlines() if "\u2591" in l or "\u2588" in l}
        self.assertEqual(cols, {22})

    def test_label_over_21_chars_exits_2(self):
        d = sample()
        d["categories"][0]["name"] = "x" * 22
        r = self.run_cli(d)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(r.stdout, "")
        d["categories"][0]["name"] = "x" * 21
        self.assertEqual(self.run_cli(d).returncode, 0)

    def test_stage_label_counts_its_indent(self):
        d = sample()
        d["categories"][0]["stages"][0]["name"] = "y" * 20
        self.assertEqual(self.run_cli(d).returncode, 2)

    def test_two_agent_steps_is_point_two_hours(self):
        r = self.run_cli(one(agent=2))
        self.assertIn("~0.2 h left", r.stdout)

    def test_two_of_your_steps_is_point_three_hours(self):
        r = self.run_cli(one(you=2))
        self.assertIn("~0.3 h left", r.stdout)

    def test_rates_come_from_env(self):
        r = self.run_cli(one(agent=2), PROGRESS_HOURS_AGENT="0.5")
        self.assertIn("~1 h left", r.stdout)
        r = self.run_cli(one(you=2), PROGRESS_HOURS_YOU="1")
        self.assertIn("~2 h left", r.stdout)

    def test_bad_rate_exits_2(self):
        r = self.run_cli(one(agent=1), PROGRESS_HOURS_AGENT="fast")
        self.assertEqual(r.returncode, 2)

    def test_count_shows_as_n_of_m_steps(self):
        r = self.run_cli(sample())
        line = [l for l in r.stdout.splitlines() if l.startswith("Build")][0]
        self.assertTrue(line.endswith("5 of 10 steps"), line)

    def test_source_line_is_last(self):
        r = self.run_cli(sample())
        last = r.stdout.rstrip("\n").splitlines()[-1]
        self.assertEqual(last, "Source: counted from plan.md, 5 of 10 checkpoints")

    def test_waiting_on_you_uses_your_steps(self):
        r = self.run_cli(one(you=2))
        self.assertIn("Waiting on you: 2 steps", r.stdout)

    def test_old_field_name_is_not_read(self):
        d = one()
        d["categories"][0]["stages"][0]["open_adam_steps"] = 4
        r = self.run_cli(d)
        self.assertNotIn("Waiting on", r.stdout)

    def test_log_goes_to_plugin_data(self):
        data = os.path.join(self.home, "pd")
        r = self.run_cli(sample(), CLAUDE_PLUGIN_DATA=data)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = Path(data, "progress.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(json.loads(lines[0])["project"], "Plugin build")

    def test_log_falls_back_to_home_folder(self):
        r = self.run_cli(sample())
        self.assertEqual(r.returncode, 0, r.stderr)
        p = Path(self.home, ".local", "share", "agent-progress", "progress.jsonl")
        self.assertTrue(p.is_file())

    def test_bad_input_exits_2(self):
        r = subprocess.run([sys.executable, CLI, "render"], input="not json",
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 2)

    def test_bad_owner_exits_2(self):
        d = sample(outstanding=[{"item": "x", "owner": "someone"}])
        self.assertEqual(self.run_cli(d).returncode, 2)


class CountAgreesWithBar(unittest.TestCase):
    """A percent beside a count must be that count's percent (DESIGN 10: counts beside percents)."""

    def _doc(self, cat_count=None, stage=None):
        st = stage or {"name": "A  Core", "done": 100, "open_agent_steps": 0, "open_your_steps": 0}
        cat = {"name": "Build", "stages": [st, {"name": "B  Cleanup", "done": 0, "open_agent_steps": 5, "open_your_steps": 0}]}
        if cat_count:
            cat["count"] = cat_count
        return {"project": "p", "finished_when": "x", "categories": [cat]}

    def test_category_bar_follows_its_count(self):
        text, _ = render_mod.render(self._doc({"done": 5, "total": 10, "unit": "steps"}), env={})
        build = [ln for ln in text.splitlines() if ln.startswith("Build")][0]
        self.assertIn(" 50%", build)
        self.assertIn("5 of 10 steps", build)

    def test_stage_done_disagreeing_with_count_is_refused(self):
        st = {"name": "A  Core", "done": 90, "count": {"done": 1, "total": 4}, "open_agent_steps": 3, "open_your_steps": 0}
        with self.assertRaises(render_mod.BadInput):
            render_mod.render(self._doc(stage=st), env={})

    def test_stage_without_done_takes_it_from_count(self):
        st = {"name": "A  Core", "count": {"done": 1, "total": 4}, "open_agent_steps": 3, "open_your_steps": 0}
        text, _ = render_mod.render(self._doc(stage=st), env={})
        core = [ln for ln in text.splitlines() if ln.startswith("  A  Core")][0]
        self.assertIn(" 25%", core)


if __name__ == "__main__":
    unittest.main()
