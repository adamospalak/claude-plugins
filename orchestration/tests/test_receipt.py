import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from orch import receipt  # noqa: E402

BRIEF = {"KIND": "build", "FILES": ["a.py", "b.py"], "REPORT": "inline or file, both legal"}
INLINE = (
    "STATE (mechanical): COMPLETE\n"
    "KIND: build\n"
    "PROOF: python3 -m unittest -> OK\n"
    "DID NOT DO: nothing\n"
    "FOUND: a thing a.py:3\n"
    "FOUND: another b.py:4\n"
    "MUST-HAVE: present a.py:1\n")


class ReceiptTest(unittest.TestCase):
    def test_inline_complete_receipt_is_legal(self):
        rec = receipt.parse(INLINE)
        self.assertEqual(rec["STATE"], "COMPLETE")
        self.assertEqual(rec["tier"], "mechanical")
        self.assertEqual(len(rec["FOUND"]), 2)
        self.assertEqual(receipt.check(rec, BRIEF, "."), [])

    def test_partial_without_residue_fails(self):
        rec = receipt.parse(INLINE.replace("COMPLETE", "PARTIAL"))
        self.assertTrue(any("RESIDUE" in p for p in receipt.check(rec, BRIEF, ".")))
        rec = receipt.parse(INLINE.replace("COMPLETE", "PARTIAL") + "RESIDUE: retryable: b.py\n")
        self.assertEqual(receipt.check(rec, BRIEF, "."), [])

    def test_changed_outside_files_fails(self):
        rec = receipt.parse(INLINE + "CHANGED: a.py, other.py\n")
        problems = receipt.check(rec, BRIEF, ".")
        self.assertEqual(len(problems), 1)
        self.assertIn("other.py", problems[0])
        rec = receipt.parse(INLINE + "CHANGED: a.py, b.py\n")
        self.assertEqual(receipt.check(rec, BRIEF, "."), [])

    def test_questions_only_on_blocked(self):
        rec = receipt.parse(INLINE + "QUESTIONS: 1. which? (recommend X)\n")
        self.assertTrue(any("QUESTIONS" in p for p in receipt.check(rec, BRIEF, ".")))


if __name__ == "__main__":
    unittest.main()
