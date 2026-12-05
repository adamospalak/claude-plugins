import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from orch import cli  # noqa: E402

SKILLS = ROOT / "skills"
# skill dir -> (output file, orch commands its body must name)
EXPECT = {
    "intake": ("intake.md", ["orch\" new", "orch\" check intake"]),
    "shape": ("design.md", ["orch\" check design", "orch\" approval request", "--scope design"]),
}
FORBIDDEN = ("Studio" + "Kalapso", "EL" + "VIS", "regi" + "stry", "la" + "nes", "/Us" + "ers/", "~/")
CALL = re.compile(r"scripts/orch\"?\s+([a-z]+)")


def split(name):
    text = (SKILLS / name / "SKILL.md").read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, "%s/SKILL.md has no frontmatter" % name
    fm = {}
    for line in m.group(1).split("\n"):
        if ":" in line and not line.startswith(" "):
            k, v = line.split(":", 1)
            fm[k.strip()] = v.strip().strip('"')
    return fm, m.group(2)


def subcommands():
    parser = cli._build()
    for action in parser._actions:
        if getattr(action, "choices", None) and isinstance(action.choices, dict):
            return set(action.choices)
    return set()


def files(name):
    return [p for p in (SKILLS / name).rglob("*") if p.is_file()]


class SkillsIntakeShape(unittest.TestCase):
    def test_frontmatter(self):
        for name in EXPECT:
            fm, _ = split(name)
            self.assertEqual(fm.get("name"), name)
            desc = fm.get("description", "")
            self.assertTrue(desc.startswith("Use when"), name)
            self.assertLess(len(desc), 300, name)

    def test_no_em_dash_or_private_words(self):
        for name in EXPECT:
            for p in files(name):
                text = p.read_text(encoding="utf-8")
                self.assertNotIn(chr(8212), text, str(p))
                for word in FORBIDDEN:
                    self.assertNotIn(word, text, "%s in %s" % (word, p))

    def test_skill_text_says_the_user(self):
        text = " ".join(p.read_text(encoding="utf-8") for n in EXPECT for p in files(n))
        self.assertIn("the user", text)

    def test_body_names_output_and_commands(self):
        for name, (out, cmds) in EXPECT.items():
            _, body = split(name)
            self.assertIn(out, body, name)
            for c in cmds:
                self.assertIn(c, body, "%s lacks %s" % (name, c))
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/orch", body, name)
            self.assertLess(len(body.splitlines()), 160, name)

    def test_named_subcommands_exist(self):
        known = subcommands()
        self.assertIn("check", known)
        for name in EXPECT:
            for p in files(name):
                for cmd in CALL.findall(p.read_text(encoding="utf-8")):
                    self.assertIn(cmd, known, "%s names orch %s" % (p, cmd))

    def test_intake_sizes_and_small_end(self):
        _, body = split("intake")
        for word in ("small", "medium", "large", "BUILD-LOG.md", "AskUserQuestion",
                     "PushNotification", "out: "):
            self.assertIn(word, body)

    def test_shape_research_tags_and_widths(self):
        _, body = split("shape")
        for word in ("FOUND", "INFERRED", "SELF", "orchestration:reader",
                     "orchestration:reviewer", "/deep-research", "AskUserQuestion"):
            self.assertIn(word, body)


if __name__ == "__main__":
    unittest.main()
