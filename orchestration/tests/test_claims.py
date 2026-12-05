import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from orch import claims  # noqa: E402


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    env = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")
    for args in (["init", "-q"], ["config", "user.name", "T"], ["config", "user.email", "t@example.com"],
                 ["commit", "-q", "--allow-empty", "-m", "init"]):
        subprocess.run(["git"] + args, cwd=tmp.name, env=env, check=True, capture_output=True)
    return tmp


class ClaimsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = make_repo()
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_second_claim_refused_with_holder(self):
        self.assertEqual(claims.claim(self.cwd, "job-1", "sess-A"), (True, None))
        self.assertEqual(claims.claim(self.cwd, "job-1", "sess-B"), (False, "sess-A"))

    def test_release_then_claim_ok(self):
        claims.claim(self.cwd, "job-1", "sess-A")
        claims.release(self.cwd, "job-1", "sess-A")
        self.assertEqual(claims.claim(self.cwd, "job-1", "sess-B"), (True, None))
        released = Path(self.cwd) / ".records" / "claims" / "released"
        self.assertEqual(len(list(released.glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()
