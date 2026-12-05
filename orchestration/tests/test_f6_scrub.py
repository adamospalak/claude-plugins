"""F6: no tracked file may carry the private terms. Terms are joined at run time."""
import re
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TERMS = [
    "Studio" + "Kalapso",
    "KALA" + "PSO_",
    r"\bEL" + r"VIS\b",
    r"\bregi" + r"stry\b",
    r"\bla" + r"nes?\b",
    "/Us" + "ers/",
]
PATTERN = re.compile("|".join(TERMS))


def tracked():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=str(REPO), check=True,
                         stdout=subprocess.PIPE).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


class F6Scrub(unittest.TestCase):
    def test_tracked_files_listed(self):
        self.assertGreater(len(tracked()), 10)

    def test_no_banned_term_in_any_tracked_file(self):
        hits = []
        for rel in tracked():
            path = REPO / rel
            if not path.is_file():
                continue
            data = path.read_bytes()
            if b"\0" in data:
                continue
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for n, line in enumerate(text.splitlines(), 1):
                if PATTERN.search(line):
                    hits.append("%s:%d" % (rel, n))
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
