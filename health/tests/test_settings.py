from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from agent_health import settings  # noqa: E402


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old = os.environ.get("AGENT_HEALTH_HOME")
        os.environ["AGENT_HEALTH_HOME"] = self.tmp.name

    def tearDown(self):
        if self.old is None:
            os.environ.pop("AGENT_HEALTH_HOME", None)
        else:
            os.environ["AGENT_HEALTH_HOME"] = self.old
        self.tmp.cleanup()


class SettingsTests(Env):
    def test_defaults_when_no_file(self):
        d = settings.load()
        self.assertEqual(d, settings.defaults())
        self.assertEqual(d["hours_session"], 72)
        self.assertEqual(d["hours_orphan"], 24)
        self.assertEqual(d["days_old"], 14)
        self.assertEqual(d["when"], "Mon 09:00")
        self.assertEqual(d["keep_branches"], ["main", "master", "develop", "release/*"])
        self.assertEqual(d["watch"], [])
        self.assertIsNone(d["archive"])
        self.assertIs(d["doctor"], False)
        self.assertEqual(d["paths"], {})

    def test_defaults_are_not_shared(self):
        settings.defaults()["watch"].append("x")
        self.assertEqual(settings.defaults()["watch"], [])

    def test_home_honours_env(self):
        self.assertEqual(settings.home(), Path(self.tmp.name))

    def test_save_then_load_merges_over_defaults(self):
        settings.save({"days_old": 30, "watch": ["/home/u/a"]})
        d = settings.load()
        self.assertEqual(d["days_old"], 30)
        self.assertEqual(d["watch"], ["/home/u/a"])
        self.assertEqual(d["hours_session"], 72)

    def test_broken_settings_file_is_an_error_not_defaults(self):
        (Path(self.tmp.name) / "settings.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(settings.SettingsError):
            settings.load()

    def test_lock_second_holder_gets_busy(self):
        with settings.lock(wait_s=0):
            with self.assertRaises(settings.Busy):
                with settings.lock(wait_s=0):
                    self.fail("second holder got the lock")
        with settings.lock(wait_s=0):
            pass


if __name__ == "__main__":
    unittest.main()
