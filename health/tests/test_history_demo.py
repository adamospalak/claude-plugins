"""`history` lists past cleanups with their way back; `demo` shows the product without touching the Mac."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_report import load_cli  # noqa: E402
from agent_health import demo, settings, store  # noqa: E402
from agent_health.actions import Result  # noqa: E402
from agent_health.model import Finding  # noqa: E402

PLUGIN = Path(__file__).resolve().parents[1]


class Base(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.home = Path(td.name) / "home"
        p = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": str(self.home)})
        p.start()
        self.addCleanup(p.stop)

    def cli(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = load_cli().main(list(argv))
        return rc, out.getvalue()


class History(Base):
    def fill(self, n):
        cfg = settings.defaults()
        for i in range(n):
            f = Finding("branches", "branches:%d" % i, "offer", "branch-%d" % i, path="/home/u/r")
            store.cleaned(Result(f.key, True, "saved", "git -C /home/u/r branch branch-%d ref" % i), f, cfg)

    def test_empty_says_so_and_writes_nothing(self):
        self.assertEqual(self.cli("history"), (0, "No cleanups yet.\n"))
        self.assertFalse(self.home.exists())

    def test_newest_first_with_the_undo_line(self):
        self.fill(3)
        rc, out = self.cli("history", "--limit", "2")
        self.assertEqual(rc, 0)
        self.assertLess(out.index("branch-2"), out.index("branch-1"))
        self.assertNotIn("branch-0", out)
        self.assertIn("undo: git -C /home/u/r branch branch-2 ref", out)
        self.assertIn("1 older", out)

    def test_json(self):
        self.fill(1)
        d = json.loads(self.cli("history", "--json")[1])
        self.assertEqual(d[0]["what"], "branch-0")
        self.assertEqual(sorted(d[0]), ["at", "check", "done", "key", "path", "undo", "what"])

    def test_open_and_muted_records_are_not_cleanups(self):
        from agent_health.report import Report
        store.sync(Report("a", "b", [Finding("logs", "logs:x", "offer", "x")]), settings.defaults())
        self.assertEqual(store.history(), [])

    def test_bad_limit_is_bad_usage(self):
        self.assertEqual(self.cli("history", "--limit", "0")[0], 2)


class Demo(Base):
    def test_touches_nothing(self):
        with mock.patch("subprocess.run", side_effect=AssertionError("ran a program")), \
                mock.patch.object(settings, "load", side_effect=AssertionError("read settings")), \
                mock.patch("socket.gethostname", side_effect=AssertionError("read the Mac's name")):
            rc, out = self.cli("demo")
        self.assertEqual(rc, 0)
        self.assertFalse(self.home.exists())
        self.assertIn("DEMO", out.splitlines()[0])
        self.assertNotIn(os.path.expanduser("~"), out)

    def test_shows_every_group_the_notification_and_undo(self):
        out = demo.text()
        for word in ("Quiet sessions", "Old servers", "Merged worktrees", "Merged branches", "Test logs",
                     "Not offered", "health: 5 things to clean up.", "undo:"):
            self.assertIn(word, out)

    def test_readme_sample_is_the_demo(self):
        self.assertIn("```\n" + demo.text() + "```", (PLUGIN / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
