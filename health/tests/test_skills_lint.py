from __future__ import annotations

import re
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SK = PLUGIN / "skills"
BANNED = [r"Stu" + "dio" + "Kalapso", r"\bEL" + r"VIS\b", r"\bla" + r"nes?\b", r"\bregi" + r"stry\b", "/Us" + "ers/",
          "Ad" + "am", "KALA" + "PSO_"]


def read(p):
    return Path(p).read_text(encoding="utf-8")


def split(text):
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    assert m, "no frontmatter"
    fm = dict(l.split(":", 1) for l in m.group(1).split("\n") if ":" in l)
    return fm, m.group(2)


class SkillBase:
    name = ""

    def setUp(self):
        self.fm, self.body = split(read(SK / self.name / "SKILL.md"))

    def test_frontmatter(self):
        self.assertEqual(self.fm["name"].strip(), self.name)
        self.assertTrue(self.fm["description"].strip().startswith("Use when"))

    def test_names_its_cli_command(self):
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/health", self.body)


class CheckSkill(SkillBase):
    name = "check"

    def test_runs_check_and_shows_it(self):
        self.assertIn("scripts/health check", self.body)

    def test_tells_user_to_type_doctor_and_never_starts_it(self):
        self.assertIn("type `/doctor`", self.body)
        self.assertRegex(self.body, r"(?i)cannot start|never start")
        self.assertNotRegex(self.body, r"claude (-p|doctor)")
        self.assertNotIn('"/doctor"', self.body)

    def test_changes_nothing(self):
        self.assertRegex(self.body, r"(?i)changes nothing")
        self.assertNotIn("health clean", self.body.replace('"clean up"', ""))

    def test_offers_update_of_stale_copy(self):
        self.assertIn("setup --update", self.body)


class CleanSkill(SkillBase):
    name = "clean"

    def test_order_check_names_ask_question_clean(self):
        b = self.body
        i_check = b.index("scripts/health check --json")
        i_names = b.index("every quiet session")
        i_ask = b.index("scripts/health ask --report")
        i_q = b.index("AskUserQuestion")
        i_clean = b.index("scripts/health clean --report")
        self.assertLess(i_check, i_names)
        self.assertLess(i_names, i_ask)
        self.assertLess(i_ask, i_q)
        self.assertLess(i_q, i_clean)

    def test_ask_output_used_word_for_word(self):
        self.assertRegex(self.body, r"(?i)exactly as printed|word for word")

    def test_never_cleans_before_the_answer(self):
        self.assertRegex(self.body, r"(?i)never run `?health clean`? before")

    def test_reads_report_id_and_session_names_from_json(self):
        self.assertIn("\"id\"", self.body)
        self.assertIn("item.name", self.body)

    def test_exit_codes_handled(self):
        for code in ("exit 4", "exit 1"):
            self.assertIn(code, self.body)

    def test_reports_undo_and_skips(self):
        self.assertIn("undo", self.body)
        self.assertRegex(self.body, r"(?i)skipped")

    def test_narrowing_uses_except(self):
        self.assertIn("--except", self.body)

    def test_no_second_check_between_ask_and_clean(self):
        # the report id the pick was recorded against must be the one clean uses
        self.assertRegex(self.body, r"(?i)same report id")


class SetupSkill(SkillBase):
    name = "setup"

    def test_asks_each_item_one_at_a_time(self):
        self.assertRegex(self.body, r"(?i)one at a time")
        for item in ("folders to watch", "archive folder", "day and time", "/doctor", "notify command",
                     "send command", "keep-private", "words"):
            self.assertIn(item, self.body)

    def test_shows_print_before_install(self):
        self.assertIn("setup --print", self.body)
        self.assertLess(self.body.index("setup --print"), self.body.index("setup --install"))

    def test_installs_only_after_yes(self):
        self.assertRegex(self.body, r"(?i)only after (he|she|they|you)?\s*(say|said)?.*yes|only after a yes")

    def test_not_done_until_notification_arrived(self):
        self.assertRegex(self.body, r"(?i)not done until")
        self.assertIn("notification arrived", self.body)

    def test_remove_and_update_named(self):
        self.assertIn("setup --remove", self.body)


    def test_changing_one_setting_and_updating_are_covered(self):
        self.assertIn('"update health"', self.fm["description"])
        self.assertIn("setup --update", self.body)
        self.assertIn("Folders inside those to skip", self.body)


class HistorySkill(SkillBase):
    name = "history"

    def test_undo_only_after_a_yes(self):
        self.assertIn("scripts/health history", self.body)
        self.assertRegex(self.body, r"(?i)only after a yes")


class AllSkills(unittest.TestCase):
    def test_every_skill_exists(self):
        for n in ("check", "clean", "setup", "history"):
            self.assertTrue((SK / n / "SKILL.md").is_file(), n)

    def test_no_banned_terms_or_em_dashes(self):
        files = list(SK.glob("*/SKILL.md")) + [PLUGIN / "README.md"] + list((PLUGIN / "evals").rglob("*.md"))
        self.assertTrue(len(files) >= 6)
        for p in files:
            t = read(p)
            self.assertNotIn("\u2014", t, str(p))
            for pat in BANNED:
                self.assertIsNone(re.search(pat, t), "%s: %s" % (p, pat))


class Readme(unittest.TestCase):
    def setUp(self):
        self.t = read(PLUGIN / "README.md")

    def test_sections_and_limits(self):
        for word in ("What it finds", "never", "undo", "setup --remove", "before uninstalling",
                     "plain text", "determined program"):
            self.assertIn(word, self.t)

    def test_public_text_is_ready(self):
        self.assertIn("/plugin install health --marketplace adamospalak/claude-plugins", self.t)
        for p in [PLUGIN / "README.md"] + list(SK.glob("*/SKILL.md")) + list((PLUGIN / "lib").rglob("*.py")):
            self.assertIsNone(re.search(r"\b(he|him|his)\b", read(p)), str(p))

    def test_changelog_names_this_version(self):
        import json
        v = json.loads(read(PLUGIN / ".claude-plugin" / "plugin.json"))["version"]
        self.assertIn("## %s" % v, read(PLUGIN / "CHANGELOG.md"))

    def test_built_ins_table(self):
        for word in ("/doctor", "claude doctor", "/skill-doctor", "claude agents", "/usage", "/insights",
                     "task list"):
            self.assertIn(word, self.t)


class Evals(unittest.TestCase):
    def test_two_cases_with_prompt_and_graders(self):
        for case in ("clean-up-asks-first", "health-check-changes-nothing"):
            d = PLUGIN / "evals" / case
            self.assertTrue((d / "prompt.md").is_file(), case)
            self.assertTrue(list((d / "graders").glob("*.md")), case)
        self.assertEqual(len([p for p in (PLUGIN / "evals").iterdir() if p.is_dir()]), 2)


if __name__ == "__main__":
    unittest.main()
