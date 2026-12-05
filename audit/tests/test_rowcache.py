"""Row cache tests. Logs are written by hand into temp folders; numbers and ids only."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from audit.lib import rowcache  # noqa: E402
from audit.lib.reader import LogFormatError, read_session  # noqa: E402

NOW = datetime(2026, 12, 4, 20, 0, tzinfo=timezone.utc)


def rec(ts, out):
    return json.dumps({"type": "assistant", "sessionId": "s1", "timestamp": ts, "cwd": "/w/p", "version": "9.9.1",
                       "message": {"id": "m" + str(out), "model": "model-a",
                                   "usage": {"input_tokens": 5, "output_tokens": out}, "content": []}})


class RowCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data = Path(self.tmp.name) / "data"
        self.logs = Path(self.tmp.name) / "logs"
        self.logs.mkdir()
        p = mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_DATA": str(self.data)})
        p.start()
        self.addCleanup(p.stop)
        self.log = self.logs / "s1.jsonl"
        self.log.write_text(rec("2026-12-04T10:00:00.250Z", 7) + "\n")

    def calls(self):
        return mock.patch.object(rowcache, "read_session", wraps=read_session)

    def test_second_read_uses_cache(self):
        with self.calls() as m:
            first = rowcache.rows_for([self.log], NOW)
            second = rowcache.rows_for([self.log], NOW)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(first, second)
        self.assertEqual(second[0].start, first[0].start)
        self.assertIsNotNone(second[0].start.tzinfo)
        self.assertEqual(len(list((self.data / "rowcache").glob("*.json"))), 1)

    def test_changed_log_rereads(self):
        with self.calls() as m:
            rowcache.rows_for([self.log], NOW)
            with self.log.open("a") as f:
                f.write(rec("2026-12-04T10:01:00Z", 9) + "\n")
            rows = rowcache.rows_for([self.log], NOW)
        self.assertEqual(m.call_count, 2)
        self.assertEqual(rows[0].tokens["output"], 16)

    def test_unfinished_not_cached(self):
        soon = datetime(2026, 12, 4, 10, 30, tzinfo=timezone.utc)   # 30 min idle: unfinished
        with self.calls() as m:
            rows = rowcache.rows_for([self.log], soon)
            rowcache.rows_for([self.log], soon)
        self.assertFalse(rows[0].finished)
        self.assertEqual(m.call_count, 2)
        self.assertFalse((self.data / "rowcache").exists() and list((self.data / "rowcache").glob("*.json")))

    def test_bad_cache_entry_rereads(self):
        rowcache.rows_for([self.log], NOW)
        entry = next((self.data / "rowcache").glob("*.json"))
        entry.write_text("not json")
        with self.calls() as m:
            rows = rowcache.rows_for([self.log], NOW)
        self.assertEqual(m.call_count, 1)
        self.assertEqual(len(rows), 1)

    def test_wrong_version_rereads(self):
        rowcache.rows_for([self.log], NOW)
        entry = next((self.data / "rowcache").glob("*.json"))
        d = json.loads(entry.read_text())
        d["version"] = -1
        entry.write_text(json.dumps(d))
        with self.calls() as m:
            rowcache.rows_for([self.log], NOW)
        self.assertEqual(m.call_count, 1)

    def test_format_error_passes_through(self):
        bad = self.logs / "s2.jsonl"
        bad.write_text(json.dumps({"type": "assistant", "sessionId": "s2", "timestamp": "2026-12-04T10:00:00Z",
                                   "cwd": "/w", "message": {"id": "x", "model": "m", "content": []}}) + "\n")
        with self.assertRaises(LogFormatError):
            rowcache.rows_for([bad], NOW)


if __name__ == "__main__":
    unittest.main()
