import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

from orch import records  # noqa: E402

GIT_ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="t",
               GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.com")


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com",
                    "-c", "commit.gpgsign=false"] + list(args),
                   cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


def make_repo(commit=True):
    d = os.path.realpath(tempfile.mkdtemp())
    git(d, "init", "-q")
    git(d, "config", "user.name", "t")
    git(d, "config", "user.email", "t@example.com")
    if commit:
        with open(os.path.join(d, "a.txt"), "w") as f:
            f.write("a")
        git(d, "add", "a.txt")
        git(d, "commit", "-q", "-m", "init")
    return d


def write_cfg(cwd, cfg):
    os.makedirs(os.path.join(cwd, ".claude"), exist_ok=True)
    with open(os.path.join(cwd, ".claude", "orchestration.json"), "w") as f:
        json.dump(cfg, f)


class RecordsTest(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_OPTION_SINKS": ""})
        self.env.start()
        os.environ.pop("CLAUDE_PLUGIN_DATA", None)

    def tearDown(self):
        self.env.stop()

    def test_write_then_read_roundtrip(self):
        repo = make_repo()
        rec = records.write_record("receipt", {"x": 1}, cwd=repo, session_id="s1",
                                   links=["abc"])
        for key in ("type", "header_version", "body_version", "id", "time",
                    "producer", "host", "repo", "branch", "commit", "session_id",
                    "sensitivity", "links", "body"):
            self.assertIn(key, rec)
        self.assertEqual(rec["header_version"], 1)
        self.assertTrue(rec["producer"].startswith("orchestration/"))
        self.assertEqual(rec["links"], ["abc"])
        self.assertIsNotNone(rec["commit"])
        got = records.read_records("receipt", repo)
        self.assertEqual(got, [rec])
        self.assertTrue(os.path.exists(
            os.path.join(repo, ".records", "receipt", rec["id"] + ".json")))

    def test_record_file_is_never_rewritten(self):
        repo = make_repo()
        with mock.patch.object(records, "uuid7", return_value="fixed-id"):
            records.write_record("receipt", {"x": 1}, cwd=repo)
            with self.assertRaises(FileExistsError):
                records.write_record("receipt", {"x": 2}, cwd=repo)
        self.assertEqual(records.read_records("receipt", repo)[0]["body"], {"x": 1})

    def test_unknown_type_rejected(self):
        with self.assertRaises(ValueError):
            records.write_record("bogus", {}, cwd=make_repo())

    def test_worktree_writes_to_main_root(self):
        repo = make_repo()
        wt = os.path.join(os.path.realpath(tempfile.mkdtemp()), "wt")
        git(repo, "worktree", "add", "-q", wt)
        self.assertEqual(records.repo_root(wt), repo)
        rec = records.write_record("message", {"m": 1}, cwd=wt)
        self.assertTrue(os.path.exists(
            os.path.join(repo, ".records", "message", rec["id"] + ".json")))
        self.assertFalse(os.path.exists(os.path.join(wt, ".records")))

    def test_repo_without_commits_still_has_root(self):
        repo = make_repo(commit=False)
        self.assertEqual(records.repo_root(repo), repo)
        rec = records.write_record("message", {}, cwd=repo)
        self.assertIsNone(rec["commit"])

    def test_not_a_git_repo_uses_plugin_data(self):
        plain = os.path.realpath(tempfile.mkdtemp())
        data = os.path.realpath(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_DATA": data}):
            self.assertIsNone(records.repo_root(plain))
            rec = records.write_record("message", {"m": 1}, cwd=plain)
            d = str(records.records_dir(plain))
        self.assertTrue(d.startswith(data))
        self.assertTrue(os.path.exists(os.path.join(d, "message", rec["id"] + ".json")))
        self.assertFalse(os.path.exists(os.path.join(plain, ".records")))

    def test_not_a_git_repo_falls_back_to_cache(self):
        plain = os.path.realpath(tempfile.mkdtemp())
        home = os.path.realpath(tempfile.mkdtemp())
        with mock.patch.dict(os.environ, {"HOME": home}):
            d = str(records.records_dir(plain))
        self.assertTrue(d.startswith(os.path.join(home, ".cache", "orchestration")))

    def test_exclude_added_once(self):
        repo = make_repo()
        records.write_record("message", {}, cwd=repo)
        records.write_record("message", {}, cwd=repo)
        records.records_dir(repo)
        with open(os.path.join(repo, ".git", "info", "exclude")) as f:
            lines = [ln.strip() for ln in f.read().splitlines()]
        self.assertEqual(lines.count(".records/"), 1)

    def test_restricted_repo_never_queues_outbox(self):
        repo = make_repo()
        write_cfg(repo, {"sensitivity": "restricted", "sink": "prism"})
        rec = records.write_record("message", {}, cwd=repo)
        self.assertEqual(rec["sensitivity"], "restricted")
        outbox = os.path.join(repo, ".records", "outbox")
        self.assertEqual(os.listdir(outbox) if os.path.isdir(outbox) else [], [])

    def test_normal_repo_queues_outbox_copy(self):
        repo = make_repo()
        rec = records.write_record("message", {}, cwd=repo)
        self.assertTrue(os.path.exists(
            os.path.join(repo, ".records", "outbox", rec["id"] + ".json")))

    def test_uuid7_sorts_by_time(self):
        a = records.uuid7()
        time.sleep(0.01)
        b = records.uuid7()
        self.assertLess(a, b)
        self.assertEqual(a[14], "7")
        ids = [records.uuid7() for _ in range(200)]
        self.assertEqual(ids, sorted(ids))

    def test_flush_without_sink_returns_zero(self):
        repo = make_repo()
        records.write_record("message", {}, cwd=repo)
        self.assertEqual(records.flush(repo), 0)

    def test_flush_sends_through_sink_and_moves_to_sent(self):
        repo = make_repo()
        write_cfg(repo, {"sink": "cat"})
        rec = records.write_record("message", {}, cwd=repo)
        sinks = json.dumps({"cat": ["cat"]})
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_OPTION_SINKS": sinks}):
            self.assertEqual(records.flush(repo), 1)
            self.assertEqual(records.flush(repo), 0)
        sent = os.path.join(repo, ".records", "outbox", "sent", rec["id"] + ".json")
        self.assertTrue(os.path.exists(sent))

    def test_flush_failing_sink_keeps_pending_and_never_raises(self):
        repo = make_repo()
        write_cfg(repo, {"sink": "bad"})
        rec = records.write_record("message", {}, cwd=repo)
        sinks = json.dumps({"bad": ["false"]})
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_OPTION_SINKS": sinks}):
            self.assertEqual(records.flush(repo), 0)
        self.assertTrue(os.path.exists(
            os.path.join(repo, ".records", "outbox", rec["id"] + ".json")))

    def test_producer_override(self):
        repo = make_repo()
        rec = records.write_record("audit_result", {}, cwd=repo, producer="audit/0.1")
        self.assertEqual(rec["producer"], "audit/0.1")
        rec2 = records.write_record("message", {}, cwd=repo)
        self.assertTrue(rec2["producer"].startswith("orchestration/"))

    def test_sensitivity_override_restricted_skips_outbox(self):
        repo = make_repo()
        rec = records.write_record("message", {}, cwd=repo, sensitivity="restricted")
        self.assertEqual(rec["sensitivity"], "restricted")
        self.assertFalse(os.path.exists(
            os.path.join(repo, ".records", "outbox", rec["id"] + ".json")))
        with self.assertRaises(ValueError):
            records.write_record("message", {}, cwd=repo, sensitivity="secret")

    def test_root_override_writes_there_not_repo(self):
        repo = make_repo()
        other = tempfile.mkdtemp()
        rec = records.write_record("message", {"k": 1}, cwd=repo, root=Path(other))
        self.assertTrue(os.path.exists(os.path.join(other, "message", rec["id"] + ".json")))
        self.assertTrue(os.path.exists(os.path.join(other, "outbox", rec["id"] + ".json")))
        self.assertFalse(os.path.exists(os.path.join(repo, ".records")))
        self.assertFalse(os.path.exists(os.path.join(repo, ".claude")))
        self.assertEqual(records.read_records("message", repo, root=Path(other)), [rec])
        self.assertEqual(records.read_records("message", repo, root=Path(other) / "nope"), [])

    def test_write_record_leaves_no_config_file(self):
        repo = make_repo()
        records.write_record("message", {}, cwd=repo)
        self.assertFalse(os.path.exists(os.path.join(repo, ".claude", "orchestration.json")))


if __name__ == "__main__":
    unittest.main()
