from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
import count  # noqa: E402

CLI = str(PLUGIN / "scripts" / "progress")

PLAN = """# Plan

## Tasks

### T-1: one
- Create: `a.py`

### T-2: two
- Create: `b.py`

### T-3: three
- Create: `c.py`

## Checkpoints

### C-1: first
- Tasks: T-1
- Check: `true`

### C-2: second
- Tasks: T-2, T-3
- Check: `true`

### C-3: third
- Tasks: T-4

## Progress

plan: job
C-1 done, check ok, commit 0000001
open: C-2 needs a retry
"""


class PlanCount(unittest.TestCase):
    def test_done_line_counts_and_open_line_does_not(self):
        c = count.count(PLAN)
        self.assertEqual((c.source, c.unit, c.done, c.total), ("plan.md", "checkpoints", 1, 3))

    def test_c2_done_with_check_ok_counts(self):
        c = count.count(PLAN + "C-2 done, check ok\n")
        self.assertEqual(c.done, 2)

    def test_mention_of_checkpoint_is_not_proof(self):
        c = count.count(PLAN + "- see C-3 done soon\n")
        self.assertEqual(c.done, 1)

    def test_open_tasks_are_those_in_checkpoints_not_done(self):
        c = count.count(PLAN)
        self.assertEqual(c.open_tasks, 3)
        c = count.count(PLAN + "C-2 done, check ok\n")
        self.assertEqual(c.open_tasks, 1)


BOXES = """# Top

## Build
- [x] one
- [X] two
- [ ] three
  - [x] nested done
  - [ ] nested open
- ~~[ ] never mind~~
- [ ] ~~struck item~~

```
- [ ] in a code block
- [x] also in a code block
```

## Ship
- [ ] publish
- [x] ~~struck but ticked~~
"""


class BoxCount(unittest.TestCase):
    def test_totals_and_unit(self):
        c = count.count(BOXES)
        self.assertEqual((c.source, c.unit), ("checkboxes", "steps"))
        self.assertEqual((c.done, c.total), (3, 6))

    def test_dropped_are_not_done(self):
        c = count.count(BOXES)
        self.assertEqual(c.dropped, 2)

    def test_grouped_by_heading(self):
        c = count.count(BOXES)
        got = {g[0]: (g[1], g[2]) for g in c.groups}
        self.assertEqual(got, {"Build": (3, 5), "Ship": (0, 1)})

    def test_code_block_boxes_ignored(self):
        c = count.count("## A\n```\n- [ ] x\n```\n- [x] real\n")
        self.assertEqual((c.done, c.total), (1, 1))

    def test_no_steps_raises(self):
        for text in ("", "just prose\n", "## A\n```\n- [ ] x\n```\n", "- ~~[ ] gone~~\n"):
            with self.assertRaises(count.NoSteps):
                count.count(text)


class CountCli(unittest.TestCase):
    def run_cli(self, text, *extra):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "f.md"
            p.write_text(text, encoding="utf-8")
            return subprocess.run([sys.executable, CLI, "count", str(p)] + list(extra),
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  universal_newlines=True)

    def test_no_steps_exits_2_and_never_prints_percent(self):
        r = self.run_cli("nothing to count here\n")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("%", r.stdout + r.stderr)
        self.assertEqual(r.stdout, "")

    def test_json_output(self):
        r = self.run_cli(BOXES, "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        d = json.loads(r.stdout)
        self.assertEqual((d["done"], d["total"], d["dropped"]), (3, 6, 2))

    def test_text_output_shows_counts(self):
        r = self.run_cli(PLAN)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("1 of 3 checkpoints", r.stdout)

    def test_missing_file_exits_2(self):
        r = subprocess.run([sys.executable, CLI, "count", "/nonexistent/x.md"],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(r.returncode, 2)



class NumberedBoxes(unittest.TestCase):
    def test_numbered_list_boxes_count(self):
        # Review RV2 finding 4: `1. [ ]` boxes were not counted.
        import count as count_mod
        c = count_mod.count("# P\n\n## A\n- [x] one\n1. [ ] ordered step\n2) [X] another\n- [ ] three\n")
        self.assertEqual((c.done, c.total), (2, 4))

if __name__ == "__main__":
    unittest.main()
