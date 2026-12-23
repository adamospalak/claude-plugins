"""No pick, no cleanup: `health ask`, the recorded pick and `health clean`.

The hook input below is written by hand in the shape a PostToolUse event for AskUserQuestion has:
answers keyed by the question text, several labels joined by comma space, session_id at the top level.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import actions, picks, report  # noqa: E402
from agent_health.model import Finding  # noqa: E402
from fakes import FakeSys  # noqa: E402

NOW = datetime(2026, 3, 4, 10, 0, 0, tzinfo=timezone.utc)
SID = "sess-aaaa-1111"
OTHER_SID = "sess-bbbb-2222"
RID = "20260304T095500Z"


def load_cli():
    loader = importlib.machinery.SourceFileLoader("health_cli_picks", str(PLUGIN / "scripts" / "health"))
    spec = importlib.util.spec_from_loader("health_cli_picks", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def offer(check, name, **item):
    item.setdefault("name", name)
    return Finding(check, "%s:%s" % (check, name), "offer", name, path="/home/u/work/%s" % name, item=item)


def sample_report(rid=RID):
    return report.Report(rid, NOW.isoformat(), [
        offer("sessions", "s1", pid=101), offer("sessions", "s2", pid=102),
        offer("orphans", "o1", pid=201),
        offer("worktrees", "w1", repo="/home/u/work/r"), offer("worktrees", "w2", repo="/home/u/work/r"),
        offer("branches", "b1", repo="/home/u/work/r"),
        Finding("logs", "logs:info", "info", "Test logs total", item={"total_bytes": 10}),
        Finding("orphans", "orphans:kept", "not_offered", "kept one"),
    ])


def event(answers, questions, sid=SID, tool="AskUserQuestion", where="tool_response"):
    ev = {"session_id": sid, "cwd": "/home/u/work", "hook_event_name": "PostToolUse", "tool_name": tool,
          "tool_input": {"questions": questions}, "tool_response": {"questions": questions}, "tool_use_id": "toolu_test_1"}
    ev[where]["answers"] = answers
    return ev


class Home(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": self.tmp.name, "CLAUDE_CODE_SESSION_ID": SID})
        p.start()
        self.addCleanup(p.stop)
        report.save(sample_report())

    def asked(self, sid=SID, rid=RID):
        return picks.ask(report.load(rid), sid, NOW)

    def pick(self, answers, **kw):
        q = self.asked()["questions"]
        return picks.record(event(answers, q, **kw), now=NOW)


class AskTest(Home):
    def test_ask_builds_two_multiselect_questions_with_none(self):
        q = self.asked()["questions"]
        self.assertEqual([x["question"] for x in q], ["Which should I stop?", "Which should I archive?"])
        self.assertTrue(all(x["multiSelect"] for x in q))
        labels = [[o["label"] for o in x["options"]] for x in q]
        self.assertEqual(labels, [["Quiet sessions (2)", "Old servers (1)", "None"],
                                  ["Merged worktrees (2)", "Merged branches (1)", "None"]])
        self.assertFalse(any("," in lab for row in labels for lab in row))

    def test_ask_saves_the_ask_for_this_session(self):
        self.asked()
        saved = json.loads((Path(self.tmp.name) / "asks" / (SID + ".json")).read_text())
        self.assertEqual(saved["report"], RID)

    def test_ask_cli_prints_input_and_needs_a_session(self):
        cli = load_cli()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["ask", "--report", RID]), 0)
        self.assertEqual(json.loads(out.getvalue())["questions"][0]["question"], "Which should I stop?")
        with mock.patch.dict(os.environ, {}, clear=False):
            del os.environ["CLAUDE_CODE_SESSION_ID"]
            with redirect_stderr(io.StringIO()):
                self.assertEqual(cli.main(["ask", "--report", RID]), 4)

    def test_ask_cli_unknown_report_is_usage(self):
        with redirect_stderr(io.StringIO()):
            self.assertEqual(load_cli().main(["ask", "--report", "nope"]), 2)


class RecordTest(Home):
    def test_answer_records_groups(self):
        self.pick({"Which should I stop?": "Quiet sessions (2), Old servers (1)",
                   "Which should I archive?": "Merged branches (1)"})
        got = picks.load(SID)
        self.assertEqual(got["report"], RID)
        self.assertEqual(sorted(got["groups"]), ["branches", "orphans", "sessions"])

    def test_answers_read_from_tool_response(self):
        self.pick({"Which should I stop?": "Old servers (1)"}, where="tool_response")
        self.assertEqual(picks.load(SID)["groups"], ["orphans"])

    def test_none_picks_nothing(self):
        self.pick({"Which should I stop?": "None", "Which should I archive?": "None"})
        self.assertEqual(picks.load(SID)["groups"], [])

    def test_none_beside_a_label_picks_nothing_in_that_question(self):
        self.pick({"Which should I stop?": "Quiet sessions (2), None"})
        self.assertEqual(picks.load(SID)["groups"], [])

    def test_typed_answer_picks_nothing(self):
        self.pick({"Which should I stop?": "all of the sessions please", "Which should I archive?": "Merged branches"})
        self.assertEqual(picks.load(SID)["groups"], [])

    def test_other_questions_write_no_pick(self):
        q = [{"question": "Which colour?", "header": "C", "multiSelect": True,
              "options": [{"label": "Quiet sessions (2)", "description": "x"}, {"label": "None", "description": "y"}]}]
        self.assertIsNone(picks.record(event({"Which colour?": "Quiet sessions (2)"}, q), now=NOW))
        self.assertIsNone(picks.load(SID))

    def test_no_ask_for_this_session_writes_no_pick(self):
        q = self.asked()["questions"]
        self.assertIsNone(picks.record(event({"Which should I stop?": "Old servers (1)"}, q, sid=OTHER_SID), now=NOW))
        self.assertIsNone(picks.load(OTHER_SID))

    def test_other_tool_writes_no_pick(self):
        q = self.asked()["questions"]
        self.assertIsNone(picks.record(event({"Which should I stop?": "Old servers (1)"}, q, tool="Bash"), now=NOW))

    def test_bad_session_id_writes_no_pick(self):
        q = self.asked()["questions"]
        self.assertIsNone(picks.record(event({"Which should I stop?": "Old servers (1)"}, q, sid="../x"), now=NOW))


class CleanTest(Home):
    def setUp(self):
        super().setUp()
        self.fake = FakeSys()
        self.fake.now_value = NOW + timedelta(minutes=5)
        self.cli = load_cli()

    def clean(self, *args):
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
            code = self.cli.main(["clean", "--report", RID] + list(args), machine=self.fake, cfg={"archive": None})
        self.out = out.getvalue()
        return code

    def assert_refused(self, *args):
        self.assertEqual(self.clean(*args), 4)
        self.assertEqual(self.fake.stopped, [])
        self.assertEqual(self.fake.git_calls, [])

    def test_no_pick_exits_4(self):
        self.assert_refused("--groups", "sessions")

    def test_no_session_exits_4(self):
        self.pick({"Which should I stop?": "Quiet sessions (2)"})
        del os.environ["CLAUDE_CODE_SESSION_ID"]
        self.assert_refused("--groups", "sessions")

    def test_other_sessions_pick_exits_4(self):
        self.pick({"Which should I stop?": "Quiet sessions (2)"})
        os.environ["CLAUDE_CODE_SESSION_ID"] = OTHER_SID
        self.assert_refused("--groups", "sessions")

    def test_pick_31_minutes_old_exits_4(self):
        self.pick({"Which should I stop?": "Quiet sessions (2)"})
        self.fake.now_value = NOW + timedelta(minutes=31)
        self.assert_refused("--groups", "sessions")

    def test_pick_for_another_report_exits_4(self):
        report.save(sample_report("20260304T090000Z"))
        self.pick({"Which should I stop?": "Quiet sessions (2)"})
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            code = self.cli.main(["clean", "--report", "20260304T090000Z", "--groups", "sessions"],
                                 machine=self.fake, cfg={})
        self.assertEqual(code, 4)
        self.assertEqual(self.fake.stopped, [])
        self.assertEqual(self.fake.git_calls, [])

    def test_group_not_picked_exits_4(self):
        self.pick({"Which should I stop?": "Old servers (1)"})
        self.assert_refused("--groups", "orphans,sessions")

    def test_none_then_clean_exits_4(self):
        self.pick({"Which should I stop?": "None"})
        self.assert_refused("--groups", "sessions")

    def test_label_typed_by_hand_exits_4(self):
        self.pick({"Which should I stop?": "Quiet sessions"})
        self.assert_refused("--groups", "sessions")

    def test_bad_group_is_usage(self):
        self.assertEqual(self.clean("--groups", "everything"), 2)

    def test_valid_pick_cleans_only_picked_offers_and_except_narrows(self):
        self.pick({"Which should I stop?": "Quiet sessions (2)", "Which should I archive?": "Merged worktrees (2)"})
        seen = []

        def fake_do(machine, cfg, f):
            seen.append(f.key)
            return actions.Result(f.key, True, "done", "undo %s" % f.key)

        with mock.patch.object(actions, "do", fake_do):
            code = self.clean("--groups", "sessions,worktrees", "--except", "sessions:s2")
        self.assertEqual(code, 0)
        self.assertEqual(seen, ["sessions:s1", "worktrees:w1", "worktrees:w2"])
        self.assertIn("undo sessions:s1", self.out)

    def test_whole_run_holds_one_lock(self):
        # Review Focus 5: a run takes the lock once, so a weekly check cannot slip in between its items.
        # Removing `with settings.lock(...)` around _clean_items in scripts/health makes this fail.
        from agent_health import settings
        self.pick({"Which should I stop?": "Quiet sessions (2)"})
        held = []

        def fake_do(machine, cfg, f):
            held.append(bool(settings._HELD.get(str(settings.home() / "lock"))))
            return actions.Result(f.key, True, "done", "")

        with mock.patch.object(actions, "do", fake_do):
            self.assertEqual(self.clean("--groups", "sessions"), 0)
        self.assertEqual(held, [True, True])

    def test_a_skip_exits_1(self):
        self.pick({"Which should I stop?": "Old servers (1)"})
        with mock.patch.object(actions, "do", lambda m, c, f: actions.Result(f.key, False, "already gone", "")):
            self.assertEqual(self.clean("--groups", "orphans"), 1)


class SelectTest(unittest.TestCase):
    def test_finding_not_in_the_shown_report_is_never_touched(self):
        r = sample_report()
        got = picks.select(r, ["sessions", "orphans"], [])
        self.assertEqual([f.key for f in got], ["sessions:s1", "sessions:s2", "orphans:o1"])
        self.assertNotIn("orphans:kept", [f.key for f in got])

    def test_except_narrows(self):
        got = picks.select(sample_report(), ["sessions"], ["sessions:s1"])
        self.assertEqual([f.key for f in got], ["sessions:s2"])


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": self.tmp.name})
        p.start()
        self.addCleanup(p.stop)
        report.save(sample_report())

    def test_pick_at_exactly_30_minutes_is_valid_and_future_pick_is_not(self):
        picks.write_pick(SID, RID, ["sessions"], NOW)
        picks.validate(SID, RID, ["sessions"], NOW + timedelta(minutes=30))
        with self.assertRaises(picks.NoPick):
            picks.validate(SID, RID, ["sessions"], NOW - timedelta(minutes=5))


if __name__ == "__main__":
    unittest.main()
