from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib.link import link_rows  # noqa: E402
from lib.rows import UsageRow  # noqa: E402

RECORDS = Path(__file__).resolve().parent / "fixtures" / "records"
T = datetime(2026, 1, 1, tzinfo=timezone.utc)


def row(session="sess-a", agent="ag1", **kw):
    return UsageRow(session_id=session, agent_id=agent, project_dir="p", start=T, end=T, wall_s=0.0, **kw)


class LinkTest(unittest.TestCase):
    def test_kind_from_receipt(self):
        r = link_rows([row(description="Review the plan")], RECORDS)[0]
        self.assertEqual((r.kind, r.receipt_id), ("build", "rcpt-1"))

    def test_outcome_from_verdict(self):
        r = link_rows([row()], RECORDS)[0]
        self.assertEqual((r.outcome, r.verdict_id), ("accept", "vrd-2"))

    def test_main_row_matches_receipt_without_agent_id(self):
        r = link_rows([row(agent=None)], RECORDS)[0]
        self.assertEqual((r.kind, r.receipt_id, r.outcome), ("plan", "rcpt-2", None))

    def test_receipt_kind_outside_vocabulary_falls_back(self):
        r = link_rows([row(agent="ag3", description="Verifying output")], RECORDS)[0]
        self.assertEqual((r.kind, r.receipt_id), ("verify", "rcpt-3"))

    def test_fallback_kind_from_description(self):
        r = link_rows([row(agent="nomatch", description="Review the plan")], RECORDS)[0]
        self.assertEqual((r.kind, r.receipt_id, r.outcome), ("review", None, None))

    def test_description_word_forms(self):
        for text, want in [("the Reviewer", "review"), ("researching x", "research"), ("builder run", "build"),
                           ("planning it", "plan"), ("designing ui", "design"), ("verifying", "verify")]:
            r = link_rows([row(agent="x", description=text)], RECORDS)[0]
            self.assertEqual(r.kind, want, text)

    def test_description_whole_word_only(self):
        r = link_rows([row(agent="x", description="preview explanation", agent_type="scout")], RECORDS)[0]
        self.assertEqual(r.kind, "scout")

    def test_skill_fallback(self):
        r = link_rows([row(agent="x", description="do stuff", skills=["brainstorm", "other"], agent_type="t")], RECORDS)[0]
        self.assertEqual(r.kind, "brainstorm")

    def test_agent_type_fallback(self):
        r = link_rows([row(agent="x", agent_type="Explore")], RECORDS)[0]
        self.assertEqual(r.kind, "Explore")

    def test_main_row_kind_chat(self):
        r = link_rows([row(session="other", agent=None)], RECORDS)[0]
        self.assertEqual((r.kind, r.receipt_id, r.outcome), ("chat", None, None))

    def test_no_records_folder_ok(self):
        r = link_rows([row(description="Review the plan")], Path("/nonexistent-records-root"))[0]
        self.assertEqual((r.kind, r.outcome), ("review", None))

    def test_unreadable_record_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "receipt").mkdir()
            (Path(d) / "receipt" / "bad.json").write_text("{nope")
            (Path(d) / "receipt" / "list.json").write_text("[1]")
            r = link_rows([row(description="Plan it")], Path(d))[0]
        self.assertEqual((r.kind, r.receipt_id), ("plan", None))


if __name__ == "__main__":
    unittest.main()
