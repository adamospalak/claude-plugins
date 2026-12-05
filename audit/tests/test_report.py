from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PLUGIN))

from lib import report  # noqa: E402
from lib.launches import group_launches  # noqa: E402
from lib.rows import UsageRow  # noqa: E402

OPUS = "claude-opus-5-5"      # 4.00 per million input tokens
T0 = datetime(2026, 12, 3, 15, 0, 0, tzinfo=timezone.utc)


def row(sid, agent=None, *, mins=0, wall=600, inp=0, model=OPUS, kind=None, outcome=None,
        agent_type=None, skills=(), turn=None, reads=0, harness=None):
    start = T0 + timedelta(minutes=mins)
    toks = {"input": inp, "output": 0, "output_est": 0, "cache_read": 0,
            "cache_write_5m": 0, "cache_write_1h": 0}
    return UsageRow(session_id=sid, agent_id=agent, project_dir="/p", start=start,
                    end=start + timedelta(seconds=wall), wall_s=wall, active_s=wall,
                    models=[model] if model else [], tokens=toks, agent_type=agent_type,
                    skills=list(skills), turn_id=turn, kind=kind, outcome=outcome,
                    repeated_reads=reads, harness_cost_usd=harness)


def fixture():
    return [
        row("s1", mins=0, wall=3600, inp=1000, kind="chat"),
        row("s1", "a1", mins=5, wall=600, inp=5000, kind="build", outcome="accept",
            agent_type="builder", turn="t1", reads=3),
        row("s1", "a2", mins=6, wall=300, inp=3000, kind="build", outcome="fix",
            agent_type="builder", turn="t1", reads=1),
        row("s1", "a3", mins=30, wall=120, inp=500, kind="review", outcome="accept",
            agent_type="reviewer", turn="t2"),
        row("s2", mins=1440, wall=1800, inp=200, kind=None),
    ]


def table(rows=None, by="kind", meter=None):
    rows = fixture() if rows is None else rows
    return report.usage_table(rows, group_launches(rows), by, meter)


def group(t, name):
    return next(g for g in t["groups"] if g["group"] == name)


class FakeMeter:
    def share(self, tokens_by_model):
        # same interface as lib.meter.Meter.share: {model: token dict}
        return (sum(sum(t.values()) for t in tokens_by_model.values()) / 100.0, "basis text")


