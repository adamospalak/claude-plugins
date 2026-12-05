"""Lint the closeout, status and setup skills."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = ROOT / "skills"
CLI = ROOT / "lib" / "orch" / "cli.py"

# skill -> (words the body must name for its output, orch subcommands it must run)
EXPECT = {
    "closeout": (["closeout.md", "docs/jobs/BUILD-LOG.md", "plan.md"], ["verdict", "release", "check"]),
    "status": (["writes nothing"], ["status"]),
    "setup": (["never edits", "showClearContextOnPlanAccept"], []),
}
SK = "Studio" + "Kalapso"
EV = "EL" + "VIS"
LN = "la" + "ne"
RG = "regi" + "stry"
UD = "/Us" + "ers/"
BANNED = [SK, r"\b" + EV + r"\b", r"\b" + LN + r"s?\b", r"\b" + RG + r"\b", UD]


def cli_subcommands():
    text = CLI.read_text(encoding="utf-8")
    return set(re.findall(r'add\("([a-z]+)"', text))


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


def skill_files(name):
    return [p for p in (SKILLS / name).rglob("*.md")]


def named_subcommands(text):
    found = re.findall(r'scripts/orch"?\s+([a-z]+)', text)
    found += re.findall(r"`orch ([a-z]+)", text)
    return set(found)


class SkillsCloseoutStatusSetup(unittest.TestCase):
    def test_frontmatter(self):
        for name in EXPECT:
            fm, _ = split(name)
            self.assertEqual(fm.get("name"), name)
            desc = fm.get("description", "")
            self.assertTrue(desc.startswith("Use when"), name)
            self.assertLess(len(desc), 300, name)

    def test_skill_text_says_the_user(self):
        text = " ".join(p.read_text(encoding="utf-8") for n in EXPECT for p in skill_files(n))
        self.assertIn("the user", text)

    def test_body_short_and_plain(self):
        for name in EXPECT:
            _, body = split(name)
            self.assertLessEqual(len(body.splitlines()), 150, name)
            for p in skill_files(name):
                text = p.read_text(encoding="utf-8")
                self.assertNotIn(chr(8212), text, str(p))
                for pat in BANNED:
                    self.assertIsNone(re.search(pat, text), "%s has %s" % (p, pat))

    def test_names_output_and_runs_subcommands(self):
        for name, (outputs, subs) in EXPECT.items():
            _, body = split(name)
            for word in outputs:
                self.assertIn(word, body, "%s misses %s" % (name, word))
            for sub in subs:
                self.assertIn('"${CLAUDE_PLUGIN_ROOT}/scripts/orch" ' + sub, body, "%s misses orch %s" % (name, sub))

    def test_every_named_subcommand_exists(self):
        real = cli_subcommands()
        self.assertIn("status", real)
        for name in EXPECT:
            for p in skill_files(name):
                for sub in named_subcommands(p.read_text(encoding="utf-8")):
                    self.assertIn(sub, real, "%s names orch %s" % (p, sub))

    def test_checks_job_folder_first(self):
        for name in ("closeout", "status"):
            _, body = split(name)
            self.assertIn("docs/jobs/", body, name)
            self.assertRegex(body, r"(?i)offer to run", name)

    def test_setup_never_writes_settings(self):
        for p in skill_files("setup"):
            text = p.read_text(encoding="utf-8")
            for line in text.splitlines():
                low = line.lower()
                if "settings" in low or "orchestration.json" in low:
                    self.assertIsNone(re.search(r"\b(Edit|Write)\b tool|cat >|echo .*>|jq .*>|\btee\b", line),
                                      "%s: %s" % (p, line))
        _, body = split("setup")
        self.assertRegex(body, r"(?i)never edits? (any|a) settings file")


if __name__ == "__main__":
    unittest.main()
