from __future__ import annotations

from dataclasses import dataclass, field

KINDS = ("offer", "not_offered", "info", "unchecked")


@dataclass
class Finding:
    check: str
    key: str
    kind: str  # offer | not_offered | info | unchecked
    title: str
    why: str = ""
    path: str = ""
    label: str = ""
    size_bytes: int = 0
    age_days: float = 0.0
    item: dict = field(default_factory=dict)


GROUPS = {"sessions": "Quiet sessions", "orphans": "Old servers", "worktrees": "Merged worktrees",
          "branches": "Merged branches", "logs": "Test logs"}
