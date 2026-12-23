"""Draw the grouped progress block. Standard library only."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

LABEL_W = 21
BAR_W = 20
DEFAULT_AGENT, DEFAULT_YOU = 0.10, 0.15


class BadInput(ValueError):
    """Bad input; the CLI exits 2."""


def rates(env):
    out = []
    for key, default in (("PROGRESS_HOURS_AGENT", DEFAULT_AGENT), ("PROGRESS_HOURS_YOU", DEFAULT_YOU)):
        raw = env.get(key)
        if raw in (None, ""):
            out.append(default)
            continue
        try:
            v = float(raw)
        except ValueError:
            raise BadInput("%s is not a number: %r" % (key, raw))
        if v < 0:
            raise BadInput("%s must not be negative" % key)
        out.append(v)
    return out[0], out[1]


def round_h(h):
    """Nearest 0.1 h below 1 h, nearest 0.5 h from 1 h up."""
    if h < 1:
        return int(h * 10 + 0.5) / 10
    return int(h * 2 + 0.5) / 2


def fmt_h(h):
    r = round_h(h)
    return "~%g h left" % r if r > 0 else ""


def bar(pct):
    n = int(pct * BAR_W / 100.0 + 0.5)
    return "\u2588" * n + "\u2591" * (BAR_W - n)


def line(label, pct, tail=""):
    s = "%-*s %s %3d%%" % (LABEL_W, label, bar(pct), int(pct + 0.5))
    return (s + "  " + tail).rstrip()


def _count_text(c):
    try:
        return "%d of %d %s" % (int(c["done"]), int(c["total"]), c.get("unit", "steps"))
    except (KeyError, TypeError, ValueError):
        raise BadInput("count needs done, total and optional unit: %r" % (c,))


def _count_pct(c):
    _count_text(c)
    done, total = c["done"], c["total"]
    if total <= 0 or not 0 <= done <= total:
        raise BadInput("count must have 0 <= done <= total and total > 0: %r" % (c,))
    return 100.0 * done / total


def _pct(st):
    """A stage's percent. With a count, it comes from the count; a done that disagrees is refused."""
    pct = st.get("done")
    if st.get("count"):
        from_count = _count_pct(st["count"])
        if pct is None:
            st["done"] = from_count
            return from_count
        if isinstance(pct, (int, float)) and not isinstance(pct, bool) and abs(pct - from_count) > 1:
            raise BadInput("done %r disagrees with its count %r" % (pct, st["count"]))
    if isinstance(pct, bool) or not isinstance(pct, (int, float)) or not 0 <= pct <= 100:
        raise BadInput("done must be 0 to 100: %r" % (pct,))
    return pct


def _steps(obj, key):
    v = obj.get(key, 0)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
        raise BadInput("%s must be a number of 0 or more: %r" % (key, v))
    return v


def render(d, env=None):
    """Return (text, log record). Raises BadInput."""
    env = os.environ if env is None else env
    h_agent, h_you = rates(env)
    try:
        project, fw, cats = d["project"], d["finished_when"], d["categories"]
        labels = []
        for c in cats:
            labels.append(c["name"])
            labels += ["  " + s["name"] for s in c["stages"]]
    except (KeyError, TypeError) as e:
        raise BadInput("bad input: %r" % (e,))
    labels.append("Overall")
    for lab in labels:
        if len(lab) > LABEL_W:
            raise BadInput("label too long (%d > %d): %r" % (len(lab), LABEL_W, lab.strip()))
    outstanding = d.get("outstanding", [])
    for o in outstanding:
        if o.get("owner") not in ("you", "agent"):
            raise BadInput("owner must be 'you' or 'agent': %r" % (o.get("owner"),))

    def hours(a, y):
        return a * h_agent + y * h_you

    def weight(st, a, y):
        done = st["done"] / 100.0
        if done >= 1:
            return h_agent or 1.0
        return max(hours(a, y), h_agent or 1.0) / (1 - done)

    out = []
    head = str(project).upper()
    if d.get("due"):
        head = head.ljust(LABEL_W + 1 + BAR_W - 3) + "due " + str(d["due"])
    out += [head, ""]

    tw = tdone = tag = tyou = 0.0
    body = []
    for c in cats:
        cw = cdone = cag = cyou = 0.0
        stage_lines = []
        for s in c["stages"]:
            pct = _pct(s)
            a, y = _steps(s, "open_agent_steps"), _steps(s, "open_your_steps")
            w = weight(s, a, y)
            cw += w
            cdone += w * pct
            cag += a
            cyou += y
            tail = s.get("note") or (_count_text(s["count"]) if s.get("count") else "")
            stage_lines.append(line("  " + s["name"], pct, tail))
        cpct = cdone / cw if cw else 0
        if c.get("count"):
            cpct = _count_pct(c["count"])  # the bar must agree with the count printed beside it
            cdone = cw * cpct
        ctail = _count_text(c["count"]) if c.get("count") else fmt_h(hours(cag, cyou))
        body.append(line(c["name"], cpct, ctail))
        body += stage_lines
        tw += cw
        tdone += cdone
        tag += cag
        tyou += cyou
    overall = tdone / tw if tw else 0
    out.append(line("Overall", overall, fmt_h(hours(tag, tyou))))
    out.append("")
    out += body
    out.append("")
    out.append("STILL OUTSTANDING   finished when " + str(fw))
    wid = max([len(str(o["item"])) for o in outstanding] + [1])
    for i, o in enumerate(outstanding, 1):
        hx = ""
        if o["owner"] == "agent":
            hx = "  " + fmt_h(hours(o.get("steps", 1), 0)).replace(" left", "")
        out.append(("%d  %-*s  %-5s%s" % (i, wid, o["item"], o["owner"], hx)).rstrip())
    if tyou:
        n = int(tyou) if tyou == int(tyou) else tyou
        out += ["", "Waiting on you: %s step%s" % (n, "" if n == 1 else "s")]
    if d.get("source"):
        out += ["", "Source: " + str(d["source"])]
    text = "\n".join(out) + "\n"
    rec = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "project": project, "overall_done": round(overall, 1),
           "rate_agent_h": h_agent, "rate_you_h": h_you,
           "est_left_h": round(hours(tag, tyou), 2), "your_steps": tyou, "input": d}
    return text, rec


def log_path(env=None):
    env = os.environ if env is None else env
    base = env.get("CLAUDE_PLUGIN_DATA") or os.path.join(os.path.expanduser("~"), ".local", "share", "agent-progress")
    return os.path.join(base, "progress.jsonl")


def append_log(rec, env=None):
    p = log_path(env)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
