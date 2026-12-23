"""Task 9: health finding records, mutes, privacy and sending. All paths are temp dirs; the private word is made up."""
from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agent_health import report, settings, store  # noqa: E402
from agent_health.actions import Result  # noqa: E402
from agent_health.model import Finding  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "health"
WORD = "Zorbex"


def load_cli():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("health_cli_store", str(SCRIPT))
    spec = importlib.util.spec_from_loader("health_cli_store", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.work = self.tmp / "work"
        self.work.mkdir()
        env = mock.patch.dict(os.environ, {"AGENT_HEALTH_HOME": str(self.home)})
        env.start()
        self.addCleanup(env.stop)
        self.cfg = settings.defaults()
        self.cfg["private_folders"] = []
        self.cfg["private_words"] = []

    def tearDown(self):
        for root, dirs, _ in os.walk(str(self.tmp)):
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), 0o700)
                except OSError:
                    pass
        self._tmp.cleanup()

    def folder(self, *parts):
        p = self.work.joinpath(*parts)
        p.mkdir(parents=True, exist_ok=True)
        return str(p)

    def finding(self, key="worktrees:a", path=None, check="worktrees", **item):
        path = self.folder("repo", "a") if path is None else path
        return Finding(check, key, "offer", "Merged worktree a", why="merged into main", path=path,
                       size_bytes=1024, age_days=20.0, item=dict(item) or {"path": path})

    def rep(self, *fs, rid="20260101T120000Z"):
        return report.Report(rid, "2026-01-01T12:00:00+00:00", list(fs))

    def recs(self):
        return store.records_all()

    def outbox(self):
        d = self.home / "records" / "outbox"
        return sorted(p.name for p in d.glob("*.json")) if d.is_dir() else []


class Records(Base):
    def test_same_report_twice_writes_nothing_new(self):
        r = self.rep(self.finding())
        self.assertEqual(store.sync(r, self.cfg), 1)
        self.assertEqual(store.sync(r, self.cfg), 0)
        self.assertEqual(len(self.recs()), 1)
        self.assertEqual(self.recs()[0]["body"]["state"], "open")

    def test_records_go_to_home_records_never_a_watched_repo(self):
        repo = self.folder("watched")
        os.makedirs(os.path.join(repo, ".git"))
        store.sync(self.rep(self.finding(path=repo)), self.cfg)
        self.assertEqual(len(list((self.home / "records" / "health_finding").glob("*.json"))), 1)
        self.assertFalse(os.path.exists(os.path.join(repo, ".records")))
        self.assertFalse((self.work / ".records").exists())

    def test_gone_writes_one_linked_record(self):
        store.sync(self.rep(self.finding()), self.cfg)
        self.assertEqual(store.sync(self.rep(), self.cfg), 1)
        self.assertEqual(store.sync(self.rep(), self.cfg), 0)
        first, gone = self.recs()
        self.assertEqual(gone["body"]["state"], "gone")
        self.assertEqual(gone["links"], [first["id"]])

    def test_unchecked_check_does_not_mark_its_items_gone(self):
        store.sync(self.rep(self.finding()), self.cfg)
        u = Finding("worktrees", "worktrees:unchecked", "unchecked", "could not be checked")
        self.assertEqual(store.sync(self.rep(u), self.cfg), 0)

    def test_cleaned_writes_undo_line_linked(self):
        f = self.finding()
        store.sync(self.rep(f), self.cfg)
        store.cleaned(Result(f.key, True, "moved", "git worktree move x y"), f, self.cfg)
        first, done = self.recs()
        self.assertEqual(done["body"]["state"], "cleaned")
        self.assertEqual(done["body"]["undo"], "git worktree move x y")
        self.assertEqual(done["links"], [first["id"]])

    def test_cleaned_skips_items_not_done(self):
        f = self.finding()
        store.cleaned(Result(f.key, False, "already gone", ""), f, self.cfg)
        self.assertEqual(self.recs(), [])

    def test_records_are_never_rewritten(self):
        f = self.finding()
        store.sync(self.rep(f), self.cfg)
        p = next((self.home / "records" / "health_finding").glob("*.json"))
        before = p.read_bytes()
        store.mute(f.key, "kept on purpose", self.cfg)
        store.sync(self.rep(), self.cfg)
        self.assertEqual(p.read_bytes(), before)

    def test_mute_writes_one_linked_record_and_stays_muted(self):
        f = self.finding()
        store.sync(self.rep(f), self.cfg)
        self.assertTrue(store.mute(f.key, "kept on purpose", self.cfg))
        first, muted = self.recs()
        self.assertEqual(muted["body"]["state"], "muted")
        self.assertEqual(muted["body"]["mute_why"], "kept on purpose")
        self.assertEqual(muted["links"], [first["id"]])
        self.assertEqual(store.sync(self.rep(f), self.cfg), 0)
        self.assertIn(f.key, store.muted_keys())

    def test_mute_from_latest_report_when_no_record_yet(self):
        f = self.finding()
        report.save(self.rep(f))
        self.assertTrue(store.mute(f.key, "kept", self.cfg))
        self.assertEqual([r["body"]["state"] for r in self.recs()], ["muted"])

    def test_mute_matching_nothing_is_reported(self):
        self.assertFalse(store.mute("worktrees:nope", "why", self.cfg))
        self.assertEqual(self.recs(), [])

    def test_mute_without_reason_exits_2(self):
        cli = load_cli()
        err = io.StringIO()
        with redirect_stderr(err), redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["mute", "worktrees:a"], cfg=self.cfg), 2)
            self.assertEqual(cli.main(["mute", "worktrees:a", "--why", "  "], cfg=self.cfg), 2)
        self.assertEqual(self.recs(), [])

    def test_cli_mute_matching_nothing_says_so(self):
        cli = load_cli()
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            code = cli.main(["mute", "worktrees:nope", "--why", "kept"], cfg=self.cfg)
        self.assertEqual(code, 1)
        self.assertIn("no finding matches", out.getvalue())

    def test_cli_mute_writes_record(self):
        f = self.finding()
        store.sync(self.rep(f), self.cfg)
        cli = load_cli()
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["mute", f.key, "--why", "kept"], cfg=self.cfg), 0)
        self.assertEqual(self.recs()[-1]["body"]["state"], "muted")


