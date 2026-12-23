from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import settings  # noqa: E402
from agent_health.checks import sessions  # noqa: E402
import fakes  # noqa: E402
from fakes import FakeSys, Proc  # noqa: E402

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
START = datetime(2025, 12, 20, 8, 0, 0, tzinfo=timezone.utc)


def ms(dt):
    return int(dt.timestamp() * 1000)


def make(idle_h=73, status="idle", pid=100, sid="s1", children=(), file_extra=None, row_extra=None):
    """One live session: a row, a process, a session file idle for idle_h hours."""
    fs = FakeSys()
    fs.now_value = NOW
    fs.procs = [Proc(pid, 50, 501, START, "claude"), Proc(50, 1, 501, START, "zsh")]
    for i, cmd in enumerate(children):
        fs.procs.append(Proc(900 + i, pid, 501, START, cmd))
    row = {"pid": pid, "sessionId": sid, "name": "n1", "cwd": "/home/u/proj", "kind": "interactive",
           "status": status, "startedAt": ms(START)}
    row.update(row_extra or {})
    fs.agent_rows = [row]
    f = {"pid": pid, "sessionId": sid, "procStartUtc": START, "status": status,
         "statusUpdatedAt": ms(NOW - timedelta(hours=idle_h))}
    f.update(file_extra or {})
    fs.sessions = {pid: f}
    return fs


def run(fs, me=None, extra=None, cfg=None):
    c = settings.defaults()
    c.update(cfg or {})
    return sessions.run(fs, c, me, extra)


def kinds(fs, **kw):
    return [f.kind for f in run(fs, **kw)]


