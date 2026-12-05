from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))

from lib import scope  # noqa: E402

AUDIT = str(PLUGIN / "scripts" / "audit")


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], check=True, capture_output=True)


def make_repo(base: Path, name: str = "repo") -> Path:
    repo = base / name
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "first")
    return repo.resolve()


def write_log(config: Path, project: str, sid: str, cwd: Path | None, age_s: float = 0) -> Path:
    d = config / "projects" / project
    d.mkdir(parents=True, exist_ok=True)
    p = d / (sid + ".jsonl")
    lines = [{"type": "summary"}]
    if cwd is not None:
        lines.append({"type": "user", "sessionId": sid, "cwd": str(cwd)})
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    set_age(p, age_s)
    return p


def set_age(p: Path, age_s: float) -> None:
    t = time.time() - age_s
    os.utime(p, (t, t))


class ScopeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name).resolve()
        self.config = self.base / "cfg"
        self.config.mkdir()
        self._old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.config)
        self.since = datetime.now(timezone.utc) - timedelta(days=7)

    def tearDown(self):
        if self._old is None:
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
        else:
            os.environ["CLAUDE_CONFIG_DIR"] = self._old
        self._tmp.cleanup()

    def test_worktree_maps_to_main_root(self):
        repo = make_repo(self.base)
        wt = self.base / "wt"
        git(repo, "worktree", "add", "-q", str(wt), "-b", "side")
        wt = wt.resolve()
        self.assertEqual(scope.main_root(wt), repo)
        self.assertEqual(scope.main_root(repo), repo)
        self.assertIn(wt, scope.worktrees(repo))

    def test_not_git_returns_none(self):
        plain = self.base / "plain"
        plain.mkdir()
        self.assertIsNone(scope.main_root(plain))

    def test_repo_scope_filters_other_projects(self):
        repo = make_repo(self.base)
        other = make_repo(self.base, "other")
        wt = self.base / "wt"
        git(repo, "worktree", "add", "-q", str(wt), "-b", "side")
        sub = repo / "sub"
        sub.mkdir()
        mine = write_log(self.config, "p1", "aaa", repo)
        in_wt = write_log(self.config, "p2", "bbb", wt.resolve())
        in_sub = write_log(self.config, "p3", "ccc", sub)
        write_log(self.config, "p4", "ddd", other)
        write_log(self.config, "p5", "eee", None)
        got = scope.session_logs("repo", repo, self.since)
        self.assertEqual(sorted(got), sorted([mine, in_wt, in_sub]))
        self.assertEqual(len(scope.session_logs("all", repo, self.since)), 5)

    def test_orphan_subagent_folder_listed(self):
        repo = make_repo(self.base)
        sub = self.config / "projects" / "p1" / "orph" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-x1.jsonl").write_text(json.dumps({"type": "user", "cwd": str(repo)}) + "\n")
        got = scope.session_logs("repo", repo, self.since)
        self.assertEqual(got, [self.config / "projects" / "p1" / "orph.jsonl"])

    def test_since_filters_old_logs(self):
        repo = make_repo(self.base)
        write_log(self.config, "p1", "old", repo, age_s=30 * 86400)
        new = write_log(self.config, "p1", "new", repo)
        self.assertEqual(scope.session_logs("repo", repo, self.since), [new])
        # a recent subagent file keeps an old main log in range
        old = write_log(self.config, "p1", "oldmain", repo, age_s=30 * 86400)
        sub = self.config / "projects" / "p1" / "oldmain" / "subagents"
        sub.mkdir(parents=True)
        (sub / "agent-a.jsonl").write_text("{}\n")
        self.assertIn(old, scope.session_logs("repo", repo, self.since))

    def test_since_from_args(self):
        now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        ns = lambda **k: argparse.Namespace(**{**dict(since=None, day=False, week=False), **k})
        self.assertEqual(scope.since_from_args(ns(), now), now - timedelta(days=7))
        self.assertEqual(scope.since_from_args(ns(day=True), now), now - timedelta(hours=24))
        a = ns()
        a.since = "2026-11-01"
        self.assertEqual(scope.since_from_args(a, now).date().isoformat(), "2026-11-01")

    def test_empty_repo_message(self):
        repo = make_repo(self.base)
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        out = subprocess.run([sys.executable, AUDIT, "usage"], capture_output=True, text=True,
                             env=env, cwd=str(repo), timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("no sessions found for this repo", out.stdout)

    def test_not_a_repo_message_and_count(self):
        plain = self.base / "plain"
        plain.mkdir()
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        out = subprocess.run([sys.executable, AUDIT, "usage"], capture_output=True, text=True,
                             env=env, cwd=str(plain), timeout=60)
        self.assertEqual(out.returncode, 0)
        self.assertIn("not a git repo: run inside one, or use --all-projects", out.stdout)
        repo = make_repo(self.base)
        write_log(self.config, "p1", "aaa", repo)
        out = subprocess.run([sys.executable, AUDIT, "usage"], capture_output=True, text=True,
                             env=env, cwd=str(repo), timeout=60)
        # the log is in scope: the report runs (its layout is test_report's business)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("no sessions found", out.stdout)


if __name__ == "__main__":
    unittest.main()