class ReportTest(unittest.TestCase):
    def test_group_by_kind_totals(self):
        t = table()
        self.assertEqual(t["sessions"], 2)
        self.assertEqual(t["subagents"], 3)
        self.assertAlmostEqual(t["wall_hours"], (3600 + 1800) / 3600.0)
        b = group(t, "build")
        self.assertEqual((b["runs"], b["agents"], b["tokens"], b["time_s"]), (1, 2, 8000, 900))
        self.assertEqual((b["accepted"], b["total"]), (1, 2))
        self.assertAlmostEqual(b["dollars_equiv"], 8000 * 4.0 / 1e6)
        self.assertEqual(group(t, "chat")["agents"], 0)
        self.assertEqual(group(t, "other")["tokens"], 200)
        self.assertEqual((group(t, "chat")["accepted"], group(t, "chat")["total"]), (0, 0))
        self.assertEqual([g["group"] for g in t["groups"]], ["build", "chat", "review", "other"])

    def test_group_by_other_keys(self):
        self.assertEqual(group(table(by="agent"), "main")["runs"], 2)
        self.assertEqual(group(table(by="agent"), "builder")["agents"], 2)
        self.assertEqual(group(table(by="skill"), "no skill")["runs"], 2)
        self.assertEqual(group(table(by="model"), OPUS)["runs"], 2)
        self.assertEqual(group(table(by="outcome"), "no verdict")["tokens"], 1200)
        days = {g["group"] for g in table(by="day")["groups"]}
        self.assertEqual(days, {T0.astimezone().date().isoformat(),
                                (T0 + timedelta(minutes=1440)).astimezone().date().isoformat()})
        s = fixture()
        s[0].skills = ["plan", "other"]
        self.assertEqual(group(table(s, by="skill"), "plan")["runs"], 1)

    def test_biggest_launch_line(self):
        t = table()
        b = t["biggest_launch"]
        self.assertEqual((b["agents"], b["tokens"], b["kind"]), (2, 8000, "build"))
        self.assertEqual(b["date"], T0.astimezone().date().isoformat())
        self.assertIn("Biggest launch", report.render(t))
        self.assertEqual(t["repeated_reads"], {"total": 4, "session_id": "s1"})
        self.assertIn("Repeated reads: 4 across", report.render(t))

    def test_no_window_column_without_meter(self):
        t = table()
        self.assertTrue(all(g["window_pct"] is None for g in t["groups"]))
        self.assertNotIn("window", report.render(t))
        t2 = table(meter=FakeMeter())
        self.assertAlmostEqual(group(t2, "build")["window_pct"], 80.0)
        self.assertIn("window", report.render(t2))

    def test_dollars_labelled_from_logs(self):
        out = report.render(table())
        self.assertIn("from logs, may run low", out)
        self.assertNotIn("harness", out)

    def test_harness_total_preferred(self):
        rows = fixture()
        rows[0].harness_cost_usd = 0.10
        t = table(rows)
        h = t["harness"]
        log_usd = (1000 + 5000 + 3000 + 500) * 4.0 / 1e6
        self.assertEqual(h["runs"], 1)
        self.assertAlmostEqual(h["harness_usd"], 0.10)
        self.assertAlmostEqual(h["log_usd"], log_usd)
        self.assertAlmostEqual(h["ratio"], 0.10 / log_usd)
        out = report.render(t)
        self.assertIn("harness", out)
        self.assertIn("from logs, may run low", out)

    def test_resumed_stretches_count_one_session(self):
        rows = fixture()
        rows.append(row("s1", mins=300, wall=600, inp=100, kind="chat", harness=0.2))
        rows[0].harness_cost_usd = None
        t = table(rows)
        self.assertEqual(t["sessions"], 2)
        self.assertEqual(group(t, "chat")["runs"], 1)
        self.assertEqual(t["harness"]["runs"], 1)

    def test_harness_cost_not_added_to_subagents(self):
        rows = fixture()
        rows[0].harness_cost_usd = 7.0
        t = table(rows)
        self.assertAlmostEqual(sum(g["dollars_equiv"] for g in t["groups"]),
                               (1000 + 5000 + 3000 + 500 + 200) * 4.0 / 1e6)
        self.assertAlmostEqual(t["harness"]["harness_usd"], 7.0)

    def test_unknown_model_skipped_and_counted(self):
        rows = fixture()
        rows[1].models = ["mystery-model"]
        t = table(rows)
        self.assertEqual(t["unknown_model_rows"], 1)
        self.assertAlmostEqual(group(t, "build")["dollars_equiv"], 3000 * 4.0 / 1e6)
        self.assertIn("1 rows with an unknown model", report.render(t))

    def test_json_matches_table(self):
        t = table(meter=FakeMeter())
        self.assertEqual(json.loads(json.dumps(t)), t)

    def test_empty_rows(self):
        t = table([])
        self.assertEqual((t["sessions"], t["groups"], t["biggest_launch"]), (0, [], None))
        self.assertIn("0 sessions", report.render(t))


def write_log(folder: Path, sid: str, bad: bool = False):
    folder.mkdir(parents=True, exist_ok=True)
    lines = [
        {"type": "assistant", "sessionId": sid, "timestamp": "2026-12-04T10:00:00Z",
         "cwd": "/work/proj", "version": "9.9.1",
         "message": {"id": "m1", "model": OPUS,
                     "usage": {"input_tokens": 100, "output_tokens": 5}, "content": []}},
        {"type": "assistant", "sessionId": sid, "timestamp": "2026-12-04T10:05:00Z",
         "cwd": "/work/proj", "version": "9.9.1",
         "message": {"id": "m2", "model": OPUS,
                     "usage": {"input_tokens": 50, "output_tokens": 5}, "content": []}},
    ]
    if bad:
        lines[1]["message"].pop("usage")
    path = folder / (sid + ".jsonl")
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    return path


def args(**kw):
    base = dict(by="kind", json=False, record=False, all_projects=True)
    base.update(kw)
    return Namespace(**base)


