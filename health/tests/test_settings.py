from __future__ import annotations

import os
import sys
import tempfile
import subprocess
import time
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

    def _holder(self, seconds):
        """Another process holds health's lock for `seconds`; returns once it holds it."""
        lib = str(Path(__file__).resolve().parents[1] / "lib")
        code = ("import sys, time; sys.path.insert(0, %r); from agent_health import settings\n"
                "with settings.lock(0):\n    print('held', flush=True); time.sleep(%r)\n") % (lib, seconds)
        p = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, universal_newlines=True,
                             env=dict(os.environ))
        self.addCleanup(p.wait)
        self.assertEqual(p.stdout.readline().strip(), "held")
        return p

    def test_lock_second_holder_gets_busy(self):
        self._holder(1.5)
        with self.assertRaises(settings.Busy):
            with settings.lock(wait_s=0):
                self.fail("second holder got the lock")

    def test_lock_waits_for_the_holder_then_gets_it(self):
        # Review Focus 5: a second run waits (up to 60 s) rather than giving up at once. Replacing the deadline
        # test in settings.lock with `if True:` makes this fail.
        self._holder(0.8)
        t = time.monotonic()
        with settings.lock(wait_s=10):
            waited = time.monotonic() - t
        self.assertGreater(waited, 0.3)
        self.assertLess(waited, 5)

    def test_lock_nests_within_one_process(self):
        with settings.lock(wait_s=0):
            with settings.lock(wait_s=0):
                pass


if __name__ == "__main__":
    unittest.main()
