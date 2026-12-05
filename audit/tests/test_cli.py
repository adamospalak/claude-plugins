from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))

from lib import config  # noqa: E402

AUDIT = str(PLUGIN / "scripts" / "audit")

# Built from parts so this file does not match its own scan.
FORBIDDEN = ["KALA" + "PSO", "Studio" + "Kalapso", "/Us" + "ers/", "EL" + "VIS"]


def run_audit(*args: str, env: dict | None = None, cwd: str | None = None):
    full = dict(os.environ)
    full["PYTHONDONTWRITEBYTECODE"] = "1"
    if env:
        full.update(env)
    return subprocess.run([sys.executable, AUDIT] + list(args), capture_output=True,
                          text=True, env=full, cwd=cwd, timeout=60)


class CliTest(unittest.TestCase):
    def test_help_lists_subcommands(self):
        out = run_audit("--help")
        self.assertEqual(out.returncode, 0, out.stderr)
        for name in ("usage", "estimate", "compare", "meter-tap"):
            self.assertIn(name, out.stdout)

    def test_unknown_subcommand_is_usage_error(self):
        out = run_audit("no-such-command")
        self.assertEqual(out.returncode, 2)

    def test_config_dir_honours_env(self):
        old = os.environ.get("CLAUDE_CONFIG_DIR")
        os.environ["CLAUDE_CONFIG_DIR"] = "/tmp/x"
        try:
            self.assertEqual(config.config_dir(), Path("/tmp/x"))
        finally:
            if old is None:
                del os.environ["CLAUDE_CONFIG_DIR"]
            else:
                os.environ["CLAUDE_CONFIG_DIR"] = old

    def test_config_dir_default(self):
        old = os.environ.pop("CLAUDE_CONFIG_DIR", None)
        try:
            self.assertEqual(config.config_dir(), Path.home() / ".claude")
        finally:
            if old is not None:
                os.environ["CLAUDE_CONFIG_DIR"] = old

    def test_plugin_data_dir_honours_env(self):
        old = os.environ.get("CLAUDE_PLUGIN_DATA")
        os.environ["CLAUDE_PLUGIN_DATA"] = "/tmp/audit-data"
        try:
            self.assertEqual(config.plugin_data_dir(), Path("/tmp/audit-data"))
        finally:
            if old is None:
                del os.environ["CLAUDE_PLUGIN_DATA"]
            else:
                os.environ["CLAUDE_PLUGIN_DATA"] = old

    def test_no_kalapso_strings(self):
        hits = []
        for path in PLUGIN.rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            for word in FORBIDDEN:
                if word in text:
                    hits.append("%s: %s" % (path.relative_to(PLUGIN), word))
        self.assertEqual(hits, [])

    def test_no_hooks(self):
        self.assertFalse((PLUGIN / "hooks").exists())


if __name__ == "__main__":
    unittest.main()