def run_cli(a, logs):
    out, err = io.StringIO(), io.StringIO()
    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = report.cli(a, logs, since, now)
    return code, out.getvalue(), err.getvalue()


class CliTest(unittest.TestCase):
    def test_format_error_names_field(self):
        with tempfile.TemporaryDirectory() as d:
            p = write_log(Path(d), "bad1", bad=True)
            code, out, err = run_cli(args(), [p])
            self.assertEqual(code, 1)
            line = (out + err).strip()
            self.assertEqual(len(line.splitlines()), 1)
            self.assertIn("bad1.jsonl", line)
            code, out, _ = run_cli(args(json=True), [p])
            data = json.loads(out)
            self.assertEqual(code, 1)
            self.assertEqual(set(data), {"error", "field", "path"})
            self.assertTrue(data["field"])
            self.assertIn("bad1.jsonl", data["path"])

    def test_cli_json(self):
        with tempfile.TemporaryDirectory() as d:
            p = write_log(Path(d), "ok1")
            code, out, _ = run_cli(args(json=True), [p])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["sessions"], 1)

    def test_since_drops_old_rows(self):
        with tempfile.TemporaryDirectory() as d:
            p = write_log(Path(d), "old1")
            out, err = io.StringIO(), io.StringIO()
            since = datetime(2026, 12, 5, tzinfo=timezone.utc)
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = report.cli(args(json=True), [p], since, since)
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out.getvalue())["sessions"], 0)

    def test_script_usage_json_in_temp_repo(self):
        with tempfile.TemporaryDirectory() as d:
            repo = Path(d, "repo")
            repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=str(repo), check=True)
            cfg = Path(d, "cfg")
            proj = cfg / "projects" / "-tmp-proj"
            p = write_log(proj, "e2e1")
            text = p.read_text().replace("/work/proj", str(repo.resolve()))
            p.write_text(text)
            env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg), PYTHONDONTWRITEBYTECODE="1")
            out = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "audit"), "usage",
                                  "--json", "--since", "2026-01-01"], cwd=str(repo), env=env,
                                 capture_output=True, text=True, timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertEqual(json.loads(out.stdout)["sessions"], 1)
            # --record writes the finished row into this repo's .records, once
            for want in (1, 0):
                out = subprocess.run([sys.executable, str(PLUGIN / "scripts" / "audit"), "usage", "--record",
                                      "--since", "2026-01-01"], cwd=str(repo), env=env,
                                     capture_output=True, text=True, timeout=60)
                self.assertEqual(out.returncode, 0, out.stderr)
                self.assertIn("Recorded %d new audit-result records" % want, out.stdout)
            self.assertEqual(len(list((repo / ".records" / "audit_result").glob("*.json"))), 1)


if __name__ == "__main__":
    unittest.main()


class RealMeterTest(unittest.TestCase):
    """Review finding 1: the report must hand the real Meter token dicts, not totals."""
    def test_real_meter_share_in_table(self):
        import json as _json
        from lib.meter import Meter
        with tempfile.TemporaryDirectory() as d:
            mf = Path(d) / "meter.jsonl"
            base = datetime(2026, 11, 1, 10, tzinfo=timezone.utc)
            rows, lines = [], []
            for i in range(4):
                s = base + timedelta(hours=3 * i)
                lines.append({"t": (s - timedelta(minutes=1)).isoformat(), "five_hour_pct": None,
                              "five_hour_resets_at": None, "weekly_pct": float(i), "weekly_resets_at": 99})
                lines.append({"t": (s + timedelta(minutes=31)).isoformat(), "five_hour_pct": None,
                              "five_hour_resets_at": None, "weekly_pct": float(i) + 0.5, "weekly_resets_at": 99})
                r = row("s%d" % i, mins=0, wall=1800, inp=100000)
                r.start, r.end = s, s + timedelta(minutes=30)
                rows.append(r)
            mf.write_text("\n".join(_json.dumps(x) for x in lines) + "\n")
            m = Meter(mf)
            self.assertIsNotNone(m.calibrate(rows))
            t = report.usage_table(rows, [], "kind", meter=m)
            self.assertTrue(any(g.get("window_pct") for g in t["groups"]), t["groups"])
