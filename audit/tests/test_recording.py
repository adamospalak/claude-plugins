from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(PLUGIN / "vendor"))

from lib import config, prices, recording  # noqa: E402
from lib.rows import UsageRow  # noqa: E402
from orch import records  # noqa: E402

T0 = datetime(2026, 12, 1, 10, 0, 0, tzinfo=timezone.utc)


def git(cwd: Path, *args: str) -> None:
    # no background maintenance: its lock file comes and goes while a test compares folder listings
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "maintenance.auto=false", *args], check=True, capture_output=True)


def make_repo(base: Path, name: str) -> Path:
    repo = base / name
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "first")
    return repo.resolve()


def row(project_dir, sid="s1", agent=None, start=T0, finished=True, **kw) -> UsageRow:
    base = dict(
        session_id=sid, agent_id=agent, project_dir=str(project_dir), start=start,
        end=start + timedelta(seconds=90), wall_s=90.0, models=["claude-opus-5-5"],
        tokens={"input": 100, "output": 50, "output_est": 50, "cache_read": 1000,
                "cache_write_5m": 10, "cache_write_1h": 5},
        tool_calls=4, tool_errors=1, repeated_reads=2, agent_type="builder",
        description="SECRET DESCRIPTION", finished=finished, cc_version="2.1.0")
    base.update(kw)
    return UsageRow(**base)


def snapshot(folder: Path) -> list:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


class RecordingTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.addCleanup(self._tmp.cleanup)
        self.data = self.tmp / "data"
        self.data.mkdir()
        self._old = os.environ.get("CLAUDE_PLUGIN_DATA")
        os.environ["CLAUDE_PLUGIN_DATA"] = str(self.data)
        self.addCleanup(self._restore)
        self.repo = make_repo(self.tmp, "mine")
        self.other = make_repo(self.tmp, "other")

    def _restore(self):
        if self._old is None:
            os.environ.pop("CLAUDE_PLUGIN_DATA", None)
        else:
            os.environ["CLAUDE_PLUGIN_DATA"] = self._old

    def mine(self):
        return records.read_records(recording.RTYPE, str(self.repo))

    def test_rerun_writes_nothing_new(self):
        rows = [row(self.repo), row(self.repo, agent="a1")]
        self.assertEqual(recording.record_rows(rows, self.repo, False), 2)
        self.assertEqual(recording.record_rows(rows, self.repo, False), 0)
        self.assertEqual(len(self.mine()), 2)

    def test_unfinished_skipped(self):
        self.assertEqual(recording.record_rows([row(self.repo, finished=False)], self.repo, False), 0)
        self.assertEqual(self.mine(), [])

    def test_resumed_session_new_record(self):
        first = row(self.repo)
        later = row(self.repo, start=T0 + timedelta(hours=2))
        self.assertEqual(recording.record_rows([first], self.repo, False), 1)
        self.assertEqual(recording.record_rows([first, later], self.repo, False), 1)
        self.assertEqual(len(self.mine()), 2)

    def test_resumed_stretch_recorded(self):
        from datetime import timezone as tz
        from lib.reader import read_session
        log = self.tmp / "s.jsonl"
        def rec(ts, mid):
            return json.dumps({"type": "assistant", "sessionId": "sR", "timestamp": ts,
                               "cwd": str(self.repo), "version": "1",
                               "message": {"id": mid, "model": "claude-opus-5-5", "content": [],
                                           "usage": {"input_tokens": 1, "output_tokens": 1}}})
        log.write_text(rec("2026-12-04T08:00:00Z", "m1") + "\n" + rec("2026-12-04T11:00:00Z", "m2") + "\n")
        rows = read_session(log, datetime(2026, 12, 4, 20, tzinfo=tz.utc))
        self.assertEqual(len(rows), 2)
        self.assertEqual(recording.record_rows(rows, self.repo, False), 2)
        self.assertEqual(recording.record_rows(rows, self.repo, False), 0)
        self.assertEqual(len(self.mine()), 2)

    def test_other_project_goes_to_plugin_data_restricted(self):
        r = row(self.other, sid="s9")
        self.assertEqual(recording.record_rows([r], self.repo, True), 1)
        dest = self.data / hashlib.sha256(str(self.other).encode()).hexdigest()[:16]
        found = records.read_records(recording.RTYPE, str(self.repo), root=dest)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["sensitivity"], "restricted")
        self.assertEqual(found[0]["body"]["project"], "other")
        self.assertEqual(self.mine(), [])
        self.assertFalse((dest / "outbox").exists())

    def test_other_project_skipped_without_all_projects(self):
        self.assertEqual(recording.record_rows([row(self.other)], self.repo, False), 0)
        self.assertEqual(snapshot(self.data), [])

    def test_never_writes_into_other_project(self):
        before = snapshot(self.other)
        recording.record_rows([row(self.other), row(self.repo)], self.repo, True)
        recording.record_rows([row(self.other), row(self.repo)], self.repo, True)
        self.assertEqual(snapshot(self.other), before)
        self.assertFalse((self.other / ".records").exists())

    def test_worktree_rows_land_in_main_root(self):
        wt = self.tmp / "wt"
        git(self.repo, "worktree", "add", "-q", str(wt), "-b", "side")
        self.assertEqual(recording.record_rows([row(wt.resolve())], wt, False), 1)
        self.assertEqual(len(self.mine()), 1)
        self.assertFalse((wt / ".records").exists())

    def test_header_matches_schema(self):
        schema = json.loads((PLUGIN / "schemas" / "record-header.v1.json").read_text())
        recording.record_rows([row(self.repo, receipt_id="r-1", verdict_id="v-1")], self.repo, False)
        rec = self.mine()[0]
        for key in schema["required"]:
            self.assertIn(key, rec)
        for key, spec in schema["properties"].items():
            if spec.get("type") == "string":
                self.assertIsInstance(rec[key], str, key)
        self.assertEqual(rec["type"], "audit_result")
        self.assertEqual(rec["header_version"], 1)
        self.assertEqual(rec["body_version"], 1)
        self.assertEqual(rec["producer"], "audit/" + json.loads(
            (PLUGIN / ".claude-plugin" / "plugin.json").read_text())["version"])
        self.assertEqual(rec["session_id"], "s1")
        self.assertEqual(rec["links"], ["r-1", "v-1"])
        self.assertIn(rec["sensitivity"], ("normal", "private", "restricted"))

    def test_body_numbers(self):
        recording.record_rows([row(self.repo, harness_cost_usd=1.5, kind="build", outcome="accept")],
                              self.repo, False)
        b = self.mine()[0]["body"]
        self.assertEqual(b["measured"], "usage-row")
        self.assertEqual(b["key"], ["s1", None, T0.isoformat()])
        self.assertEqual(b["project"], "mine")
        self.assertEqual(b["wall_s"], 90.0)
        self.assertEqual(set(b["tokens"]), set(("input", "output", "output_est", "cache_read",
                                                "cache_write_5m", "cache_write_1h")))
        self.assertEqual(b["harness_cost_usd"], 1.5)
        self.assertEqual(b["dollars_equiv"], prices.dollars("claude-opus-5-5", row(self.repo).tokens))
        self.assertIn("from logs, may run low", b["basis"]["tokens"])
        self.assertIn(prices.CHECKED, b["basis"]["dollars"])
        self.assertIn("subagents", b["basis"]["harness_cost"])

    def test_no_description_in_body(self):
        recording.record_rows([row(self.repo)], self.repo, False)
        rec = self.mine()[0]
        self.assertNotIn("description", rec["body"])
        self.assertNotIn("SECRET DESCRIPTION", json.dumps(rec))
        self.assertNotIn(str(self.repo), json.dumps(rec["body"]))

    def test_vendored_matches_orchestration(self):
        src = PLUGIN.parent / "orchestration" / "lib" / "orch"
        if not src.is_dir():
            self.skipTest("orchestration folder not present")
        for name in ("records.py", "config.py"):
            self.assertEqual((PLUGIN / "vendor" / "orch" / name).read_bytes(),
                             (src / name).read_bytes(), name)


