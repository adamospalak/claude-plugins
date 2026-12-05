import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from orch import receipt  # noqa: E402

AGENTS = ROOT / "agents"
TOOLS = {
    "worker": ["Read", "Write", "Edit", "Bash", "Glob", "Grep"],
    "reader": ["Read", "Glob", "Grep", "WebFetch", "WebSearch"],
    "reviewer": ["Read", "Glob", "Grep", "Bash"],
}
FORBIDDEN = ("hooks", "mcpServers", "permissionMode")


def frontmatter(name):
    text = (AGENTS / (name + ".md")).read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, "%s.md has no frontmatter" % name
    fm = {}
    for line in m.group(1).split("\n"):
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip()
    return fm


class AgentsLint(unittest.TestCase):
    def test_agents_have_no_hooks_or_permission_mode(self):
        for name in TOOLS:
            fm = frontmatter(name)
            for key in FORBIDDEN:
                self.assertNotIn(key, fm, "%s has %s" % (name, key))
            text = (AGENTS / (name + ".md")).read_text(encoding="utf-8")
            self.assertNotIn(chr(8212), text)

    def test_agents_name_and_tools(self):
        for name, tools in TOOLS.items():
            fm = frontmatter(name)
            self.assertEqual(fm.get("name"), name)
            self.assertTrue(fm.get("description", "").startswith("Use when"), name)
            self.assertEqual([t.strip() for t in fm.get("tools", "").split(",")], tools)

    def test_worker_example_receipt_parses(self):
        text = (AGENTS / "worker.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```\n(STATE.*?)```", text, re.S)
        self.assertEqual(len(blocks), 1)
        rec = receipt.parse(blocks[0])
        self.assertEqual(rec.get("STATE"), "COMPLETE")
        self.assertEqual(receipt.check(rec, {}, "/nonexistent-cwd"), [])


if __name__ == "__main__":
    unittest.main()