class Privacy(Base):
    def test_plain_finding_is_private(self):
        self.assertEqual(store.sensitivity(self.finding(), self.cfg), "private")

    def test_marked_repo_is_restricted(self):
        repo = self.folder("marked")
        os.makedirs(os.path.join(repo, ".claude"))
        with open(os.path.join(repo, ".claude", "orchestration.json"), "w") as fh:
            json.dump({"sensitivity": "restricted"}, fh)
        f = self.finding(path=repo, repo=repo)
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_path_under_private_folder_is_restricted(self):
        secret = self.folder("secret")
        self.cfg["private_folders"] = [secret]
        f = self.finding(path=self.folder("secret", "a b"))
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_sibling_with_same_prefix_is_not_under_private_folder(self):
        self.cfg["private_folders"] = [self.folder("secret")]
        f = self.finding(path=self.folder("secretive"))
        self.assertEqual(store.sensitivity(f, self.cfg), "private")

    def test_cwd_under_private_folder_is_restricted(self):
        secret = self.folder("secret")
        self.cfg["private_folders"] = [secret]
        f = Finding("orphans", "orphans:1", "offer", "Old server", path="",
                    item={"pid": 1, "cwd": os.path.join(secret, "app"), "command": "node x.js"})
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_command_naming_private_folder_is_restricted(self):
        secret = self.folder("secret")
        self.cfg["private_folders"] = [secret]
        f = Finding("orphans", "orphans:1", "offer", "Old server", path="",
                    item={"pid": 1, "cwd": self.folder("open"), "command": "node %s/srv.js" % secret})
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_private_word_any_case_in_text(self):
        self.cfg["private_words"] = [WORD]
        f = self.finding()
        f.title = "Merged worktree zorBEX fix"
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_private_word_as_path_part(self):
        self.cfg["private_words"] = [WORD.lower()]
        f = self.finding(path=self.folder("x", "ZORBEX", "y"))
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_private_word_in_item_command(self):
        self.cfg["private_words"] = [WORD]
        f = Finding("orphans", "orphans:1", "offer", "Old server", path="",
                    item={"pid": 1, "cwd": self.folder("open"), "command": "python3 serve.py --site zorbex"})
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_private_word_matches_whole_word_only(self):
        self.cfg["private_words"] = [WORD]
        f = self.finding(path=self.folder("zorbexian"))
        f.title = "unzorbex"
        self.assertEqual(store.sensitivity(f, self.cfg), "private")

    def test_unreadable_folder_is_restricted(self):
        locked = self.folder("locked")
        os.chmod(locked, 0)
        if os.access(locked, os.R_OK):
            self.skipTest("running as a user that reads every folder")
        self.assertEqual(store.sensitivity(self.finding(path=locked), self.cfg), "restricted")

    def test_missing_folder_is_restricted(self):
        f = self.finding(path=str(self.work / "not-there"))
        self.assertEqual(store.sensitivity(f, self.cfg), "restricted")

    def test_restricted_record_never_enters_outbox(self):
        self.cfg["private_words"] = [WORD]
        f = self.finding(key="worktrees:z", path=self.folder("zorbex"))
        store.sync(self.rep(f, self.finding()), self.cfg)
        sens = sorted(r["sensitivity"] for r in self.recs())
        self.assertEqual(sens, ["private", "restricted"])
        # fails if write_record's outbox guard (`if rec["sensitivity"] != "restricted":`) is removed
        self.assertEqual(len(self.outbox()), 1)