class RecordCompareSideTest(unittest.TestCase):
    setUp = RecordingTest.setUp
    _restore = RecordingTest._restore
    mine = RecordingTest.mine

    def side(self, **kw):
        base = dict(side="a", cases=2, runs=4, passes=3, pass_rate=0.75, pass_k=0, tokens_per_pass=120.0,
                    seconds_per_pass=3.5, harness_cost_usd=0.04, judge_not_calibrated=True)
        base.update(kw)
        return base

    def test_compare_side_in_repo(self):
        recording.record_compare_side("a", "/x/a.json", self.side(), self.repo)
        found = [r for r in self.mine() if r["body"]["measured"] == "compare-side"]
        self.assertEqual(len(found), 1)
        b = found[0]["body"]
        self.assertEqual((b["side"], b["cases"], b["runs"], b["passes"]), ("a", 2, 4, 3))
        self.assertEqual(b["results_path"], "/x/a.json")
        self.assertTrue(b["judge_not_calibrated"])

    def test_compare_side_outside_git_restricted(self):
        plain = self.tmp / "plain"
        plain.mkdir()
        recording.record_compare_side("b", "/x/b.json", self.side(side="b"), plain)
        dest = self.data / hashlib.sha256(str(plain).encode()).hexdigest()[:16]
        found = records.read_records(recording.RTYPE, str(plain), root=dest)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["sensitivity"], "restricted")


if __name__ == "__main__":
    unittest.main()
