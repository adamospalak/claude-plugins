"""The two plugin hooks: PostToolUse records a pick, PreToolUse refuses agent writes to the picks folder.

Hooks run as subprocesses from a folder outside the plugin with no PYTHONPATH, as Claude Code runs them.
Hook input is written by hand in the documented shape.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "lib"))
from agent_health import picks, report  # noqa: E402
from agent_health.model import Finding  # noqa: E402

SID = "sess-hook-3333"
RID = "20260304T095500Z"
NOW = datetime(2026, 3, 4, 10, 0, 0, tzinfo=timezone.utc)


def load_hook(name):
    loader = importlib.machinery.SourceFileLoader("hook_" + name, str(PLUGIN / "hooks" / (name + ".py")))
    spec = importlib.util.spec_from_loader("hook_" + name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class HookBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "health home"
        p = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": str(self.home)})
        p.start()
        self.addCleanup(p.stop)
        self.env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}

    def run_hook(self, name, payload):
        data = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run([sys.executable, str(PLUGIN / "hooks" / (name + ".py"))], input=data,
                              capture_output=True, text=True, cwd=self.tmp.name, env=self.env, timeout=30)


class PostToolTest(HookBase):
    def setUp(self):
        super().setUp()
        report.save(report.Report(RID, NOW.isoformat(), [
            Finding("orphans", "orphans:o1", "offer", "o1", item={"pid": 5}),
            Finding("branches", "branches:b1", "offer", "b1", item={"repo": "/home/u/r"})]))
        self.questions = picks.ask(report.load(RID), SID, NOW)["questions"]

    def answer(self, answers):
        return {"session_id": SID, "hook_event_name": "PostToolUse", "tool_name": "AskUserQuestion",
                "tool_input": {"questions": self.questions, "answers": answers},
                "tool_response": {"questions": self.questions, "answers": answers}}

    def test_answer_writes_pick(self):
        r = self.run_hook("post_tool", self.answer({"Which should I stop?": "Old servers (1)",
                                                    "Which should I archive?": "Merged branches (1)"}))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = json.loads((self.home / "picks" / (SID + ".json")).read_text())
        self.assertEqual((got["report"], sorted(got["groups"]), got["session"]), (RID, ["branches", "orphans"], SID))

    def test_garbage_input_exits_0_and_writes_no_pick(self):
        r = self.run_hook("post_tool", "{not json")
        self.assertEqual(r.returncode, 0)
        self.assertFalse((self.home / "picks").exists())

    def test_hook_that_raises_exits_0_and_writes_no_pick(self):
        hook = load_hook("post_tool")
        stdin = io.StringIO(json.dumps(self.answer({"Which should I stop?": "Old servers (1)"})))
        with mock.patch.object(hook.picks, "record", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "stdin", stdin), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(hook.main(), 0)
        self.assertFalse((self.home / "picks").exists())

    def test_write_failure_mid_pick_leaves_no_pick(self):
        hook = load_hook("post_tool")
        stdin = io.StringIO(json.dumps(self.answer({"Which should I stop?": "Old servers (1)"})))
        with mock.patch.object(picks.os, "replace", side_effect=OSError("disk full")), \
                mock.patch.object(sys, "stdin", stdin), redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            self.assertEqual(hook.main(), 0)
        self.assertFalse((self.home / "picks" / (SID + ".json")).exists())


class PreToolTest(HookBase):
    def call(self, tool, tool_input):
        return self.run_hook("pre_tool", {"session_id": SID, "hook_event_name": "PreToolUse",
                                          "tool_name": tool, "tool_input": tool_input})

    def picks_dir(self):
        return str(self.home / "picks")

    def test_bash_naming_picks_folder_is_refused_with_exit_2(self):
        r = self.call("Bash", {"command": "echo '{}' > '%s/x.json'" % self.picks_dir()})
        self.assertEqual(r.returncode, 2)
        self.assertIn("pick", r.stderr)

    def test_bash_via_env_variable_is_refused(self):
        r = self.call("Bash", {"command": 'cat > "$AGENT_HEALTH_HOME/picks/x.json"'})
        self.assertEqual(r.returncode, 2)

    def test_bash_via_default_home_is_refused(self):
        r = self.call("Bash", {"command": "cp a ~/.local/share/agent-health/picks/x.json"})
        self.assertEqual(r.returncode, 2)

    def test_write_into_picks_folder_is_refused(self):
        r = self.call("Write", {"file_path": self.picks_dir() + "/x.json", "content": "{}"})
        self.assertEqual(r.returncode, 2)

    def test_edit_into_picks_folder_is_refused(self):
        r = self.call("Edit", {"file_path": self.picks_dir() + "/x.json", "old_string": "a", "new_string": "b"})
        self.assertEqual(r.returncode, 2)

    def test_other_calls_pass(self):
        for tool, ti in (("Bash", {"command": "ls /home/u"}), ("Read", {"file_path": self.picks_dir() + "/x.json"}),
                         ("Write", {"file_path": str(self.home / "asks" / "x.json"), "content": "{}"}),
                         ("Edit", {"file_path": "/home/u/a.py", "old_string": "a", "new_string": "b"}),
                         ("Grep", {"pattern": "picks"})):
            r = self.call(tool, ti)
            self.assertEqual(r.returncode, 0, (tool, r.stderr))

    def test_garbage_input_lets_the_call_through(self):
        self.assertEqual(self.run_hook("pre_tool", "][").returncode, 0)

    def test_pre_hook_that_raises_exits_0(self):
        hook = load_hook("pre_tool")
        stdin = io.StringIO(json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}}))
        with mock.patch.object(hook.picks, "names_picks", side_effect=RuntimeError("boom")), \
                mock.patch.object(sys, "stdin", stdin), redirect_stderr(io.StringIO()):
            self.assertEqual(hook.main(), 0)


class HooksJsonTest(unittest.TestCase):
    def test_hooks_json_wires_both_hooks_through_plugin_root(self):
        cfg = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
        post = cfg["PostToolUse"][0]
        pre = cfg["PreToolUse"][0]
        self.assertEqual(post["matcher"], "AskUserQuestion")
        for tool in ("Bash", "Write", "Edit"):
            self.assertIn(tool, pre["matcher"].split("|"))
        for entry, name in ((post, "post_tool.py"), (pre, "pre_tool.py")):
            cmd = entry["hooks"][0]["command"]
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/hooks/" + name, cmd)
            self.assertTrue((PLUGIN / "hooks" / name).is_file())


if __name__ == "__main__":
    unittest.main()
