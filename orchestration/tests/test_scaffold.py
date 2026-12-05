import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import check_schema_copies  # noqa: E402

REQUIRED = ["type", "header_version", "body_version", "id", "time", "producer",
            "host", "repo", "branch", "commit", "session_id", "sensitivity",
            "links", "body"]


class ScaffoldTest(unittest.TestCase):
    def test_schema_copies_identical(self):
        self.assertEqual(check_schema_copies.main(ROOT), 0)

    def test_schema_has_header_fields(self):
        path = os.path.join(ROOT, "schemas", "record-header.v1.json")
        with open(path) as f:
            schema = json.load(f)
        self.assertEqual(schema["required"], REQUIRED)


if __name__ == "__main__":
    unittest.main()
