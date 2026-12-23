from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from agent_health import settings  # noqa: E402
from agent_health.checks import known, orphans  # noqa: E402
from fakes import FakeSys, Proc  # noqa: E402

NOW = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
WATCH = "/home/u/work"


def make(cmd, age_h=25, ppid=1, uid=501, pid=300, cwd=WATCH + "/app"):
    fs = FakeSys()
    fs.now_value = NOW
    fs.procs = [Proc(1, 0, 0, NOW - timedelta(days=9), "/sbin/launchd"),
                Proc(pid, ppid, uid, NOW - timedelta(hours=age_h), cmd)]
    fs.cwds = {pid: cwd}
    return fs


def run(fs, **cfg):
    c = settings.defaults()
    c.update({"watch": [WATCH], "uid": 501})
    c.update(cfg)
    return orphans.run(fs, c)


class KnownTests(unittest.TestCase):
    def test_every_kind_matches_its_own_example(self):
        self.assertGreaterEqual(len(known.KINDS), 5)
        for k in known.KINDS:
            self.assertEqual(known.kind_of(k["example"]), k["name"], k["name"])

    def test_named_dev_servers_and_mcp(self):
        for cmd in ["python3 -m http.server 8000", "python -m uvicorn app:app", "flask run --port 5000",
                    "node /x/node_modules/.bin/vite", "node /x/node_modules/.bin/next dev",
                    "npx -y some-mcp", "npm exec @playwright/mcp", "node /x/foo-mcp/index.js",
                    "/c/ms-playwright/chromium-1/chrome --headless --remote-debugging-pipe",
                    "/c/puppeteer/chrome --headless=new", "claude -p fix it"]:
            self.assertIsNotNone(known.kind_of(cmd), cmd)

    def test_ordinary_chrome_and_others_are_not_known(self):
        for cmd in ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                    "python train.py", "demo_server.py"]:
            self.assertIsNone(known.kind_of(cmd), cmd)

    def test_protected_programs_are_never_known(self):
        # Removing the line `if _base(command) in PROTECTED:` in known.kind_of makes the tmux case fail.
        for cmd in ["tmux new-session -s x 'npx foo-mcp'", "tmux", "screen -S a", "-zsh", "zsh", "ssh host",
                    "code /home/u/work/app", "/usr/local/bin/tmux new-session"]:
            self.assertIsNone(known.kind_of(cmd), cmd)


class OrphanTests(unittest.TestCase):
    def test_known_old_orphan_offered(self):
        out = run(make("python3 -m http.server 8000", 25))
        self.assertEqual([f.kind for f in out], ["offer"])
        f = out[0]
        self.assertTrue(f.key.startswith("orphans:"))
        self.assertEqual(len(f.key.split(":")[1]), 12)
        self.assertEqual(f.item["pid"], 300)
        self.assertEqual(f.item["kind"], "dev server")
        self.assertEqual(f.item["cwd"], WATCH + "/app")
        self.assertIn("command", f.item)
        self.assertIn("started", f.item)

    def test_same_at_23h_gives_nothing(self):
        self.assertEqual(run(make("python3 -m http.server 8000", 23)), [])

    def test_launchd_managed_gives_nothing(self):
        fs = make("python3 -m http.server 8000", 500)
        fs.launchd = {300}
        self.assertEqual(run(fs), [])

    def test_other_users_process_gives_nothing(self):
        self.assertEqual(run(make("python3 -m http.server 8000", 500, uid=502)), [])

    def test_process_with_a_live_parent_gives_nothing(self):
        self.assertEqual(run(make("python3 -m http.server 8000", 500, ppid=77)), [])

    def test_unknown_command_in_watched_folder_is_info(self):
        out = run(make("python demo_server.py", 30))
        self.assertEqual([f.kind for f in out], ["info"])
        self.assertIn("not recognised", out[0].why)

    def test_unknown_command_outside_watched_folder_not_listed(self):
        self.assertEqual(run(make("python demo_server.py", 30, cwd="/tmp/elsewhere")), [])

    def test_multiplexers_shells_editors_never_offered(self):
        for cmd in ["tmux new-session -s x", "tmux", "screen", "zsh", "ssh host", "code",
                    "tmux new-session 'npx foo-mcp'"]:
            out = run(make(cmd, 500))
            self.assertNotIn("offer", [f.kind for f in out], cmd)
            self.assertEqual(out, [], cmd)

    def test_ordinary_chrome_never_listed(self):
        cmd = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
        self.assertEqual(run(make(cmd, 500, cwd="/")), [])

    def test_failed_ps_is_unchecked(self):
        fs = make("python3 -m http.server 8000")
        fs.fail["ps"] = "ps broke"
        self.assertEqual([f.kind for f in run(fs)], ["unchecked"])

    def test_failed_launchd_probe_never_offers(self):
        fs = make("python3 -m http.server 8000", 500)
        fs.fail["launchd_pids"] = "launchctl broke"
        self.assertEqual([f.kind for f in run(fs)], ["unchecked"])


if __name__ == "__main__":
    unittest.main()
