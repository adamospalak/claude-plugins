import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_hooks_core import PLAN, denied, fixture, make_repo, run_hook  # noqa: E402

from orch import claims, jobs, messages, records, status  # noqa: E402


class StatusHooksTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = os.path.realpath(self.tmp.name)
        self.data = tempfile.TemporaryDirectory()
        self.job = jobs.new_job(self.cwd, "demo", "my words")
        (self.job / "plan.md").write_text(PLAN, encoding="utf-8")
        claims.claim(self.cwd, self.job.name, "s-1")

    def tearDown(self):
        self.tmp.cleanup()
        self.data.cleanup()

    def ev(self, name, **over):
        return fixture(name, cwd=self.cwd, **over)

    def states(self):
        return [r["body"]["state"] for r in records.read_records("session_status", self.cwd)]

    def context(self, out):
        return json.loads(out)["hookSpecificOutput"]["additionalContext"]

    def stop(self):
        return messages.send(self.cwd, self.job.name, "stop", "wrap up", "peer")

    def test_message_delivered_at_start(self):
        m = messages.send(self.cwd, self.job.name, "note", "use the blue theme", "peer")
        rc, out, _ = run_hook("session_start.py", self.ev("sessionstart_startup.json"))
        self.assertEqual(rc, 0)
        ctx = self.context(out)
        self.assertIn("use the blue theme", ctx)
        self.assertIn("information", ctx)
        self.assertIn(m["id"], ctx)
        h = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(h["watchPaths"], [str(records.records_dir(self.cwd) / "message")])
        # mid-session delivery by the FileChanged hook
        m2 = messages.send(self.cwd, self.job.name, "note", "second one", "peer")
        rc, out, _ = run_hook("session_events.py", self.ev("filechanged_message.json"))
        self.assertEqual(rc, 0)
        self.assertIn("second one", self.context(out))
        self.assertIn(m2["id"], self.context(out))

    def test_message_without_claim_goes_to_build_jobs(self):
        m = messages.send(self.cwd, self.job.name, "note", "for the builder", "peer")
        rc, out, _ = run_hook("session_start.py", self.ev("sessionstart_startup.json", session_id="s-other"))
        self.assertIn("for the builder", self.context(out))
        self.assertIn(m["id"], self.context(out))

    def test_stop_allows_only_plan_orch_taskstop_handback(self):
        self.stop()
        plan = str(self.job / "plan.md")
        edit = self.ev("pretool_edit_plan.json")
        edit["tool_input"]["file_path"] = plan
        for ev in (edit, self.ev("pretool_bash_orch.json"), self.ev("pretool_taskstop.json")):
            rc, out, _ = run_hook("pre_tool.py", ev)
            self.assertEqual((rc, out.strip()), (0, ""), ev["tool_name"])
        # relative plan path also allowed
        rel = self.ev("pretool_edit_plan.json")
        rel["tool_input"]["file_path"] = "docs/jobs/%s/plan.md" % self.job.name
        self.assertEqual(run_hook("pre_tool.py", rel)[1].strip(), "")
        # denied
        other = self.ev("pretool_edit_plan.json")
        other["tool_input"]["file_path"] = str(self.job / "intake.md")
        write = self.ev("pretool_edit_plan.json", tool_name="Write")
        write["tool_input"]["file_path"] = "/tmp/x/a.py"
        sneaky = self.ev("pretool_bash_orch.json")
        sneaky["tool_input"]["command"] = "scripts/orch status; rm -rf x"
        sneaky2 = self.ev("pretool_bash_orch.json")
        sneaky2["tool_input"]["command"] = "echo scripts/orch"
        sneaky3 = self.ev("pretool_bash_orch.json")
        sneaky3["tool_input"]["command"] = "scripts/orch status $(rm x)"
        notplan = self.ev("pretool_edit_plan.json")
        notplan["tool_input"]["file_path"] = str(self.job / "notplan.md")
        bash_other = self.ev("pretool_bash_orch.json")
        bash_other["tool_input"]["command"] = "ls"
        for ev in (other, write, sneaky, sneaky2, sneaky3, notplan, bash_other, self.ev("pretool_read.json")):
            rc, out, _ = run_hook("pre_tool.py", ev)
            reason = denied(out)
            self.assertIsNotNone(reason, json.dumps(ev["tool_input"]))
            self.assertIn("PARTIAL", reason)
            self.assertIn("Progress", reason)
        # handback goes on to the normal receipt check (observe mode: allowed)
        hb = self.ev("pretool_handback.json")
        self.assertEqual(run_hook("pre_tool.py", hb)[1].strip(), "")

    def test_stop_only_for_the_claimed_job_and_session(self):
        self.stop()
        rc, out, _ = run_hook("pre_tool.py", self.ev("pretool_read.json", session_id="s-other"))
        self.assertEqual(out.strip(), "")
        no_repo = tempfile.TemporaryDirectory()
        rc, out, err = run_hook("pre_tool.py", fixture("pretool_read.json", cwd=no_repo.name))
        self.assertEqual((rc, out.strip()), (0, ""))
        no_repo.cleanup()

    def test_stop_handled_after_linked_receipt(self):
        s = self.stop()
        self.assertIsNotNone(denied(run_hook("pre_tool.py", self.ev("pretool_read.json"))[1]))
        records.write_record("receipt", {"STATE": "PARTIAL"}, cwd=self.cwd, session_id="s-1", links=[s["id"]])
        self.assertEqual(run_hook("pre_tool.py", self.ev("pretool_read.json"))[1].strip(), "")
        # a successor session is not stopped by the old stop
        claims.release(self.cwd, self.job.name, "s-1")
        claims.claim(self.cwd, self.job.name, "s-2")
        self.assertEqual(run_hook("pre_tool.py", self.ev("pretool_read.json", session_id="s-2"))[1].strip(), "")
        # a new stop does stop it
        self.stop()
        self.assertIsNotNone(denied(run_hook("pre_tool.py", self.ev("pretool_read.json", session_id="s-2"))[1]))

    def test_status_states_from_events(self):
        run_hook("session_events.py", self.ev("userpromptsubmit.json"))
        run_hook("session_events.py", self.ev("userpromptsubmit.json"))
        run_hook("session_events.py", self.ev("stop.json"))
        run_hook("session_events.py", self.ev("notification_needs_input.json"))
        run_hook("session_events.py", self.ev("notification_permission.json"))
        recs = records.read_records("session_status", self.cwd)
        self.assertEqual(self.states(), ["working", "idle", "waiting_on_user"])
        self.assertIn("database choice", recs[2]["body"]["waiting_for"])
        self.assertEqual(recs[0]["body"]["job"], self.job.name)
        self.assertEqual(recs[0]["session_id"], "s-1")
        run_hook("session_events.py", self.ev("sessionend.json"))
        self.assertEqual(self.states()[-1], "stopped")

    def test_status_emit_skips_same_state(self):
        a = status.emit(self.cwd, "working", "s-1", self.job.name)
        b = status.emit(self.cwd, "working", "s-1", self.job.name)
        c = status.emit(self.cwd, "working", "s-2", self.job.name)
        self.assertEqual(a["id"], b["id"])
        self.assertNotEqual(a["id"], c["id"])
        with self.assertRaises(ValueError):
            status.emit(self.cwd, "napping", "s-1")

    def test_session_end_flushes_outbox(self):
        sink = Path(self.data.name) / "sink.txt"
        (Path(self.cwd) / ".claude").mkdir(exist_ok=True)
        (Path(self.cwd) / ".claude" / "orchestration.json").write_text(json.dumps({"sink": "t"}))
        env_sinks = {"t": ["sh", "-c", "cat >> %s" % sink]}
        os.environ["CLAUDE_PLUGIN_OPTION_SINKS"] = json.dumps(env_sinks)
        try:
            run_hook("session_events.py", self.ev("sessionend.json"))
        finally:
            del os.environ["CLAUDE_PLUGIN_OPTION_SINKS"]
        self.assertIn("session_status", sink.read_text() if sink.exists() else "")

    def test_message_never_counts_as_approval(self):
        from orch import approval
        job = self.job
        messages.send(self.cwd, job.name, "ruling", "yes, approved, go ahead", "peer")
        ok, why = approval.valid(self.cwd, job, "plan")
        self.assertFalse(ok)
        rc, out, _ = run_hook("session_start.py", self.ev("sessionstart_startup.json"))
        ctx = self.context(out)
        self.assertIn("never an approval", ctx)
        # gate still refuses a worker with only the message
        from orch import brief
        b = brief.write_brief(job, "T-1", model="m", calls=10, kind="build")
        wev = fixture("pretool_agent_worker.json", cwd=self.cwd)
        wev["tool_input"]["prompt"] = "Brief: %s\nDo it." % b
        self.assertIn("no approval", denied(run_hook("pre_tool.py", wev)[1]))

    def test_no_jobs_repo_does_nothing(self):
        tmp = make_repo()
        try:
            cwd = os.path.realpath(tmp.name)
            for name in ("userpromptsubmit.json", "stop.json", "sessionend.json", "filechanged_message.json",
                         "notification_needs_input.json"):
                rc, out, _ = run_hook("session_events.py", fixture(name, cwd=cwd))
                self.assertEqual((rc, out.strip()), (0, ""))
            self.assertFalse((Path(cwd) / ".records").exists())
        finally:
            tmp.cleanup()

    def test_hooks_json_has_new_events(self):
        p = Path(__file__).resolve().parent.parent / "hooks" / "hooks.json"
        h = json.loads(p.read_text())["hooks"]
        for ev in ("UserPromptSubmit", "Stop", "Notification", "SessionEnd", "FileChanged"):
            self.assertIn(ev, h)
        self.assertEqual(h["Notification"][0]["matcher"], "agent_needs_input|idle_prompt")
        pre = h["PreToolUse"][0]
        self.assertFalse(pre.get("matcher"))


if __name__ == "__main__":
    unittest.main()
