"""Estimate tests. Launches are built by hand; no log text or real ids."""
from __future__ import annotations

import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from audit.lib.estimate import estimate  # noqa: E402
from audit.lib.launches import Launch  # noqa: E402
from audit.lib.rows import UsageRow  # noqa: E402

T0 = datetime(2026, 1, 1, 12, 0, 0)
KEYS = {"schema", "kind", "model", "agents", "based_on_runs", "wall_time_min", "tokens", "window_share_pct", "basis"}


def launch(kind="build", model="model-a", n=10, width=10, wall_s=600.0, tokens=1000, i=0):
    agents = [UsageRow(session_id="s%d" % i, agent_id="a%d" % k, project_dir="/p", start=T0, end=T0 + timedelta(seconds=wall_s),
                       wall_s=wall_s, models=[model], tokens={"input": tokens, "output_est": 0}) for k in range(n)]
    return Launch(session_id="s%d" % i, turn_id="t%d" % i, kind=kind, model=model, agents=agents, width=width, wall_s=wall_s)


def many(count=4, **kw):
    return [launch(i=i, **kw) for i in range(count)]


class FakeMeter:
    def share(self, tokens_by_model, window="weekly"):
        total = sum(sum(t.values()) for t in tokens_by_model.values())
        return total / 1000.0, "fake basis"


class EstimateTests(unittest.TestCase):
    def test_shape_is_audit_estimate_1(self):
        out = estimate(many(), "build", 10, "model-a")
        self.assertEqual(set(out), KEYS)
        self.assertEqual(out["schema"], "audit.estimate/1")
        self.assertEqual(set(out["wall_time_min"]), {"median", "low", "high"})
        self.assertEqual(set(out["tokens"]), {"median", "low", "high"})
        self.assertEqual((out["kind"], out["model"], out["agents"], out["based_on_runs"]), ("build", "model-a", 10, 4))
        self.assertIsInstance(out["basis"], str)
        json.dumps(out)

    def test_too_few_runs(self):
        out = estimate(many(count=2), "build", 10)
        self.assertEqual(set(out), KEYS)
        self.assertEqual(out["based_on_runs"], 2)
        self.assertIsNone(out["wall_time_min"]["median"])
        self.assertIsNone(out["tokens"]["high"])
        self.assertIsNone(out["window_share_pct"])
        self.assertIn("too few runs", out["basis"])

    def test_wall_time_uses_past_width(self):
        out = estimate(many(width=10, wall_s=600.0), "build", 40)
        self.assertAlmostEqual(out["wall_time_min"]["median"], 40.0)   # 10 min x 4 waves
        out = estimate(many(width=10, wall_s=600.0), "build", 41)
        self.assertAlmostEqual(out["wall_time_min"]["median"], 50.0)

    def test_tokens_scale_per_agent(self):
        out = estimate(many(n=10, tokens=1000), "build", 40)
        self.assertEqual(out["tokens"]["median"], 40000)

    def test_ranges_use_quartiles(self):
        ls = [launch(i=i, wall_s=60.0 * (i + 1), width=1, n=1) for i in range(5)]   # 1..5 min
        out = estimate(ls, "build", 1)
        self.assertEqual(out["wall_time_min"], {"median": 3.0, "low": 2.0, "high": 4.0})

    def test_window_null_without_meter(self):
        self.assertIsNone(estimate(many(), "build", 10)["window_share_pct"])

    def test_window_share_with_meter(self):
        out = estimate(many(n=10, tokens=1000), "build", 10, meter=FakeMeter())
        self.assertEqual(out["window_share_pct"]["median"], 10.0)
        self.assertIn("fake basis", out["basis"])

    def test_window_null_when_meter_has_no_calibration(self):
        class Empty:
            def share(self, t, window="weekly"):
                return None
        self.assertIsNone(estimate(many(), "build", 10, meter=Empty())["window_share_pct"])

    def test_model_suffix_matches_base(self):
        ls = many(model="model-a[1m]")
        self.assertEqual(estimate(ls, "build", 10, "model-a")["based_on_runs"], 4)
        self.assertEqual(estimate(ls, "build", 10, "model-b")["based_on_runs"], 0)

    def test_other_kind_excluded(self):
        ls = many(kind="review") + many(count=1)
        self.assertEqual(estimate(ls, "build", 10)["based_on_runs"], 1)


if __name__ == "__main__":
    unittest.main()
