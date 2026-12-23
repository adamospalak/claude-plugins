from __future__ import annotations

import json
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
REPO = PLUGIN.parent


class Skeleton(unittest.TestCase):
    def test_manifest(self):
        m = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual(m["name"], "operations")
        self.assertEqual(m["version"], "0.1.0")

    def test_in_marketplace(self):
        m = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
        names = {p["name"]: p["source"] for p in m["plugins"]}
        self.assertEqual(names.get("operations"), "./operations")
        self.assertEqual(names.get("health"), "./health")


if __name__ == "__main__":
    unittest.main()
