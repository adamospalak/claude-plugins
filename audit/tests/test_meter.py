from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import meter  # noqa: E402
from lib.rows import UsageRow, empty_tokens  # noqa: E402

T0 = datetime(2026, 12, 1, 8, 0, tzinfo=timezone.utc)
RESET5 = 1796000000
RESET7 = 1796500000


def tap(payload, env):
    old = {k: os.environ.get(k) for k in ("AUDIT_METER_FILE", "CLAUDE_PLUGIN_OPTION_METER_FILE")}
    for k in old:
        os.environ.pop(k, None)
    os.environ.update(env)
    try:
        out = io.StringIO()
        text = payload if isinstance(payload, str) else json.dumps(payload)
        rc = meter.tap_cli(io.StringIO(text), out)
        return rc, out.getvalue()
    finally:
        for k, v in old.items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v


def reading(minutes, f5, w, r5=RESET5, r7=RESET7):
    t = (T0 + timedelta(minutes=minutes)).isoformat()
    return {"t": t, "five_hour_pct": f5, "five_hour_resets_at": r5, "weekly_pct": w, "weekly_resets_at": r7}


def write_meter(path, rows):
    Path(path).write_text("".join(json.dumps(r) + "\n" for r in rows))


def row(sid, start_min, end_min, model="claude-sonnet-5-5", out=1_000_000, agent=None):
    tok = empty_tokens()
    tok["output_est"] = out
    start = T0 + timedelta(minutes=start_min)
    end = T0 + timedelta(minutes=end_min)
    return UsageRow(session_id=sid, agent_id=agent, project_dir="/p", start=start, end=end,
                    wall_s=(end - start).total_seconds(), models=[model], tokens=tok, finished=True)


def sessions_fixture(model="claude-sonnet-5-5"):
    """Four sessions, each 10 minutes apart from the next, each costing $10 and moving weekly 5 points."""
    rows, readings = [], []
    pct = 10.0
    for i in range(4):
        s = i * 60 + 10
        e = s + 20
        readings.append(reading(s - 5, pct / 2, pct))
        pct += 5.0
        readings.append(reading(e + 5, pct / 2, pct))
        rows.append(row("s%d" % i, s, e, model=model))
    return rows, readings


class MeterTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "meter.jsonl"

    def tearDown(self):
        self.tmp.cleanup()

    def test_tap_appends_line_with_only_five_hour(self):
        payload = {"rate_limits": {"five_hour": {"used_percentage": 23.5, "resets_at": RESET5}}}
        rc, out = tap(payload, {"AUDIT_METER_FILE": str(self.path)})
        self.assertEqual((rc, out), (0, ""))
        lines = self.path.read_text().splitlines()
        self.assertEqual(len(lines), 1)
        d = json.loads(lines[0])
        self.assertEqual(d["five_hour_pct"], 23.5)
        self.assertIsNone(d["weekly_pct"])
        self.assertIsNone(d["weekly_resets_at"])
        self.assertTrue(d["t"].endswith("+00:00"))

    def test_tap_keeps_resets_at(self):
        payload = {"rate_limits": {"five_hour": {"used_percentage": 1, "resets_at": RESET5},
                                   "seven_day": {"used_percentage": 2, "resets_at": RESET7}}}
        tap(payload, {"CLAUDE_PLUGIN_OPTION_METER_FILE": str(self.path)})
        d = json.loads(self.path.read_text())
        self.assertEqual((d["five_hour_resets_at"], d["weekly_resets_at"], d["weekly_pct"]), (RESET5, RESET7, 2))

    def test_tap_never_fails_on_bad_input(self):
        env = {"AUDIT_METER_FILE": str(self.path)}
        for bad in ("", "not json", "[1,2]", "{}", '{"rate_limits": 5}', '{"rate_limits": {"five_hour": 3}}'):
            self.assertEqual(tap(bad, env), (0, ""), bad)
        self.assertFalse(self.path.exists())
        self.assertEqual(tap({"rate_limits": {"five_hour": {"used_percentage": 1}}}, {}), (0, ""))
        bad_dir = {"AUDIT_METER_FILE": str(Path(self.tmp.name) / "nodir" / "x" / "m.jsonl")}
        self.assertEqual(tap({"rate_limits": {"five_hour": {"used_percentage": 1}}}, bad_dir)[0], 0)

    def test_no_meter_file_share_none(self):
        m = meter.Meter(Path(self.tmp.name) / "absent.jsonl")
        self.assertIsNone(m.share({"claude-sonnet-5-5": {"output": 1000}}))
        self.assertIsNone(m.calibrate([row("a", 0, 5)]))
        self.assertIsNone(m.now())

    def test_now_and_bad_lines_skipped(self):
        write_meter(self.path, [reading(0, 4, 9)])
        with open(self.path, "a") as f:
            f.write("garbage\n\n")
        with open(self.path, "a") as f:
            f.write(json.dumps(reading(10, 7, 11)) + "\n")
        self.assertEqual(meter.Meter(self.path).now(), (7, RESET5))

    def test_calibration_skips_overlapping_sessions(self):
        rows, readings = sessions_fixture()
        write_meter(self.path, readings)
        m = meter.Meter(self.path)
        cal = m.calibrate(rows)
        self.assertIsNotNone(cal)
        self.assertEqual(cal.sessions["weekly"], 4)
        self.assertAlmostEqual(cal.pct_per_dollar["weekly"], 0.5)
        # a fifth session overlapping the first drops the first
        rows2 = rows + [row("x", 15, 40)]
        cal2 = m.calibrate(rows2)
        self.assertIsNotNone(cal2)
        self.assertEqual(cal2.sessions["weekly"], 3)
        # only two clean sessions left: not enough
        self.assertIsNone(m.calibrate(rows[:3] + [row("x", 15, 40)]))

    def test_share_basis_text(self):
        rows, readings = sessions_fixture()
        write_meter(self.path, readings)
        m = meter.Meter(self.path)
        m.calibrate(rows)
        pct, basis = m.share({"claude-sonnet-5-5": {"output": 2_000_000}})
        self.assertAlmostEqual(pct, 10.0)   # $20 at 0.5 pct per dollar
        self.assertIn("single-session hours", basis)
        self.assertIn("account-wide; other machines not seen", basis)

    def test_opus_weighs_more_than_sonnet(self):
        rows, readings = sessions_fixture()
        write_meter(self.path, readings)
        m = meter.Meter(self.path)
        m.calibrate(rows)
        tokens = {"output": 1_000_000}
        son, _ = m.share({"claude-sonnet-5-5": tokens})
        opus, _ = m.share({"claude-opus-5-5": tokens})
        self.assertGreater(opus, son)

    def test_five_hour_window_calibrated_separately(self):
        rows, readings = sessions_fixture()
        write_meter(self.path, readings)
        m = meter.Meter(self.path)
        cal = m.calibrate(rows)
        self.assertAlmostEqual(cal.pct_per_dollar["five_hour"], 0.25)
        pct, _ = m.share({"claude-sonnet-5-5": {"output": 2_000_000}}, window="five_hour")
        self.assertAlmostEqual(pct, 5.0)

    def test_window_reset_between_readings_skips_session(self):
        rows, readings = sessions_fixture()
        readings[1]["weekly_resets_at"] = RESET7 + 999   # the first session straddles a reset
        write_meter(self.path, readings)
        cal = meter.Meter(self.path).calibrate(rows)
        self.assertEqual(cal.sessions["weekly"], 3)


if __name__ == "__main__":
    unittest.main()