class Send(Base):
    def fake_command(self, code=0):
        log = self.tmp / "sent.log"
        script = self.tmp / "fake_send.py"
        script.write_text("import sys\nwith open(%r, 'a') as f:\n    f.write(sys.stdin.read() + '\\n---\\n')\n"
                          "sys.exit(%d)\n" % (str(log), code))
        return [sys.executable, str(script)], log

    def test_send_does_nothing_while_private_lists_unanswered(self):
        argv, log = self.fake_command()
        for unset in ("private_folders", "private_words"):
            cfg = dict(self.cfg, send_command=argv)
            store.sync(self.rep(self.finding(key="worktrees:" + unset)), cfg)
            cfg[unset] = None
            before = self.outbox()
            self.assertIsNotNone(store.send_blocked(cfg))
            self.assertEqual(store.send(cfg), 0)
            self.assertFalse(log.exists())
            self.assertEqual(self.outbox(), before)
            self.assertTrue(before)

    def test_cli_send_unanswered_exits_0_with_message(self):
        argv, log = self.fake_command()
        store.sync(self.rep(self.finding()), self.cfg)
        cli = load_cli()
        out = io.StringIO()
        cfg = dict(self.cfg, send_command=argv, private_words=None)
        with redirect_stdout(out):
            self.assertEqual(cli.main(["send"], cfg=cfg), 0)
        self.assertIn("keep-private", out.getvalue())
        self.assertFalse(log.exists())

    def test_no_send_command_sends_nothing(self):
        store.sync(self.rep(self.finding()), self.cfg)
        self.assertEqual(store.send(self.cfg), 0)
        self.assertEqual(len(self.outbox()), 1)

    def test_send_hands_each_record_on_stdin_and_moves_it_to_sent(self):
        argv, log = self.fake_command()
        store.sync(self.rep(self.finding(), self.finding(key="worktrees:b", path=self.folder("b"))), self.cfg)
        cfg = dict(self.cfg, send_command=argv)
        self.assertEqual(store.send(cfg), 2)
        self.assertEqual(self.outbox(), [])
        sent = self.home / "records" / "outbox" / "sent"
        self.assertEqual(len(list(sent.glob("*.json"))), 2)
        chunks = [c for c in log.read_text().split("\n---\n") if c.strip()]
        self.assertEqual(len(chunks), 2)
        self.assertEqual(json.loads(chunks[0])["type"], "health_finding")

    def test_failed_send_stays_queued(self):
        argv, log = self.fake_command(code=1)
        store.sync(self.rep(self.finding()), self.cfg)
        self.assertEqual(store.send(dict(self.cfg, send_command=argv)), 0)
        self.assertTrue(log.exists())
        self.assertEqual(len(self.outbox()), 1)

    def test_restricted_record_never_reaches_send_command(self):
        argv, log = self.fake_command()
        self.cfg["private_words"] = [WORD]
        f_secret = self.finding(key="worktrees:z", path=self.folder("zorbex"))
        store.sync(self.rep(f_secret, self.finding()), self.cfg)
        # a record queued while the word was not yet listed: plant it in the outbox as a private one
        cfg_before = dict(self.cfg, private_words=[])
        late = self.finding(key="worktrees:late", path=self.folder("late"))
        late.why = "touches zorbex data"
        store.sync(self.rep(late, f_secret, self.finding()), cfg_before)
        self.assertEqual(len(self.outbox()), 2)
        self.assertEqual(store.send(dict(self.cfg, send_command=argv)), 1)
        text = log.read_text()
        # fails if send's re-check line (`if _restricted_now(rec, cfg):`) is removed
        self.assertNotIn("zorbex", text.lower())
        self.assertEqual(text.count('"type": "health_finding"'), 1)

    def test_bad_send_command_sends_nothing(self):
        store.sync(self.rep(self.finding()), self.cfg)
        self.assertEqual(store.send(dict(self.cfg, send_command="echo hi")), 0)
        self.assertEqual(len(self.outbox()), 1)


if __name__ == "__main__":
    unittest.main()