class SessionTests(unittest.TestCase):
    def test_idle_73h_is_offered(self):
        out = run(make(73))
        self.assertEqual([f.kind for f in out], ["offer"])
        f = out[0]
        self.assertEqual(f.key, "sessions:s1")
        self.assertEqual(f.item["pid"], 100)
        self.assertEqual(f.item["session_id"], "s1")
        self.assertEqual(f.item["name"], "n1")
        self.assertIn("command", f.item)
        self.assertIn("started", f.item)

    def test_idle_71h_gives_nothing(self):
        self.assertEqual(run(make(71)), [])

    def test_busy_gives_nothing(self):
        self.assertEqual(run(make(100, status="busy")), [])

    def test_waiting_status_never_offered(self):
        # Removing the line `if waiting:` in sessions._judge makes this and the next two fail.
        out = run(make(100, status="waiting", file_extra={"waitingFor": "approval of a command"}))
        self.assertEqual([f.kind for f in out], ["not_offered"])
        self.assertIn("approval of a command", out[0].why)

    def test_blocked_state_never_offered(self):
        fs = make(100, row_extra={"state": "blocked", "waitingFor": "your answer"})
        out = run(fs)
        self.assertEqual([f.kind for f in out], ["not_offered"])
        self.assertIn("your answer", out[0].why)

    def test_orchestration_waiting_record_never_offered(self):
        fs = make(100)
        recs = [{"session_id": "s1", "state": "waiting_on_user", "waiting_for": "a plan sign-off"}]
        out = run(fs, cfg={"status_records": recs})
        self.assertEqual([f.kind for f in out], ["not_offered"])
        self.assertIn("a plan sign-off", out[0].why)

    def test_waiting_record_in_the_session_repo_never_offered(self):
        # The record is found on disk through the session folder's repo, not handed in by cfg.
        # Removing `found = _repo_status(...)` in sessions._waiting makes this fail.
        import json as _json
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            d = Path(t, ".records", "session_status")
            d.mkdir(parents=True)
            old = {"id": "a", "time": "2026-01-01T00:00:00Z", "session_id": "s1", "body": {"state": "working"}}
            new = {"id": "b", "time": "2026-01-01T01:00:00Z", "session_id": "s1",
                   "body": {"state": "waiting_on_user", "waiting_for": "a plan sign-off"}}
            other = {"id": "c", "time": "2026-01-01T02:00:00Z", "session_id": "s2", "body": {"state": "idle"}}
            for r in (old, new, other):
                (d / (r["id"] + ".json")).write_text(_json.dumps(r))
            fs = make(100, row_extra={"cwd": t})
            fs.git_out[(t, ("--no-optional-locks", "rev-parse", "--path-format=absolute", "--git-common-dir"))] = t + "/.git\n"
            out = run(fs)
            self.assertEqual([f.kind for f in out], ["not_offered"])
            self.assertIn("a plan sign-off", out[0].why)

    def test_newest_repo_record_wins(self):
        import json as _json
        with tempfile.TemporaryDirectory() as t:
            t = os.path.realpath(t)
            d = Path(t, ".records", "session_status")
            d.mkdir(parents=True)
            for r in ({"id": "a", "time": "2026-01-01T00:00:00Z", "session_id": "s1", "body": {"state": "waiting_on_user"}},
                      {"id": "b", "time": "2026-01-01T01:00:00Z", "session_id": "s1", "body": {"state": "idle"}}):
                (d / (r["id"] + ".json")).write_text(_json.dumps(r))
            fs = make(100, row_extra={"cwd": t})
            fs.git_out[(t, ("--no-optional-locks", "rev-parse", "--path-format=absolute", "--git-common-dir"))] = t + "/.git\n"
            self.assertEqual(kinds(fs), ["offer"])

    def test_playwright_mcp_child_still_offered(self):
        fs = make(100, children=["npm exec @playwright/mcp"])
        self.assertEqual(kinds(fs), ["offer"])

    def test_unknown_child_never_offered(self):
        # Removing the line `return c` in sessions._blocker makes this fail.
        fs = make(100, children=["python train.py"])
        out = run(fs)
        self.assertEqual([f.kind for f in out], ["not_offered"])
        self.assertIn("still running something", out[0].why)

    def test_unknown_grandchild_under_helper_never_offered(self):
        fs = make(100, children=["npm exec @playwright/mcp"])
        fs.procs.append(Proc(950, 900, 501, START, "python train.py"))
        self.assertEqual(kinds(fs), ["not_offered"])

    def test_own_session_never_listed(self):
        self.assertEqual(run(make(100), me=100), [])

    def test_parent_of_own_session_never_listed(self):
        fs = make(100)
        # session 200 is the parent of this session (pid 300)
        fs.procs += [Proc(200, 50, 501, START, "claude"), Proc(300, 200, 501, START, "claude")]
        fs.agent_rows.append({"pid": 200, "sessionId": "s2", "name": "p", "cwd": "/home/u/p", "status": "idle"})
        fs.sessions[200] = {"pid": 200, "sessionId": "s2", "procStartUtc": START, "status": "idle",
                            "statusUpdatedAt": ms(NOW - timedelta(hours=200))}
        out = run(fs, me=300)
        self.assertEqual([f.item["pid"] for f in out], [100])

    def test_pid_reuse_never_offered(self):
        # Removing the line `if abs((proc.started - started).total_seconds()) > 2:` in sessions._judge makes this fail.
        fs = make(100, file_extra={"procStartUtc": START - timedelta(days=3)})
        self.assertEqual(run(fs), [])

    def test_uncommitted_files_offered_with_label(self):
        fs = make(100)
        fs.git_out[("/home/u/proj", ("--no-optional-locks", "status", "--porcelain"))] = " M a.py\n"
        out = run(fs)
        self.assertEqual([f.kind for f in out], ["offer"])
        self.assertEqual(out[0].label, "has uncommitted files")

    def test_session_file_missing_uses_log_mtime(self):
        with tempfile.TemporaryDirectory() as d:
            log = Path(d) / "projects" / "p" / "s1.jsonl"
            log.parent.mkdir(parents=True)
            log.write_text("{}")
            t = (NOW - timedelta(hours=80)).timestamp()
            os.utime(str(log), (t, t))
            fs = make(100)
            fs.sessions = {}
            self.assertEqual(kinds(fs, cfg={"claude_dir": d}), ["offer"])
            t = (NOW - timedelta(hours=10)).timestamp()
            os.utime(str(log), (t, t))
            self.assertEqual(kinds(fs, cfg={"claude_dir": d}), [])

    def test_session_file_and_log_missing_is_unchecked(self):
        with tempfile.TemporaryDirectory() as d:
            fs = make(100)
            fs.sessions = {}
            out = run(fs, cfg={"claude_dir": d})
            self.assertEqual([f.kind for f in out], ["unchecked"])

    def test_failed_ps_is_unchecked_not_empty(self):
        fs = make(100)
        fs.fail["ps"] = "ps broke"
        out = run(fs)
        self.assertEqual([f.kind for f in out], ["unchecked"])
        self.assertIn("ps broke", out[0].why)

    def test_failed_agents_is_unchecked_not_empty(self):
        fs = make(100)
        fs.fail["agents"] = "agents broke"
        self.assertEqual(kinds(fs), ["unchecked"])

    def test_unreadable_session_file_is_unchecked(self):
        fs = make(100)
        fs.fail["session_file"] = "bad file"
        self.assertEqual(kinds(fs), ["unchecked"])

    def test_old_background_rows_counted_once(self):
        fs = make(10)
        old = ms(NOW - timedelta(days=8))
        fs.agent_rows += [
            {"sessionId": "b1", "name": "x", "state": "blocked", "startedAt": old},
            {"sessionId": "b2", "name": "y", "status": "done", "startedAt": old},
            {"sessionId": "b3", "name": "z", "state": "blocked", "startedAt": ms(NOW - timedelta(days=2))},
            {"pid": 777, "sessionId": "b4", "state": "blocked", "startedAt": old},  # pid not alive
        ]
        out = [f for f in run(fs) if f.kind == "info"]
        self.assertEqual(len(out), 1)
        self.assertIn("3", out[0].title)
        self.assertEqual(out[0].item["count"], 3)

    def test_other_host_is_info_never_offer(self):
        fs = make(10)
        extra = [{"id": "r9", "host": "other-mac", "name": "far", "state": "idle", "last_activity": "2025-01-01T00:00:00Z"}]
        out = run(fs, extra=extra, cfg={"host": "this-mac"})
        self.assertEqual([f.kind for f in out], ["info"])
        self.assertNotIn("offer", [f.kind for f in out])


if __name__ == "__main__":
    unittest.main()
