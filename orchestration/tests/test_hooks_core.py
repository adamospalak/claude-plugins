import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN / "lib"))

from orch import approval, brief, claims, jobs, records  # noqa: E402

HOOKS = PLUGIN / "hooks"
FIX = PLUGIN / "tests" / "fixtures" / "events"

PLAN = (
    "# Plan\n\n## Goal and done\n\nAC-1: it works\n\n## Decisions\n\nUse A.\n\n"
    "## Tasks\n\n### T-1: do it\n- Create: `a.py`\n- Proof: `true`\n\n"
    "## Checkpoints\n\n### C-1: first\n- Tasks: T-1\n- Check: `true`\n\n"
    "### C-2: second\n- Tasks: T-1\n- Check: `true`\n\n"
    "## Run rules\n\n- Budget: 30 tool calls\n- Stop: on red\n\n"
    "## Open questions\n\nQ-1: which db | blocks-build: no | status: open\n\n"
    "## Approval\n\nyes\n\n## Progress\n\nplan: demo\nC-1 done\n\n## Deferred\n\nnone\n")


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp


def fixture(name, **over):
    with open(str(FIX / name)) as f:
        ev = json.load(f)
    ev.update(over)
    return ev


def run_hook(script, event, data_dir=None):
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    if data_dir:
        env["CLAUDE_PLUGIN_DATA"] = data_dir
    payload = event if isinstance(event, str) else json.dumps(event)
    p = subprocess.run([sys.executable, str(HOOKS / script)], input=payload, capture_output=True,
                       text=True, env=env, timeout=60)
    return p.returncode, p.stdout, p.stderr


def denied(out):
    if not out.strip():
        return None
    h = json.loads(out)["hookSpecificOutput"]
    if h.get("permissionDecision") == "deny":
        return h["permissionDecisionReason"]
    return None


class HooksCoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = os.path.realpath(self.tmp.name)
        self.data = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()
        self.data.cleanup()

    def job(self, plan=PLAN):
        job = jobs.new_job(self.cwd, "demo", "my words here")
        (job / "plan.md").write_text(plan, encoding="utf-8")
        return job

    def config(self, mode):
        d = Path(self.cwd) / ".claude"
        d.mkdir(exist_ok=True)
        (d / "orchestration.json").write_text(json.dumps({"gate_mode": mode, "observe_since": "2026-01-01"}))

    def approve(self, job):
        return approval.record(self.cwd, job, scope="plan", shown="plan", question="Q", options=["Yes"],
                               answer="Yes", channel="AskUserQuestion", session_id="s-1")

    def worker_event(self, brief_path):
        ev = fixture("pretool_agent_worker.json", cwd=self.cwd)
        ev["tool_input"]["prompt"] = "Brief: %s\nDo it." % brief_path
        return ev

    def log_text(self):
        p = Path(self.cwd) / ".records" / "hook-errors.log"
        return p.read_text() if p.exists() else ""

    # guard
    def test_guard_denies_write_to_approval_dir(self):
        rc, out, _ = run_hook("pre_tool.py", fixture("pretool_write_approval.json", cwd=self.cwd))
        self.assertEqual(rc, 0)
        self.assertIn("approval", denied(out))

    def test_guard_denies_bash_redirect_to_approval_dir(self):
        rc, out, _ = run_hook("pre_tool.py", fixture("pretool_bash_redirect.json", cwd=self.cwd))
        self.assertEqual(rc, 0)
        self.assertIsNotNone(denied(out))

    # gate
    def test_gate_refuses_worker_without_approval(self):
        job = self.job()
        b = brief.write_brief(job, "T-1", model="m", calls=10, kind="build")
        rc, out, _ = run_hook("pre_tool.py", self.worker_event(b))
        self.assertEqual(rc, 0)
        self.assertIn("no approval", denied(out))

    def test_gate_passes_explore_and_plain_agents(self):
        self.job()
        rc, out, _ = run_hook("pre_tool.py", fixture("pretool_agent_explore.json", cwd=self.cwd))
        self.assertEqual((rc, out.strip()), (0, ""))
        ev = fixture("pretool_agent_explore.json", cwd=self.cwd)
        ev["tool_input"]["subagent_type"] = "general-purpose"
        self.assertEqual(run_hook("pre_tool.py", ev)[1].strip(), "")

    def test_gate_passes_worker_with_valid_approval(self):
        job = self.job()
        b = brief.write_brief(job, "T-1", model="m", calls=10, kind="build")
        self.approve(job)
        rc, out, _ = run_hook("pre_tool.py", self.worker_event(b))
        self.assertEqual((rc, out.strip()), (0, ""))

    def test_gate_refuses_after_covered_edit_names_section(self):
        job = self.job()
        b = brief.write_brief(job, "T-1", model="m", calls=10, kind="build")
        self.approve(job)
        (job / "plan.md").write_text(PLAN.replace("Use A.", "Use B instead."), encoding="utf-8")
        rc, out, _ = run_hook("pre_tool.py", self.worker_event(b))
        self.assertIn("Decisions", denied(out))

    def test_gate_observe_logs_form_but_still_refuses_no_approval(self):
        job = self.job()
        self.config("observe")
        missing = job / "briefs" / "T-9.md"
        rc, out, _ = run_hook("pre_tool.py", self.worker_event(missing))
        self.assertEqual(rc, 0)
        self.assertIn("no approval", denied(out))
        self.assertIn("brief", self.log_text())
        # observe: a missing brief alone does not refuse when approval is valid
        self.approve(job)
        rc, out, _ = run_hook("pre_tool.py", self.worker_event(missing))
        self.assertEqual(out.strip(), "")

    def test_gate_enforce_refuses_missing_brief(self):
        job = self.job()
        self.config("enforce")
        self.approve(job)
        _, out, _ = run_hook("pre_tool.py", self.worker_event(job / "briefs" / "T-9.md"))
        self.assertIn("brief", denied(out))

    # handback
    def test_handback_enforce_denies_bad_receipt(self):
        job = self.job()
        claims.claim(self.cwd, job.name, "s-1")
        self.config("enforce")
        ev = fixture("pretool_handback.json", cwd=self.cwd)
        rc, out, _ = run_hook("pre_tool.py", ev)
        self.assertEqual(rc, 0)
        self.assertIn("STATE", denied(out))
        self.config("observe")
        self.assertEqual(run_hook("pre_tool.py", ev)[1].strip(), "")
        self.assertIn("STATE", self.log_text())

    # post tool
    def request(self, job):
        req = {"scope": "plan", "job": job.name, "question": "Approve the plan for job %s?" % job.name,
               "options": ["Yes, approve (Recommended)", "Not yet"], "yes_label": "Yes, approve (Recommended)",
               "shown": "plan.md"}
        (job / ".approval-request.json").write_text(json.dumps(req))
        return req

    def test_post_tool_records_answer_verbatim_with_hook_clock(self):
        job = self.job()
        req = self.request(job)
        ev = fixture("posttool_askuserquestion.json", cwd=self.cwd)
        ev["tool_response"]["answers"] = {req["question"]: "Yes, approve (Recommended)"}
        before = datetime.now(timezone.utc)
        rc, out, _ = run_hook("post_tool.py", ev)
        self.assertEqual(rc, 0)
        recs = records.read_records("approval", self.cwd)
        self.assertEqual(len(recs), 1)
        body = recs[0]["body"]
        self.assertEqual(body["answer"], "Yes, approve (Recommended)")
        self.assertEqual(body["channel"], "AskUserQuestion")
        self.assertTrue(body["approved"])
        self.assertEqual(body["job_id"], job.name)
        self.assertEqual(recs[0]["session_id"], "s-1")
        t = datetime.strptime(recs[0]["time"], "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
        self.assertGreaterEqual(t, before.replace(microsecond=0))
        self.assertFalse((job / ".approval-request.json").exists())
        self.assertTrue((job / ".approval-request.done.json").exists())
        self.assertTrue(approval.valid(self.cwd, job)[0])

    def test_post_tool_typed_yes_but_is_not_an_approval(self):
        job = self.job()
        req = self.request(job)
        ev = fixture("posttool_askuserquestion.json", cwd=self.cwd)
        ev["tool_response"]["answers"] = {req["question"]: "Yes, but do NOT start yet"}
        run_hook("post_tool.py", ev)
        body = records.read_records("approval", self.cwd)[0]["body"]
        self.assertEqual(body["answer"], "Yes, but do NOT start yet")
        self.assertFalse(body["approved"])
        self.assertEqual(approval.valid(self.cwd, job), (False, ["no approval"]))

    def test_post_tool_ignores_answers_without_request(self):
        job = self.job()
        ev = fixture("posttool_askuserquestion.json", cwd=self.cwd)
        run_hook("post_tool.py", ev)
        self.assertEqual(records.read_records("approval", self.cwd), [])
        # a request exists but the answer is for another question
        self.request(job)
        run_hook("post_tool.py", ev)
        self.assertEqual(records.read_records("approval", self.cwd), [])
        self.assertTrue((job / ".approval-request.json").exists())
        # ExitPlanMode never records
        ev2 = fixture("posttool_askuserquestion.json", cwd=self.cwd, tool_name="ExitPlanMode")
        run_hook("post_tool.py", ev2)
        self.assertEqual(records.read_records("approval", self.cwd), [])

    # subagent stop
    def test_subagent_stop_uses_agent_transcript_path(self):
        job = self.job()
        claims.claim(self.cwd, job.name, "s-1")
        b = brief.write_brief(job, "T-1", model="m", calls=10, kind="build")
        ev = fixture("subagent_stop_worker.json", cwd=self.cwd,
                     transcript_path="/tmp/x/main.jsonl")
        ev["last_assistant_message"] = "Brief: %s\nSTATE: COMPLETE\nSCOPE: done" % b
        rc, out, _ = run_hook("subagent_stop.py", ev)
        self.assertEqual(rc, 0)
        recs = records.read_records("receipt", self.cwd)
        self.assertEqual(len(recs), 1)
        body = recs[0]["body"]
        self.assertEqual(body["transcript_path"], "/tmp/x/subagents/agent-7.jsonl")
        self.assertEqual(body["parent_transcript_path"], "/tmp/x/main.jsonl")
        self.assertEqual(body["agent_id"], "agent-7")
        self.assertEqual(body["STATE"], "COMPLETE")

    # compact and clear
    def test_compact_reinjects_goal_words_progress(self):
        job = self.job()
        claims.claim(self.cwd, job.name, "s-1")
        rc, out, _ = run_hook("pre_compact.py", fixture("precompact.json", cwd=self.cwd))
        self.assertEqual(rc, 0)
        for s in (job.name, "build", "C-2", "which db"):
            self.assertIn(s, out)
        rc, out, _ = run_hook("session_start.py", fixture("sessionstart_compact.json", cwd=self.cwd))
        ctx = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(ctx["hookEventName"], "SessionStart")
        for s in ("it works", "my words here", "C-1 done", str(job / "intake.md")):
            self.assertIn(s, ctx["additionalContext"])

    def test_clear_names_unfinished_build_job(self):
        job = self.job()
        rc, out, _ = run_hook("session_start.py", fixture("sessionstart_clear.json", cwd=self.cwd))
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("orchestration", ctx)
        self.assertIn(job.name, ctx)
        self.assertIn("C-2", ctx)
        self.assertIn("continue the build", ctx)

    # silence, malformed, not a repo
    def test_no_jobs_folder_everything_silent(self):
        for name, script in (("sessionstart_clear.json", "session_start.py"),
                             ("sessionstart_compact.json", "session_start.py"),
                             ("precompact.json", "pre_compact.py"),
                             ("posttool_askuserquestion.json", "post_tool.py"),
                             ("subagent_stop_worker.json", "subagent_stop.py"),
                             ("pretool_handback.json", "pre_tool.py"),
                             ("pretool_agent_explore.json", "pre_tool.py")):
            rc, out, err = run_hook(script, fixture(name, cwd=self.cwd))
            self.assertEqual((rc, out.strip(), err.strip()), (0, "", ""), name)
        self.assertFalse((Path(self.cwd) / ".records").exists())
        self.assertFalse((Path(self.cwd) / ".claude").exists())
        # the guard and the gate still apply
        self.assertIsNotNone(denied(run_hook("pre_tool.py", fixture("pretool_write_approval.json", cwd=self.cwd))[1]))
        self.assertIsNotNone(denied(run_hook("pre_tool.py", fixture("pretool_agent_worker.json", cwd=self.cwd))[1]))

    def test_malformed_and_unknown_events_exit_0(self):
        self.job()
        for script in ("pre_tool.py", "post_tool.py", "subagent_stop.py", "pre_compact.py", "session_start.py"):
            for payload in ("", "not json", "[1,2]", "{}", '{"cwd": 5, "hook_event_name": 7}',
                            json.dumps(fixture("unknown_event.json", cwd=self.cwd))):
                rc, out, _ = run_hook(script, payload)
                self.assertEqual(rc, 0, (script, payload))
        # a handler error is logged, not raised
        ev = fixture("pretool_handback.json", cwd=self.cwd)
        ev["tool_input"] = "oops"
        self.assertEqual(run_hook("pre_tool.py", ev)[0], 0)
        self.assertIn("pre_tool", self.log_text())

    def test_huge_transcript_no_crash(self):
        job = self.job()
        claims.claim(self.cwd, job.name, "s-1")
        big = Path(self.data.name) / "big.jsonl"
        with open(str(big), "wb") as f:
            f.write(b'{"x":1}\n')
            f.seek(50 * 1024 * 1024)
            f.write(b"\n")
        ev = fixture("subagent_stop_worker.json", cwd=self.cwd, agent_transcript_path=str(big),
                     transcript_path=str(big))
        rc, _, _ = run_hook("subagent_stop.py", ev)
        self.assertEqual(rc, 0)
        for script, name in (("pre_compact.py", "precompact.json"), ("session_start.py", "sessionstart_clear.json")):
            self.assertEqual(run_hook(script, fixture(name, cwd=self.cwd, transcript_path=str(big)))[0], 0)

    def test_not_a_repo_exit_0(self):
        with tempfile.TemporaryDirectory() as d:
            d = os.path.realpath(d)
            for script, name in (("pre_tool.py", "pretool_agent_explore.json"),
                                 ("post_tool.py", "posttool_askuserquestion.json"),
                                 ("subagent_stop.py", "subagent_stop_worker.json"),
                                 ("pre_compact.py", "precompact.json"),
                                 ("session_start.py", "sessionstart_clear.json"),
                                 ("pre_tool.py", "pretool_agent_worker.json"),
                                 ("pre_tool.py", "pretool_write_approval.json")):
                rc, out, err = run_hook(script, fixture(name, cwd=d), data_dir=self.data.name)
                self.assertEqual(rc, 0, name)
                if name in ("pretool_agent_explore.json", "posttool_askuserquestion.json"):
                    self.assertEqual(out.strip(), "")


if __name__ == "__main__":
    unittest.main()
