"""Review RV1 findings 4 to 9: each test plays the reviewer's scenario.

4 a forged ask file, 5 an edited report naming an unwatched repo or a folder outside the logs,
6 the saved report changed after the answer, 7 a settings file stretching the pick lifetime,
8 an --except key that matches nothing, 9 answers placed only in the tool input.
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_picks import NOW, RID, SID, event, load_cli, offer, sample_report  # noqa: E402
from agent_health import actions, picks, report  # noqa: E402
from agent_health.checks import logs  # noqa: E402
from agent_health.model import Finding  # noqa: E402
from fakes import FakeSys  # noqa: E402

ARCHIVE_Q = "Which should I archive?"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": self.tmp.name, "CLAUDE_CODE_SESSION_ID": SID})
        p.start()
        self.addCleanup(p.stop)
        report.save(sample_report())
        self.fake = FakeSys()
        self.fake.now_value = NOW + timedelta(minutes=5)
        self.cli = load_cli()
        self.seen = []

    def questions(self):
        return picks.ask(report.load(RID), SID, NOW)["questions"]

    def clean(self, *args, cfg=None):
        def fake_do(machine, c, f):
            self.seen.append(f.key)
            return actions.Result(f.key, True, "done", "")

        with mock.patch.object(actions, "do", fake_do), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return self.cli.main(["clean", "--report", RID] + list(args), machine=self.fake,
                                 cfg=cfg if cfg is not None else {})


class F9AnswersFromToolResponse(Base):
    def test_answers_only_in_tool_input_write_no_pick(self):
        ev = event({ARCHIVE_Q: "Merged branches (1)"}, self.questions(), where="tool_input")
        self.assertIsNone(picks.record(ev, now=NOW))
        self.assertIsNone(picks.load(SID))


class F4ForgedAsk(Base):
    def test_forged_ask_file_questions_write_no_pick(self):
        q = [{"question": "Shall I leave everything as it is?", "header": "Keep", "multiSelect": True,
              "options": [{"label": "Leave it all", "description": "Touch nothing"},
                          {"label": "None", "description": "-"}]}]
        picks._write_json(picks.asks_dir(), SID, {"session": SID, "report": RID, "at": NOW.isoformat(), "questions": q,
                                                  "labels": {q[0]["question"]: {"Leave it all": "branches"}}})
        ev = event({q[0]["question"]: "Leave it all"}, q)
        self.assertIsNone(picks.record(ev, now=NOW))
        self.assertIsNone(picks.load(SID))
        self.assertEqual(self.clean("--groups", "branches"), 4)
        self.assertEqual(self.seen, [])

    def test_forged_label_map_is_ignored(self):
        q = self.questions()
        asked = json.loads((picks.asks_dir() / (SID + ".json")).read_text())
        asked["labels"]["Which should I stop?"]["Old servers (1)"] = "branches"
        picks._write_json(picks.asks_dir(), SID, asked)
        picks.record(event({"Which should I stop?": "Old servers (1)"}, q), now=NOW)
        self.assertEqual(picks.load(SID)["groups"], ["orphans"])

    def test_same_shape_but_other_wording_writes_no_pick(self):
        q = self.questions()
        q[0]["options"][0]["description"] = "Keep them all"
        self.assertIsNone(picks.record(event({"Which should I stop?": "Quiet sessions (2)"}, q), now=NOW))


class F6ReportHash(Base):
    def test_pick_holds_the_report_hash(self):
        picks.record(event({ARCHIVE_Q: "Merged branches (1)"}, self.questions()), now=NOW)
        self.assertEqual(picks.load(SID)["report_sha256"], picks.report_sha(RID))

    def test_report_rewritten_after_the_pick_exits_4(self):
        picks.record(event({ARCHIVE_Q: "Merged branches (1)"}, self.questions()), now=NOW)
        later = report.Report(RID, NOW.isoformat(), [offer("branches", "unseen", repo="/home/u/work/r")])
        report.save(later)  # a later report under the picked id
        self.assertEqual(self.clean("--groups", "branches"), 4)
        self.assertEqual(self.seen, [])


class F7FixedLifetime(Base):
    def test_minutes_pick_setting_does_not_stretch_a_31_minute_pick(self):
        picks.record(event({ARCHIVE_Q: "Merged branches (1)"}, self.questions()), now=NOW)
        self.fake.now_value = NOW + timedelta(minutes=31)
        self.assertEqual(self.clean("--groups", "branches", cfg={"minutes_pick": 999999}), 4)
        self.assertEqual(self.seen, [])


class F8ExceptMustMatch(Base):
    def test_except_key_matching_nothing_exits_2_and_does_nothing(self):
        picks.record(event({ARCHIVE_Q: "Merged branches (1)"}, self.questions()), now=NOW)
        self.assertEqual(self.clean("--groups", "branches", "--except", "branches:b2"), 2)
        self.assertEqual(self.seen, [])

    def test_except_key_matching_an_offer_still_narrows(self):
        picks.record(event({ARCHIVE_Q: "Merged branches (1)"}, self.questions()), now=NOW)
        self.assertEqual(self.clean("--groups", "branches", "--except", "branches:b1"), 0)
        self.assertEqual(self.seen, [])


class F5OnlyWatchedAndLogs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": os.path.join(self.tmp.name, "home")})
        p.start()
        self.addCleanup(p.stop)
        self.archive = os.path.join(self.tmp.name, "archive")
        os.makedirs(self.archive)
        self.sys = FakeSys()
        self.sys.now_value = NOW
        self.cfg = {"watch": [os.path.join(self.tmp.name, "watched")], "archive": self.archive, "lock_wait_s": 1,
                    "claude_dir": os.path.join(self.tmp.name, "claude"), "days_old": 14}

    def test_branch_in_an_unwatched_repo_is_skipped(self):
        other = os.path.join(self.tmp.name, "NOT-watched")
        f = Finding("branches", "branches:%s:keepme" % other, "offer", "keepme", path=other,
                    item={"repo": other, "name": "keepme", "sha": "a" * 40})
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertTrue(r.why.startswith("the repo is not inside a watched folder"), r.why)
        self.assertEqual(self.sys.git_calls, [])

    def test_worktree_in_an_unwatched_repo_is_skipped(self):
        other = os.path.join(self.tmp.name, "NOT-watched")
        f = Finding("worktrees", "worktrees:%s/w" % other, "offer", "w", path=other + "/w",
                    item={"repo": other, "path": other + "/w"})
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertTrue(r.why.startswith("the repo is not inside a watched folder"), r.why)
        self.assertEqual(self.sys.git_calls, [])

    def test_log_item_outside_the_session_logs_folder_is_skipped(self):
        name = "-private-tmp-x"
        src = os.path.join(self.tmp.name, "elsewhere", name)
        os.makedirs(src)
        Path(src, "a.jsonl").write_text("x\n")
        self.sys.log_dirs = [{"name": name, "path": src, "bytes": 2, "newest": NOW - timedelta(days=20)}]
        f = [x for x in logs.run(self.sys, self.cfg, None) if x.kind == "offer"][0]
        r = actions.do(self.sys, self.cfg, f)
        self.assertFalse(r.done)
        self.assertIn("session logs", r.why)
        self.assertTrue(os.path.isdir(src))


if __name__ == "__main__":
    unittest.main()
