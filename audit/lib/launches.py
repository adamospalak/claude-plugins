"""Group subagent rows into launches: one launch per (session, parent assistant turn)."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .rows import UsageRow

UNKNOWN = "unknown"


@dataclass
class Launch:
    session_id: str
    turn_id: str
    kind: str | None
    model: str | None
    agents: list[UsageRow]
    width: int
    wall_s: float


def _most_common(values):
    """Most common value; ties go to the first seen. None when empty."""
    if not values:
        return None
    counts = Counter(values)
    best = max(counts.values())
    for v in values:
        if counts[v] == best:
            return v
    return None


def _width(agents) -> int:
    # Ends sort before starts at the same instant: touching intervals do not overlap.
    events = []
    for a in agents:
        events.append((a.start, 1))
        events.append((a.end, 0))
    events.sort(key=lambda e: (e[0], e[1]))
    cur = best = 0
    for _, is_start in events:
        cur += 1 if is_start else -1
        best = max(best, cur)
    return best


def group_launches(rows: list[UsageRow]) -> list[Launch]:
    groups: dict = {}
    for r in rows:
        if r.agent_id is None:
            continue
        key = (r.session_id, r.turn_id if r.turn_id is not None else UNKNOWN)
        groups.setdefault(key, []).append(r)
    out = []
    for (sid, turn), agents in groups.items():
        start = min(a.start for a in agents)
        end = max(a.end for a in agents)
        out.append(Launch(
            session_id=sid, turn_id=turn,
            kind=_most_common([a.kind for a in agents if a.kind is not None]),
            model=_most_common([a.models[0] for a in agents if a.models]),
            agents=agents, width=_width(agents),
            wall_s=(end - start).total_seconds(),
        ))
    out.sort(key=lambda l: min(a.start for a in l.agents))
    return out
