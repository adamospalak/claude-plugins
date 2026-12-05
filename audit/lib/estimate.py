"""What will N agents of a kind cost, from past launches of that kind (DESIGN 5.3). Numbers only."""
from __future__ import annotations

import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

MIN_RUNS = 3
SCHEMA = "audit.estimate/1"


def _base(model):
    return model.split("[", 1)[0] if model else model


def _pct(values, q):
    """Linear-interpolated percentile (q in 0..1) of a non-empty list."""
    v = sorted(values)
    pos = (len(v) - 1) * q
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def _range(values):
    return {"median": _pct(values, 0.5), "low": _pct(values, 0.25), "high": _pct(values, 0.75)}


def _per_launch_tokens(launch, agents):
    """Window-share input: per-model token dicts for the launch, scaled to `agents` agents."""
    scale = agents / max(len(launch.agents), 1)
    by_model: dict = {}
    for a in launch.agents:
        model = a.models[0] if a.models else (launch.model or "unknown")
        dst = by_model.setdefault(model, {})
        for k, v in a.tokens.items():
            dst[k] = dst.get(k, 0) + v * scale
    return by_model


def estimate(launches, kind, agents, model=None, meter=None):
    match = [l for l in launches if l.kind == kind and (model is None or _base(l.model) == _base(model))]
    out = {"schema": SCHEMA, "kind": kind, "model": model, "agents": agents, "based_on_runs": len(match),
           "wall_time_min": {"median": None, "low": None, "high": None},
           "tokens": {"median": None, "low": None, "high": None},
           "window_share_pct": None, "basis": ""}
    what = "kind %s" % kind + (" on %s" % model if model else "")
    if len(match) < MIN_RUNS:
        out["basis"] = "too few runs: %d past launches of %s, need %d" % (len(match), what, MIN_RUNS)
        return out
    # Width comes only from past launches that ran several agents: a one-agent launch says nothing about
    # how many run at once. With none, assume all requested agents run together.
    multi = [l.width for l in match if len(l.agents) >= 2]
    width = max(1, int(round(median(multi)))) if multi else max(1, agents)
    waves = max(1, int(math.ceil(agents / width)))
    out["wall_time_min"] = _range([l.wall_s / 60.0 * waves for l in match])
    out["tokens"] = _range([sum(a.total_tokens for a in l.agents) / max(len(l.agents), 1) * agents for l in match])
    basis = "%d past launches of %s; typical width %d, %d waves" % (len(match), what, width, waves)
    if meter is not None:
        shares = []
        notes = []
        for l in match:
            r = meter.share(_per_launch_tokens(l, agents), "weekly")
            if r is not None:
                shares.append(r[0])
                notes.append(r[1])
        if shares:
            out["window_share_pct"] = _range(shares)
            basis += "; window share: " + notes[-1]
    out["basis"] = basis
    return out


def _meter(rows):
    try:
        from . import meter as mod
        path = mod._meter_path()
        if not path:
            return None
        m = mod.Meter(path)
        m.calibrate(rows)
        return m
    except Exception:
        return None


def cli(args) -> int:
    import json
    import subprocess

    from . import link, rowcache, scope
    from .launches import group_launches

    now = datetime.now(timezone.utc)
    logs = scope.session_logs("all", Path.cwd(), now - timedelta(days=30))
    rows = rowcache.rows_for(logs, now)
    root = scope.main_root(Path.cwd())
    # link_rows also sets the fallback kind, so it always runs; a missing records folder is fine
    rows = link.link_rows(rows, (root / ".records") if root is not None else Path("/nonexistent-audit-records"))
    res = estimate(group_launches(rows), args.kind, args.agents, getattr(args, "model", None), _meter(rows))
    if getattr(args, "json", False):
        print(json.dumps(res))
        return 0
    wt, tk, ws = res["wall_time_min"], res["tokens"], res["window_share_pct"]
    if wt["median"] is None:
        print(res["basis"])
        print("based on %d runs" % res["based_on_runs"])
        print("no estimate")
        return 0
    print("wall time: about %.0f min (range %.0f to %.0f)" % (wt["median"], wt["low"], wt["high"]))
    def _m(n):
        return "%.1fM" % (n / 1e6) if n >= 1e6 else "%.0fk" % (n / 1e3)
    print("tokens: about %s (range %s to %s)" % (_m(tk["median"]), _m(tk["low"]), _m(tk["high"])))
    print("window share: " + ("about %.1f%% (range %.1f to %.1f)" % (ws["median"], ws["low"], ws["high"])
                              if ws else "unknown") + "; " + res["basis"])
    return 0
