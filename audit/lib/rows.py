"""The usage row: one per main session and one per subagent. Numbers and ids only, never log text."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

TOKEN_KEYS = ("input", "output", "output_est", "cache_read", "cache_write_5m", "cache_write_1h")


def empty_tokens() -> dict:
    return {k: 0 for k in TOKEN_KEYS}


@dataclass
class UsageRow:
    session_id: str
    agent_id: str | None            # None for the main session
    project_dir: str                # the working directory the log recorded
    start: datetime
    end: datetime
    wall_s: float                   # last timestamp minus first, idle included
    models: list = field(default_factory=list)           # model names, first-seen order
    tokens: dict = field(default_factory=empty_tokens)   # keys TOKEN_KEYS
    output_estimated: bool = False  # True when output_est is an estimate (records without output details)
    tool_calls: int = 0
    tool_errors: int = 0
    repeated_reads: int = 0
    agent_type: str | None = None   # from the subagent meta file
    description: str | None = None  # the subagent's short description, from the meta file
    parent_tool_use_id: str | None = None   # the parent's tool_use id that launched this subagent
    turn_id: str | None = None      # parent assistant message id holding that tool_use; None if parent log missing
    skills: list = field(default_factory=list)           # skills invoked, in order
    finished: bool = False
    cc_version: str = ""
    active_s: float = 0.0           # gaps between timestamps, each capped at fields.ACTIVE_GAP_CAP_S
    harness_cost_usd: float | None = None   # main rows: last cost-state total (whole run); compare sets it from eval results
    kind: str | None = None         # task kind, set by link.py
    outcome: str | None = None      # accept, fix or reject, set by link.py
    receipt_id: str | None = None   # set by link.py when a receipt matched
    verdict_id: str | None = None   # set by link.py when a verdict matched

    @property
    def total_tokens(self) -> int:
        t = self.tokens
        return (t.get("input", 0) + t.get("output_est", 0) + t.get("cache_read", 0)
                + t.get("cache_write_5m", 0) + t.get("cache_write_1h", 0))
