from __future__ import annotations

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from audit.lib.reader import LogFormatError, read_session  # noqa: E402

FX = Path(__file__).resolve().parent / "fixtures" / "sessions"
NOW = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)


def one(case, name):
    rows = read_session(FX / case / (name + ".jsonl"), NOW)
    return rows[0]


class ReaderTests(unittest.TestCase):
    def test_streamed_ids_counted_once(self):
        self.assertEqual(one("streamed", "s1").tokens["output"], 40)

    def test_output_complete_when_details_present(self):
        r = one("details", "s2")
        self.assertEqual(r.tokens["output_est"], r.tokens["output"])
        self.assertFalse(r.output_estimated)

    def test_output_estimated_for_old_records(self):
        r = one("old", "s3")
        self.assertGreaterEqual(r.tokens["output_est"], r.tokens["output"])
        self.assertEqual(r.tokens["output_est"], 200)
        self.assertTrue(r.output_estimated)

    def test_cache_writes_split_by_ttl(self):
        r = one("cache", "s4")
        self.assertEqual((r.tokens["cache_write_5m"], r.tokens["cache_write_1h"], r.tokens["cache_read"]), (200, 100, 11))

    def test_repeated_reads(self):
        r = one("reads", "s5")
        self.assertEqual(r.repeated_reads, 3)
        self.assertEqual((r.tool_calls, r.tool_errors), (6, 1))

    def test_partial_last_line_skipped(self):
        r = one("partial", "s6")
        self.assertFalse(r.finished)
        self.assertEqual(r.tokens["output"], 3)

    def test_renamed_field_raises(self):
        with self.assertRaises(LogFormatError) as cm:
            one("renamed", "s7")
        self.assertEqual(cm.exception.field, "usage")
        self.assertTrue(str(cm.exception.path).endswith("s7.jsonl"))

    def test_missing_output_tokens_raises(self):
        with self.assertRaises(LogFormatError) as cm:
            one("missingtok", "s15")
        self.assertEqual(cm.exception.field, "output_tokens")

    def test_bad_line_before_last_raises(self):
        with self.assertRaises(LogFormatError) as cm:
            one("badline", "s14")
        self.assertEqual(cm.exception.field, "json")

    def test_main_finished_after_2h_idle(self):
        p = FX / "idle" / "s8.jsonl"
        self.assertTrue(read_session(p, datetime(2026, 12, 4, 12, 1, tzinfo=timezone.utc))[0].finished)
        self.assertFalse(read_session(p, datetime(2026, 12, 4, 11, 59, tzinfo=timezone.utc))[0].finished)

    def test_subagent_finished_from_meta(self):
        rows = read_session(FX / "sub" / "s9.jsonl", NOW)
        self.assertEqual(len(rows), 2)
        sub = rows[1]
        self.assertTrue(sub.finished)
        self.assertEqual((sub.agent_id, sub.agent_type, sub.description), ("a1", "builder", "build thing"))
        self.assertEqual(sub.tokens["output"], 50)
        self.assertEqual(sub.wall_s, 20.0)

    def test_subagent_turn_id(self):
        sub = read_session(FX / "sub" / "s9.jsonl", NOW)[1]
        self.assertEqual(sub.parent_tool_use_id, "toolu_launch")
        self.assertEqual(sub.turn_id, "m2")
        self.assertIsNone(read_session(FX / "sub" / "s9.jsonl", NOW)[0].turn_id)

    def test_missing_parent_log_subagents_only(self):
        rows = read_session(FX / "orphan" / "s10.jsonl", NOW)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].agent_id, "b2")
        self.assertIsNone(rows[0].turn_id)
        self.assertFalse(rows[0].finished)
        self.assertEqual(rows[0].parent_tool_use_id, "toolu_gone")

    def test_harness_cost_from_cost_state(self):
        rows = read_session(FX / "cost" / "s11.jsonl", NOW)
        self.assertEqual(rows[0].harness_cost_usd, 1.25)
        self.assertIsNone(one("streamed", "s1").harness_cost_usd)

    def test_synthetic_record_skipped(self):
        r = one("synthetic", "s12")
        self.assertEqual(r.models, ["model-a"])
        self.assertEqual(r.tokens["output"], 3)

    def test_skills_in_order(self):
        self.assertEqual(one("skills", "s13").skills, ["alpha", "beta"])

    def test_no_text_in_row(self):
        for row in read_session(FX / "sub" / "s9.jsonl", NOW):
            for v in vars(row).values():
                for s in (v if isinstance(v, list) else [v]):
                    if isinstance(s, str):
                        self.assertNotIn("SECRETTEXT", s)

    def test_cc_version_and_project_dir(self):
        r = one("streamed", "s1")
        self.assertEqual((r.cc_version, r.project_dir, r.session_id), ("9.9.1", "/work/proj", "s1"))


if __name__ == "__main__":
    unittest.main()
