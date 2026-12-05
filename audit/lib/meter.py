"""Statusline meter tap and window share (DESIGN 5.5). Numbers only, never log text."""
from __future__ import annotations

import json
import os
from bisect import bisect_right
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from statistics import median

from lib import prices

WINDOWS = ("weekly", "five_hour")
MIN_SESSIONS = 3


def _meter_path():
    return os.environ.get("AUDIT_METER_FILE") or os.environ.get("CLAUDE_PLUGIN_OPTION_METER_FILE") or None


def _window(rl, key):
    w = rl.get(key) if isinstance(rl, dict) else None
    if not isinstance(w, dict):
        return None, None
    pct = w.get("used_percentage")
    if isinstance(pct, bool) or not isinstance(pct, (int, float)):
        return None, None
    return pct, w.get("resets_at")


def tap_cli(stdin, stdout) -> int:
    """Append one reading from statusline JSON. A statusline must never break: always returns 0."""
    try:
        data = json.loads(stdin.read())
        path = _meter_path()
        if not path or not isinstance(data, dict):
            return 0
        rl = data.get("rate_limits")
        f_pct, f_reset = _window(rl, "five_hour")
        w_pct, w_reset = _window(rl, "seven_day")
        if f_pct is None and w_pct is None:
            return 0
        line = {"t": datetime.now(timezone.utc).isoformat(), "five_hour_pct": f_pct,
                "five_hour_resets_at": f_reset, "weekly_pct": w_pct, "weekly_resets_at": w_reset}
        with open(path, "a") as f:
            f.write(json.dumps(line) + "\n")
    except Exception:
        pass
    return 0


def _parse_t(s):
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _aware(d):
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


@dataclass
class Calibration:
    pct_per_dollar: dict = field(default_factory=dict)   # window -> median pct per list-price dollar
    sessions: dict = field(default_factory=dict)         # window -> count of sessions behind it
    hours: dict = field(default_factory=dict)            # window -> their summed hours


class Meter:
    def __init__(self, path):
        self.path = Path(path) if path else None
        self.readings = []
        self.calibration = None
        if self.path and self.path.is_file():
            try:
                lines = self.path.read_text().splitlines()
            except OSError:
                lines = []
            for ln in lines:
                try:
                    d = json.loads(ln)
                    d["_t"] = _parse_t(d["t"])
                except Exception:
                    continue
                if isinstance(d, dict):
                    self.readings.append(d)
            self.readings.sort(key=lambda d: d["_t"])

    def now(self):
        for d in reversed(self.readings):
            if isinstance(d.get("five_hour_pct"), (int, float)):
                return d["five_hour_pct"], d.get("five_hour_resets_at")
        return None

    def _sessions(self, rows):
        by = {}
        for r in rows:
            by.setdefault(r.session_id, []).append(r)
        out = []
        for sid, rs in by.items():
            start = min(_aware(r.start) for r in rs)
            end = max(_aware(r.end) for r in rs)
            out.append((sid, start, end, rs))
        out.sort(key=lambda x: x[1])
        return out

    def calibrate(self, rows):
        if not self.readings:
            return None
        sessions = self._sessions(rows)
        clean = []
        for i, (sid, s, e, rs) in enumerate(sessions):
            if any(j != i and s2 < e and s < e2 for j, (_, s2, e2, _) in enumerate(sessions)):
                continue
            total = 0.0
            for r in rs:
                dol = prices.dollars(r.models[0], r.tokens) if r.models else None
                if dol is None:
                    total = None
                    break
                total += dol
            if total:
                clean.append((s, e, total))
        cal = Calibration()
        for win in WINDOWS:
            pts = [d for d in self.readings if isinstance(d.get(win + "_pct"), (int, float))]
            times = [d["_t"] for d in pts]
            ratios, hours = [], 0.0
            for s, e, dol in clean:
                i = bisect_right(times, s) - 1                 # last reading at or before the start
                j = next((k for k in range(len(times)) if times[k] >= e), None)   # first at or after the end
                if i < 0 or j is None:
                    continue
                a, b = pts[i], pts[j]
                ra, rb = a.get(win + "_resets_at"), b.get(win + "_resets_at")
                if ra is None or ra != rb:
                    continue
                ratios.append((b[win + "_pct"] - a[win + "_pct"]) / dol)
                hours += (e - s).total_seconds() / 3600
            if len(ratios) >= MIN_SESSIONS:
                cal.pct_per_dollar[win] = median(ratios)
                cal.sessions[win] = len(ratios)
                cal.hours[win] = hours
        self.calibration = cal if cal.pct_per_dollar else None
        return self.calibration

    def share(self, tokens_by_model, window="weekly"):
        cal = self.calibration
        if cal is None or window not in cal.pct_per_dollar:
            return None
        total = 0.0
        for model, tok in tokens_by_model.items():
            d = prices.dollars(model, tok)
            if d is not None:
                total += d
        pct = total * cal.pct_per_dollar[window]
        basis = ("calibrated on %d sessions, %.1f single-session hours; account-wide; other machines not seen"
                 % (cal.sessions[window], cal.hours[window]))
        return pct, basis


def from_env(rows):
    """A calibrated Meter from the configured meter file, or None (no file set, unreadable, too little history)."""
    try:
        path = _meter_path()
        if not path:
            return None
        m = Meter(path)
        m.calibrate(rows)
        return m
    except Exception:
        return None
