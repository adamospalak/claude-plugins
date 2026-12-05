import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

from orch import records  # noqa: E402

GIT_ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t",
               GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com")

APPEND = ("import sys; open(sys.argv[1], 'a').write(sys.stdin.read() + '\\n--END--\\n')")


def make_repo():
    d = os.path.realpath(tempfile.mkdtemp())
    for args in (["init", "-q"], ["config", "user.name", "t"],
                 ["config", "user.email", "t@example.com"]):
        subprocess.run(["git"] + args, cwd=d, env=GIT_ENV, check=True,
                       capture_output=True)
    return d


def write_cfg(cwd, cfg):
    os.makedirs(os.path.join(cwd, ".claude"), exist_ok=True)
    with open(os.path.join(cwd, ".claude", "orchestration.json"), "w") as f:
        json.dump(cfg, f)


def sink_env(out_path, exit_code=0):
    code = APPEND + "; sys.exit(%d)" % exit_code
    return json.dumps({"s": [sys.executable, "-c", code, out_path]})


class SinkTest(unittest.TestCase):
    def setUp(self):
        self.repo = make_repo()
        self.out = os.path.join(tempfile.mkdtemp(), "sink.txt")
        os.environ.pop("CLAUDE_PLUGIN_DATA", None)

    def run_flush(self, env_value):
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_OPTION_SINKS": env_value}):
            return records.flush(self.repo)

    def test_flush_sends_and_moves_to_sent(self):
        write_cfg(self.repo, {"sink": "s"})
        rec = records.write_record("receipt", {"x": 1}, cwd=self.repo)
        self.assertEqual(self.run_flush(sink_env(self.out)), 1)
        with open(self.out) as f:
            self.assertIn(rec["id"], f.read())
        outbox = os.path.join(str(records.records_dir(self.repo)), "outbox")
        self.assertTrue(os.path.exists(os.path.join(outbox, "sent", rec["id"] + ".json")))
        self.assertFalse(os.path.exists(os.path.join(outbox, rec["id"] + ".json")))

    def test_flush_twice_sends_once(self):
        write_cfg(self.repo, {"sink": "s"})
        records.write_record("receipt", {"x": 1}, cwd=self.repo)
        env = sink_env(self.out)
        self.assertEqual(self.run_flush(env), 1)
        self.assertEqual(self.run_flush(env), 0)
        with open(self.out) as f:
            self.assertEqual(f.read().count("--END--"), 1)

    def test_failing_sink_keeps_outbox_and_never_raises(self):
        write_cfg(self.repo, {"sink": "s"})
        rec = records.write_record("receipt", {"x": 1}, cwd=self.repo)
        self.assertEqual(self.run_flush(sink_env(self.out, exit_code=1)), 0)
        outbox = os.path.join(str(records.records_dir(self.repo)), "outbox")
        self.assertTrue(os.path.exists(os.path.join(outbox, rec["id"] + ".json")))
        self.assertEqual(self.run_flush("not json {"), 0)
        self.assertEqual(self.run_flush(json.dumps({"s": ["/nonexistent-binary"]})), 0)
        self.assertTrue(os.path.exists(os.path.join(outbox, rec["id"] + ".json")))

    def test_restricted_repo_flush_sends_nothing(self):
        write_cfg(self.repo, {"sink": "s", "sensitivity": "restricted"})
        records.write_record("receipt", {"x": 1}, cwd=self.repo)
        self.assertEqual(self.run_flush(sink_env(self.out)), 0)
        self.assertFalse(os.path.exists(self.out))

    def test_plugin_declares_sinks_user_config(self):
        with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json")) as f:
            manifest = json.load(f)
        opt = manifest.get("userConfig", {}).get("sinks")
        self.assertIsInstance(opt, dict)
        self.assertEqual(opt.get("type"), "string")
        for key in ("title", "description"):
            self.assertTrue(opt.get(key), key)
        self.assertIn("argv", opt["description"])


if __name__ == "__main__":
    unittest.main()
