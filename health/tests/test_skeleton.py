from __future__ import annotations

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parent
CLI = PLUGIN / "scripts" / "health"
SUBS = ["check", "checks", "ask", "clean", "mute", "setup", "weekly", "send", "history", "demo"]
BANNED = [r"\brm\b", r"shutil\.rmtree", r"os\.remove", r"os\.unlink", r"git worktree prune",
          r"git worktree remove", r"kill -9", r"SIGKILL", r"killpg", r"pkill", r"killall"]


def run(*args):
    return subprocess.run([sys.executable, str(CLI)] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True)


class Skeleton(unittest.TestCase):
    def test_help_lists_subcommands(self):
        r = run("--help")
        self.assertEqual(r.returncode, 0)
        for s in SUBS:
            self.assertIn(s, r.stdout)

    def test_unknown_subcommand_exits_2(self):
        self.assertEqual(run("frobnicate").returncode, 2)

    def test_vendored_library_matches(self):
        src = REPO / "orchestration" / "lib" / "orch"
        if not src.is_dir():
            self.skipTest("orchestration folder not present")
        for name in ("__init__.py", "config.py", "records.py"):
            self.assertEqual((PLUGIN / "vendor" / "orch" / name).read_bytes(),
                             (src / name).read_bytes(), name)

    def test_no_destructive_calls(self):
        hits = []
        for folder in ("lib", "hooks", "scripts"):
            for path in sorted((PLUGIN / folder).rglob("*")):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
                for n, line in enumerate(text.splitlines(), 1):
                    for pat in BANNED:
                        if re.search(pat, line):
                            hits.append("%s:%d" % (path.relative_to(PLUGIN), n))
                    if re.search(r"branch -d\b", line) and path.name != "actions.py":
                        hits.append("%s:%d" % (path.relative_to(PLUGIN), n))
        self.assertEqual(hits, [])

    def test_header_schema_allows_null(self):
        schema = json.loads((PLUGIN / "schemas" / "record-header.v1.json").read_text())
        for key in ("branch", "commit", "session_id"):
            self.assertEqual(schema["properties"][key]["type"], ["string", "null"], key)
        canon_path = REPO / "schemas" / "record-header.v1.json"
        if not canon_path.exists():
            self.skipTest("plugin copied out of its repo")
        canon = json.loads(canon_path.read_text())
        for key in ("branch", "commit", "session_id"):
            self.assertEqual(canon["properties"][key]["type"], ["string", "null"], key)


if __name__ == "__main__":
    unittest.main()
