from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import system  # noqa: E402
from agent_health.system import Sys, SysError  # noqa: E402
import fakes  # noqa: E402


class SystemTests(unittest.TestCase):
    def test_failed_ps_raises(self):
        with self.assertRaises(SysError):
            Sys(paths={"ps": "/nonexistent/ps"}).ps()

    def test_empty_ps_raises(self):
        with self.assertRaises(SysError):
            Sys(paths={"ps": "/usr/bin/true"}).ps()

    def test_live_ps_lists_itself_with_aware_utc_start(self):
        rows = Sys().ps()
        mine = [p for p in rows if p.pid == os.getpid()]
        self.assertEqual(len(mine), 1)
        self.assertIsNotNone(mine[0].started.tzinfo)
        self.assertEqual(mine[0].started.utcoffset().total_seconds(), 0)
        self.assertLess(abs((datetime.now(timezone.utc) - mine[0].started).total_seconds()), 3600 * 24 * 365)

    def test_parse_ps_line_local_to_utc(self):
        old = os.environ.get("TZ")
        os.environ["TZ"] = "America/Toronto"
        time.tzset()
        try:
            p = system.parse_ps_line("  42     1   501 Tue Dec 22 20:03:59 2026 /bin/sleep 5")
        finally:
            if old is None:
                os.environ.pop("TZ", None)
            else:
                os.environ["TZ"] = old
            time.tzset()
        self.assertEqual((p.pid, p.ppid, p.uid), (42, 1, 501))
        self.assertEqual(p.started, datetime(2026, 12, 23, 1, 3, 59, tzinfo=timezone.utc))
        self.assertEqual(p.command, "/bin/sleep 5")

    def test_session_file_procstart_is_utc(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "sessions").mkdir()
            (Path(d) / "sessions" / "7.json").write_text(json.dumps(
                {"pid": 7, "sessionId": "s1", "procStart": "Wed Dec 23 01:03:59 2026"}), encoding="utf-8")
            s = Sys(claude_dir=d)
            rec = s.session_file(7)
            self.assertEqual(rec["procStartUtc"], datetime(2026, 12, 23, 1, 3, 59, tzinfo=timezone.utc))
            self.assertEqual(rec["procStart"], "Wed Dec 23 01:03:59 2026")
            self.assertIsNone(s.session_file(8))

    def test_footprint_none_when_tool_missing(self):
        self.assertIsNone(Sys(paths={"footprint": "/nonexistent/footprint"}).footprint(os.getpid()))

    def test_stop_signals_only_that_pid(self):
        a = subprocess.Popen(["sleep", "30"])
        b = subprocess.Popen(["sleep", "30"])
        try:
            Sys().stop(a.pid)
            a.wait(timeout=5)
            self.assertIsNotNone(a.returncode)
            time.sleep(0.2)
            self.assertIsNone(b.poll())
        finally:
            for p in (a, b):
                if p.poll() is None:
                    p.terminate()
                    p.wait(timeout=5)

    def test_fake_sys_has_the_same_methods(self):
        for name in ("now", "ps", "launchd_pids", "cwd", "footprint", "agents", "session_file", "git", "stop"):
            self.assertTrue(callable(getattr(fakes.FakeSys, name)), name)


if __name__ == "__main__":
    unittest.main()
