"""Launch grouping tests. Rows are built by hand; no log text or real ids."""
from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.launches import Launch, group_launches  # noqa: E402
from lib.rows import UsageRow  # noqa: E402

T0 = datetime(2026, 1, 1, 12, 0, 0)


def row(agent, start_s, end_s, turn="t1", session="s1", kind=None, models=None):
    return UsageRow(
        session_id=session, agent_id=agent, project_dir="/p",
        start=T0 + timedelta(seconds=start_s), end=T0 + timedelta(seconds=end_s),
        wall_s=float(end_s - start_s), models=list(models or []),
        turn_id=turn, kind=kind,
    )


class LaunchTests(unittest.TestCase):
    def test_same_turn_one_launch(self):
        rows = [row("a1", 0, 10), row("a2", 1, 11), row("a3", 2, 12)]
        out = group_launches(rows)
        self.assertEqual(len(out), 1)
        self.assertIsInstance(out[0], Launch)
        self.assertEqual(out[0].width, 3)
        self.assertEqual(out[0].wall_s, 12.0)
        self.assertEqual(len(out[0].agents), 3)

    def test_two_turns_two_launches(self):
        rows = [row("a1", 0, 5, turn="t1"), row("a2", 20, 30, turn="t2")]
        out = group_launches(rows)
        self.assertEqual([l.turn_id for l in out], ["t1", "t2"])

    def test_missing_parent_log(self):
        rows = [row("a1", 0, 5, turn=None), row("a2", 1, 6, turn=None)]
        out = group_launches(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].turn_id, "unknown")
        self.assertEqual(len(out[0].agents), 2)

    def test_sequential_agents_width_1(self):
        rows = [row("a1", 0, 5), row("a2", 5, 10), row("a3", 12, 15)]
        out = group_launches(rows)
        self.assertEqual(out[0].width, 1)
        self.assertEqual(out[0].wall_s, 15.0)

    def test_main_rows_ignored(self):
        rows = [row(None, 0, 100), row("a1", 10, 20)]
        out = group_launches(rows)
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0].agents), 1)
        self.assertEqual(group_launches([row(None, 0, 1)]), [])

    def test_same_turn_in_two_sessions_is_two_launches(self):
        rows = [row("a1", 0, 5, session="s1"), row("a2", 1, 6, session="s2")]
        self.assertEqual(len(group_launches(rows)), 2)

    def test_kind_and_model_most_common_ties_first_seen(self):
        rows = [row("a1", 0, 5, kind="x", models=["m1", "m2"]),
                row("a2", 1, 6, kind="y", models=["m2"]),
                row("a3", 2, 7, kind=None, models=[]),
                row("a4", 3, 8, kind="y", models=["m2"])]
        l = group_launches(rows)[0]
        self.assertEqual(l.kind, "y")
        self.assertEqual(l.model, "m2")
        tie = group_launches([row("a1", 0, 5, kind="x", models=["m1"]),
                              row("a2", 1, 6, kind="y", models=["m2"])])[0]
        self.assertEqual((tie.kind, tie.model), ("x", "m1"))
        none = group_launches([row("a1", 0, 5)])[0]
        self.assertEqual((none.kind, none.model), (None, None))

    def test_sorted_by_earliest_start(self):
        rows = [row("a1", 50, 60, turn="late"), row("a2", 0, 5, turn="early")]
        self.assertEqual([l.turn_id for l in group_launches(rows)], ["early", "late"])


if __name__ == "__main__":
    unittest.main()
