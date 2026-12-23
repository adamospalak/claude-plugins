"""Count steps in a plan file or a markdown checklist. Standard library only."""
from __future__ import annotations

import re
from typing import List, NamedTuple, Tuple


class NoSteps(ValueError):
    """The text has no steps to count. Never reported as 0 percent."""


class Count(NamedTuple):
    source: str
    unit: str
    done: int
    total: int
    dropped: int
    groups: List[Tuple[str, int, int]]
    open_tasks: int


FENCE = re.compile(r"^\s*(```|~~~)")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
BOX = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+\[([ xX])\]\s+(.*)$")  # bullets and numbered lists
STRUCK = re.compile(r"~~.+~~")


def _lines_outside_code(text):
    fenced = None
    for line in text.splitlines():
        m = FENCE.match(line)
        if m:
            if fenced is None:
                fenced = m.group(1)
            elif m.group(1) == fenced:
                fenced = None
            continue
        if fenced is None:
            yield line


def _sections(text):
    """Map a level 2 heading to its lines, code blocks removed."""
    out = {}
    cur = None
    for line in _lines_outside_code(text):
        m = HEADING.match(line)
        if m and len(m.group(1)) == 2:
            cur = m.group(2).strip()
            out[cur] = []
        elif cur is not None:
            out[cur].append(line)
    return out


def _count_plan(text):
    secs = _sections(text)
    cps = secs.get("Checkpoints")
    if cps is None:
        return None
    order = []      # checkpoint ids in order
    tasks = {}      # id -> set of task ids
    dropped = set()
    cur = None
    for line in cps:
        m = HEADING.match(line)
        if m and len(m.group(1)) == 3:
            cm = re.match(r"(~~)?\s*(C-\d+)\b", m.group(2))
            if cm:
                cur = cm.group(2)
                if cur not in tasks:
                    order.append(cur)
                    tasks[cur] = set()
                if cm.group(1) or STRUCK.search(m.group(2)):
                    dropped.add(cur)
            else:
                cur = None
            continue
        tm = re.match(r"^\s*[-*+]\s+Tasks:\s*(.*)$", line)
        if tm and cur:
            tasks[cur].update(re.findall(r"T-\d+", tm.group(1)))
    if not order:
        return None
    done_ids = set()
    for line in secs.get("Progress", []):
        pm = re.match(r"^\s*(?:[-*+]\s+)?(C-\d+) done\b", line)
        if pm:
            done_ids.add(pm.group(1))
    live = [c for c in order if c not in dropped]
    done = [c for c in live if c in done_ids]
    open_tasks = set()
    for c in live:
        if c not in done_ids:
            open_tasks |= tasks[c]
    return Count("plan.md", "checkpoints", len(done), len(live), len(dropped), [], len(open_tasks))


def _count_boxes(text):
    groups = []
    name = "Top"
    stats = {}
    dropped = 0
    for line in _lines_outside_code(text):
        h = HEADING.match(line)
        if h:
            name = h.group(2).strip()
            continue
        b = BOX.match(line)
        if not b:
            continue
        label = b.group(2).strip()
        if STRUCK.search(label):
            dropped += 1
            continue
        if name not in stats:
            stats[name] = [0, 0]
            groups.append(name)
        stats[name][1] += 1
        if b.group(1) in "xX":
            stats[name][0] += 1
    done = sum(s[0] for s in stats.values())
    total = sum(s[1] for s in stats.values())
    if total == 0:
        raise NoSteps("no steps found")
    return Count("checkboxes", "steps", done, total, dropped,
                 [(g, stats[g][0], stats[g][1]) for g in groups], total - done)


def count(text: str) -> Count:
    plan = _count_plan(text)
    if plan is not None and plan.total > 0:
        return plan
    return _count_boxes(text)
