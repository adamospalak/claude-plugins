"""Lint for the plan, build and verify skills (PLAN Task 10)."""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "lib"))

from orch import cli  # noqa: E402

SKILLS = ROOT / "skills"
# skill -> (output file it names, orch subcommands it must run)
EXPECT = {
    "plan": ("plan.md", ["check plan", "approval request", "brief"]),
    "build": ("verify.md", ["claim", "receipt", "verdict", "progress"]),
    "verify": ("verify.md", ["check verify"]),
}
BANNED = ("Studio" + "Kalapso", "EL" + "VIS", "la" + "nes", "regi" + "stry", "/Us" + "ers/", "~/")
ORCH_CALL = re.compile(r'scripts/orch"?\s+([a-z]+)')
PLAN_TEXT = ("Run the orchestration:build skill on docs/jobs/<job-id>/plan.md. "
             "Do not re-plan.")


def subcommands():
    parser = cli._build()
    for action in parser._actions:
        if getattr(action, "choices", None) and isinstance(action.choices, dict):
            return set(action.choices)
    return set()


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


def all_text(name):
    out = []
    for p in sorted((SKILLS / name).rglob("*")):
        if p.is_file():
            out.append((p, p.read_text(encoding="utf-8")))
    return out


class SkillsPlanBuildVerifyLint(unittest.TestCase):
    def test_frontmatter(self):
        for name in EXPECT:
            fm, _ = split(name)
            self.assertEqual(fm.get("name"), name)
            desc = fm.get("description", "")
            self.assertTrue(desc.startswith("Use when"), name)
            self.assertLess(len(desc), 300, name)

    def test_body_short(self):
        for name in EXPECT:
            _, body = split(name)
            self.assertLess(len(body.splitlines()), 160, name)

    def test_no_em_dash_or_private_words(self):
        for name in EXPECT:
            for path, text in all_text(name):
                self.assertNotIn(chr(8212), text, str(path))
                for word in BANNED:
                    self.assertNotIn(word, text, "%s has %s" % (path, word))

    def test_skill_text_says_the_user(self):
        text = " ".join(t for n in EXPECT for _, t in all_text(n))
        self.assertIn("the user", text)

    def test_names_output_and_orch_commands(self):
        for name, (out, cmds) in EXPECT.items():
            _, body = split(name)
            self.assertIn(out, body, name)
            for cmd in cmds:
                self.assertIn('scripts/orch" ' + cmd, body, "%s lacks orch %s" % (name, cmd))

    def test_every_named_subcommand_exists(self):
        known = subcommands()
        self.assertIn("check", known)
        for name in EXPECT:
            for path, text in all_text(name):
                for sub in ORCH_CALL.findall(text):
                    self.assertIn(sub, known, "%s names orch %s" % (path, sub))

    def test_plan_yes_path(self):
        _, body = split("plan")
        for must in ("AskUserQuestion", "ExitPlanMode", "EnterPlanMode", PLAN_TEXT,
                     "If you say yes, you are agreeing to:", "continue the build",
                     "mockup_before_build", "audit.estimate/1"):
            self.assertIn(must, body, must)

    def test_build_rules(self):
        _, body = split("build")
        for must in ("plan.md", "Brief: <path>", "orchestration:worker", "Deferred",
                     "orchestration:verify", "3 fix rounds"):
            self.assertIn(must, body, must)

    def test_verify_rules(self):
        _, body = split("verify")
        for must in ("git show", "/code-review", "orchestration:reviewer", "Verified-by",
                     "Results", "Rounds", "Not checked", "Playwright"):
            self.assertIn(must, body, must)


if __name__ == "__main__":
    unittest.main()
