"""Audit-result records: one immutable record per finished usage row. Numbers and ids only, never log text."""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

_PLUGIN = Path(__file__).resolve().parent.parent
_VENDOR = str(_PLUGIN / "vendor")
if _VENDOR not in sys.path:
    sys.path.insert(0, _VENDOR)

from orch import records  # noqa: E402

from lib import config, prices, scope  # noqa: E402

RTYPE = "audit_result"


def _version() -> str:
    try:
        with open(_PLUGIN / ".claude-plugin" / "plugin.json") as fh:
            return str(json.load(fh).get("version", "unknown"))
    except (OSError, ValueError):
        return "unknown"


PRODUCER = "audit/" + _version()

BASIS = {
    "tokens": "from logs, may run low",
    "dollars": "list price, checked " + prices.CHECKED,
    "harness_cost": "whole run including subagents and side calls, when set",
}


def _key(row) -> list:
    return [row.session_id, row.agent_id, row.start.isoformat()]


def _body(row) -> dict:
    dollars = prices.dollars(row.models[0], row.tokens) if row.models else None
    return {
        "measured": "usage-row",
        "key": _key(row),
        "agent_id": row.agent_id,
        "project": Path(row.project_dir).name,
        "start": row.start.isoformat(),
        "end": row.end.isoformat(),
        "wall_s": row.wall_s,
        "models": list(row.models),
        "tokens": dict(row.tokens),
        "output_estimated": row.output_estimated,
        "tool_calls": row.tool_calls,
        "tool_errors": row.tool_errors,
        "repeated_reads": row.repeated_reads,
        "agent_type": row.agent_type,
        "kind": row.kind,
        "outcome": row.outcome,
        "finished": row.finished,
        "cc_version": row.cc_version,
        "harness_cost_usd": row.harness_cost_usd,
        "dollars_equiv": dollars,
        "basis": dict(BASIS),
    }


def _links(row) -> list:
    return [x for x in (row.receipt_id, row.verdict_id) if x]


def _inside(path: Path, roots: list) -> bool:
    return any(path == r or r in path.parents for r in roots)


def record_rows(rows, cwd: Path, all_projects: bool) -> int:
    """Write one record per finished row not already recorded. Returns how many were written."""
    cwd = Path(cwd)
    root = scope.main_root(cwd)
    roots: list = []
    if root is not None:
        root = root.resolve()
        roots = [root] + [w for w in scope.worktrees(root) if w != root]
    seen: dict = {}  # destination (str root, or "" for the repo) -> set of keys
    written = 0
    for row in rows:
        if not row.finished:
            continue
        project = Path(row.project_dir).resolve()
        if roots and _inside(project, roots):
            dest = None
            dest_id = ""
            read_cwd = str(root)
        elif all_projects:
            digest = hashlib.sha256(row.project_dir.encode()).hexdigest()[:16]
            dest = config.plugin_data_dir() / digest
            dest_id = str(dest)
            read_cwd = str(dest)
        else:
            continue
        if dest_id not in seen:
            existing = records.read_records(RTYPE, read_cwd, root=dest)
            seen[dest_id] = {tuple(r.get("body", {}).get("key") or ()) for r in existing}
        key = tuple(_key(row))
        if key in seen[dest_id]:
            continue
        if dest is None:
            records.write_record(RTYPE, _body(row), cwd=str(root), session_id=row.session_id,
                                 links=_links(row), producer=PRODUCER)
        else:
            records.write_record(RTYPE, _body(row), cwd=read_cwd, session_id=row.session_id,
                                 links=_links(row), producer=PRODUCER, sensitivity="restricted",
                                 root=dest)
        seen[dest_id].add(key)
        written += 1
    return written


def record_compare_side(side_label: str, results_path, table_side: dict, cwd: Path) -> dict:
    """Write one audit-result record for one finished compare side. Numbers and ids only.
    In a git repo it goes to that repo's .records; elsewhere to the plugin data folder, restricted."""
    cwd = Path(cwd)
    body = {
        "measured": "compare-side",
        "side": side_label,
        "cases": table_side.get("cases"),
        "runs": table_side.get("runs"),
        "passes": table_side.get("passes"),
        "pass_rate": table_side.get("pass_rate"),
        "pass_k": table_side.get("pass_k"),
        "tokens_per_pass": table_side.get("tokens_per_pass"),
        "seconds_per_pass": table_side.get("seconds_per_pass"),
        "harness_cost_usd": table_side.get("harness_cost_usd"),
        "judge_not_calibrated": bool(table_side.get("judge_not_calibrated")),
        "results_path": str(results_path),
        "basis": dict(BASIS),
    }
    root = scope.main_root(cwd)
    if root is not None:
        return records.write_record(RTYPE, body, cwd=str(root), producer=PRODUCER)
    dest = config.plugin_data_dir() / hashlib.sha256(str(cwd.resolve()).encode()).hexdigest()[:16]
    return records.write_record(RTYPE, body, cwd=str(dest), producer=PRODUCER,
                                sensitivity="restricted", root=dest)
