"""audit usage: group usage rows into one table and render it. Numbers and ids only, never log text."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from . import prices

BY_KEYS = ("kind", "skill", "agent", "model", "outcome", "day")
FROM_LOGS = "from logs, may run low"


def _local_date(dt) -> str:
    return dt.astimezone().date().isoformat()


def _first_model(r):
    return r.models[0] if r.models else None


def _key(r, by: str) -> str:
    if by == "kind":
        return r.kind or "other"
    if by == "skill":
        return r.skills[0] if r.skills else "no skill"
    if by == "agent":
        return "main" if r.agent_id is None else (r.agent_type or "unknown")
    if by == "model":
        return _first_model(r) or "unknown"
    if by == "outcome":
        return r.outcome or "no verdict"
    if by == "day":
        return _local_date(r.start)
    raise ValueError("unknown grouping: %s" % by)


def _dollars(r):
    if r.total_tokens == 0:
        return 0.0          # an idle stretch with no assistant turn costs nothing, it is not an unknown model
    m = _first_model(r)
    return None if m is None else prices.dollars(m, r.tokens)


def _harness(rows):
    mains = [r for r in rows if r.agent_id is None and r.harness_cost_usd is not None]
    if not mains:
        return None
    ids = {r.session_id for r in mains}
    log_usd = sum(d for d in (_dollars(r) for r in rows if r.session_id in ids) if d is not None)
    harness = sum(r.harness_cost_usd for r in mains)
    return {"runs": len(ids), "harness_usd": harness, "log_usd": log_usd,
            "ratio": (harness / log_usd) if log_usd else None}


def usage_table(rows, launches, by: str, meter=None, since=None, now=None) -> dict:
    mains = [r for r in rows if r.agent_id is None]
    subs = [r for r in rows if r.agent_id is not None]
    unknown = 0
    buckets: dict = {}
    for r in rows:
        buckets.setdefault(_key(r, by), []).append(r)
    groups = []
    basis = None
    for name, rs in buckets.items():
        usd = 0.0
        for r in rs:
            d = _dollars(r)
            if d is None:
                unknown += 1
            else:
                usd += d
        pct = None
        if meter is not None:
            by_model: dict = {}
            for r in rs:
                m = _first_model(r)
                if m is not None:
                    # Meter.share prices token dicts (rows.TOKEN_KEYS) per model, never a bare total
                    acc = by_model.setdefault(m, {})
                    for k, v in r.tokens.items():
                        acc[k] = acc.get(k, 0) + v
            share = meter.share(by_model)
            if share is not None:
                pct = share[0]
                basis = basis or share[1]
        withv = [r for r in rs if r.outcome]
        groups.append({
            "group": name,
            "runs": len({r.session_id for r in rs}),
            "agents": sum(1 for r in rs if r.agent_id is not None),
            "tokens": sum(r.total_tokens for r in rs),
            "time_s": sum(r.active_s for r in rs),
            "window_pct": pct,
            "dollars_equiv": usd,
            "accepted": sum(1 for r in withv if r.outcome == "accept"),
            "total": len(withv),
        })
    groups.sort(key=lambda g: -g["tokens"])
    big = None
    if launches:
        l = max(launches, key=lambda x: (len(x.agents), sum(a.total_tokens for a in x.agents)))
        big = {"date": _local_date(min(a.start for a in l.agents)), "agents": len(l.agents),
               "tokens": sum(a.total_tokens for a in l.agents), "kind": l.kind or "other",
               "session_id": l.session_id}
    reads = None
    total_reads = sum(r.repeated_reads for r in rows)
    if total_reads:
        top = max(rows, key=lambda r: r.repeated_reads)
        reads = {"total": total_reads, "session_id": top.session_id}
    period = None
    if rows:
        period = {"start": _local_date(since if since is not None else min(r.start for r in rows)),
                  "end": _local_date(now if now is not None else max(r.end for r in rows))}
    return {
        "period": period, "by": by, "sessions": len({r.session_id for r in mains}), "subagents": len(subs),
        "wall_hours": sum(r.wall_s for r in mains) / 3600.0,
        "active_hours": sum(r.active_s for r in mains) / 3600.0,
        "groups": groups, "window_basis": basis,
        "unknown_model_rows": unknown, "biggest_launch": big, "repeated_reads": reads,
        "harness": _harness(rows),
    }


def _tok(n: int) -> str:
    if n >= 1_000_000:
        return "%.1fM" % (n / 1e6)
    if n >= 1_000:
        return "%.1fk" % (n / 1e3)
    return str(n)


def _time(s: float) -> str:
    return "%.1f h" % (s / 3600.0) if s >= 3600 else "%d min" % round(s / 60.0)


def render(t: dict) -> str:
    p = t["period"]
    span = "%s to %s" % (p["start"], p["end"]) if p else "no rows"
    lines = ["%s: %d sessions, %d subagents, %.1f h active in main sessions (%.0f h open)." %
             (span, t["sessions"], t["subagents"], t.get("active_hours", 0.0), t["wall_hours"])]
    has_window = any(g["window_pct"] is not None for g in t["groups"])
    if has_window and t.get("window_basis"):
        lines.append("Window share: %s" % t["window_basis"])
    lines.append("")
    head = [t["by"], "runs", "agents", "tokens", "time"]
    if has_window:
        head.append("est. window")
    head += ["list $", "accepted"]
    body = []
    for g in t["groups"]:
        r = [g["group"], str(g["runs"]), str(g["agents"]), _tok(g["tokens"]), _time(g["time_s"])]
        if has_window:
            r.append("-" if g["window_pct"] is None else "~%d%%" % round(g["window_pct"]))
        r.append("$%.2f" % g["dollars_equiv"])
        r.append("%d/%d" % (g["accepted"], g["total"]) if g["total"] else "-")
        body.append(r)
    widths = [max(len(x[i]) for x in [head] + body) for i in range(len(head))]
    for r in [head] + body:
        lines.append("  ".join(c.ljust(w) if i == 0 else c.rjust(w)
                               for i, (c, w) in enumerate(zip(r, widths))).rstrip())
    b = t["biggest_launch"]
    if b:
        lines.append("Biggest launch: %s, %d agents, %s tokens, kind %s." %
                     (b["date"], b["agents"], _tok(b["tokens"]), b["kind"]))
    rd = t["repeated_reads"]
    if rd:
        lines.append("Repeated reads: %d across the runs, most in session %s." %
                     (rd["total"], rd["session_id"]))
    lines.append("List-price dollars are %s." % FROM_LOGS)
    if t["unknown_model_rows"]:
        lines.append("%d rows with an unknown model are left out of the dollars." %
                     t["unknown_model_rows"])
    h = t["harness"]
    if h:
        ratio = "n/a" if h["ratio"] is None else "%.2f" % h["ratio"]
        lines.append("For %d runs with a harness total: harness total $%.2f (whole run: main, "
                     "subagents, side calls), log list price for the same runs $%.2f, ratio %s." %
                     (h["runs"], h["harness_usd"], h["log_usd"], ratio))
    return "\n".join(lines)


def cli(args, logs, since, now) -> int:
    from .reader import LogFormatError, read_session
    from .launches import group_launches
    from .link import link_rows
    from . import scope

    rows = []
    for path in logs:
        try:
            rows.extend(read_session(Path(path), now))
        except LogFormatError as e:
            if args.json:
                print(json.dumps({"error": str(e), "field": e.field, "path": str(e.path)}))
            else:
                print(str(e), file=sys.stderr)
            return 1
        except FileNotFoundError:
            continue
    rows = [r for r in rows if r.end >= since]
    # link_rows also sets the fallback kind (description, skill, agent type, chat), so it always runs;
    # a missing records folder only means no receipts and no outcomes.
    root = None if args.all_projects else scope.main_root(Path.cwd())
    rows = link_rows(rows, (root / ".records") if root is not None else Path(os.devnull) / "none")
    from .meter import from_env
    table = usage_table(rows, group_launches(rows), args.by, meter=from_env(rows), since=since, now=now)
    if args.record:
        from .recording import record_rows
        table["recorded"] = record_rows(rows, Path.cwd(), args.all_projects)
    if args.json:
        print(json.dumps(table))
    else:
        print(render(table))
        if args.record:
            print("Recorded %d new audit-result records (finished rows only; reruns add nothing)."
                  % table["recorded"])
    return 0
