from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SKILL = PLUGIN / "skills" / "progress" / "SKILL.md"
README = PLUGIN / "README.md"
BANNED = [r"Stu" + "dio" + "Kalapso", r"\bEL" + r"VIS\b", r"\bla" + r"nes?\b", r"\bregi" + r"stry\b", "/Us" + "ers/",
          "Ad" + "am"]


class SkillLint(unittest.TestCase):
    def setUp(self):
        self.text = SKILL.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---\n(.*)$", self.text, re.S)
        self.assertTrue(m, "no frontmatter")
        self.fm = dict(l.split(":", 1) for l in m.group(1).split("\n") if ":" in l)
        self.body = m.group(2)

    def test_frontmatter(self):
        self.assertEqual(self.fm["name"].strip(), "progress")
        desc = self.fm["description"].strip()
        self.assertTrue(desc.startswith("Use when"))
        for phrase in ("progress bar", "how far along", "how much is left"):
            self.assertIn(phrase, desc)

    def test_body_names_the_contract(self):
        for word in ("open_your_steps", "open_agent_steps", "progress count", "progress render",
                     "never edits", "CLAUDE_PLUGIN_ROOT", "supplied"):
            self.assertIn(word, self.body)
        self.assertNotIn("open_adam_steps", self.body)

    def test_scripts_named_exist(self):
        self.assertTrue((PLUGIN / "scripts" / "progress").is_file())

    def test_no_banned_terms_or_em_dashes(self):
        for p in (SKILL, README):
            t = p.read_text(encoding="utf-8")
            self.assertNotIn("\u2014", t, p.name)
            for pat in BANNED:
                self.assertIsNone(re.search(pat, t), "%s: %s" % (p.name, pat))

    def test_readme_exists_and_compares_builtins(self):
        t = README.read_text(encoding="utf-8")
        self.assertIn("/usage", t)
        self.assertIn("progress", t)


if __name__ == "__main__":
    unittest.main()
