"""Read one session log (and its subagent logs) into usage rows. Numbers and ids only, never text."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from . import fields as F
from .rows import UsageRow, empty_tokens


class LogFormatError(Exception):
    """A log does not match the pinned fields; names the missing key and the file."""

    def __init__(self, field: str, path):
        super().__init__("log format error: missing %s in %s" % (field, path))
        self.field = field
        self.path = path


def _ts(s) -> datetime:
    d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _utc(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _load(path: Path):
    """Return (records, partial). A bad last line is skipped; an earlier one raises."""
    lines = [ln for ln in path.read_text(encoding="utf-8").split("\n") if ln.strip()]
    recs, partial = [], False
    for i, ln in enumerate(lines):
        try:
            rec = json.loads(ln)
        except ValueError:
            if i == len(lines) - 1:
                partial = True
                continue
            raise LogFormatError("json", path)
        if isinstance(rec, dict):
            recs.append(rec)
    return recs, partial


def _meta(path: Path) -> dict:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _stretches(recs: list, path: Path) -> list:
    """Split a main log's records into stretches at gaps over MAIN_IDLE_FINISHED_S between
    consecutive timestamps; records without a timestamp stay with the stretch they follow."""
    out: list = [[]]
    last = None
    for rec in recs:
        if F.TIMESTAMP in rec:
            try:
                t = _ts(rec[F.TIMESTAMP])
            except ValueError:
                raise LogFormatError(F.TIMESTAMP, path)
            if last is not None and (t - last).total_seconds() > F.MAIN_IDLE_FINISHED_S and out[-1]:
                out.append([])
            last = t
        out[-1].append(rec)
    return out


def _parse(path: Path, recs: list, partial: bool, now: datetime, session_id: str = ""):
    """Fold records into a partly filled UsageRow plus the tool_use id -> message id map."""
    by_id: dict = {}      # message id -> record whose usage wins (the last)
    order: list = []
    blocks: dict = {}     # message id -> content blocks across its records
    think_chars: dict = {}
    tool_ids: dict = {}
    errors = 0
    stamps, models = [], []
    for rec in recs:
        if F.TIMESTAMP in rec:
            try:
                stamps.append(_ts(rec[F.TIMESTAMP]))
            except ValueError:
                raise LogFormatError(F.TIMESTAMP, path)
        if rec.get(F.TYPE) == F.RECORD_COST_STATE or rec.get(F.TYPE) == "user":
            content = (rec.get(F.MESSAGE) or {}).get(F.MSG_CONTENT) if isinstance(rec.get(F.MESSAGE), dict) else None
            for b in content if isinstance(content, list) else []:
                if isinstance(b, dict) and b.get(F.BLOCK_TYPE) == F.BLOCK_TOOL_RESULT and b.get(F.TOOL_RESULT_IS_ERROR) is True:
                    errors += 1
            continue
        if rec.get(F.TYPE) != "assistant":
            continue
        msg = rec.get(F.MESSAGE)
        if not isinstance(msg, dict):
            raise LogFormatError(F.MESSAGE, path)
        if msg.get(F.MSG_MODEL) == F.MODEL_SYNTHETIC:
            continue
        usage = msg.get(F.MSG_USAGE)
        if not isinstance(usage, dict):
            raise LogFormatError(F.MSG_USAGE, path)
        for key in (F.USAGE_INPUT, F.USAGE_OUTPUT):
            if key not in usage:
                raise LogFormatError(key, path)
        if F.MSG_ID not in msg:
            raise LogFormatError(F.MSG_ID, path)
        mid = msg[F.MSG_ID]
        if mid not in by_id:
            order.append(mid)
            blocks[mid] = []
            think_chars[mid] = 0
        by_id[mid] = rec
        if msg.get(F.MSG_MODEL) and msg[F.MSG_MODEL] not in models:
            models.append(msg[F.MSG_MODEL])
        content = msg.get(F.MSG_CONTENT)
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get(F.BLOCK_TYPE) == F.BLOCK_TOOL_USE:
                if b.get(F.TOOL_USE_ID) not in tool_ids:
                    tool_ids[b.get(F.TOOL_USE_ID)] = mid
                    blocks[mid].append(b)
            elif b.get(F.BLOCK_TYPE) == F.BLOCK_THINKING:
                think_chars[mid] += len(b.get(F.BLOCK_THINKING) or "")

    tokens = empty_tokens()
    estimated = False
    for mid in order:
        u = by_id[mid][F.MESSAGE][F.MSG_USAGE]
        out = u[F.USAGE_OUTPUT]
        tokens["input"] += u[F.USAGE_INPUT]
        tokens["output"] += out
        if F.USAGE_OUTPUT_DETAILS in u:
            tokens["output_est"] += out
        else:
            tokens["output_est"] += out + think_chars[mid] // 4
            estimated = True
        tokens["cache_read"] += u.get(F.USAGE_CACHE_READ, 0) or 0
        split = u.get(F.USAGE_CACHE_CREATION_SPLIT)
        if isinstance(split, dict):
            tokens["cache_write_5m"] += split.get(F.USAGE_CACHE_5M, 0) or 0
            tokens["cache_write_1h"] += split.get(F.USAGE_CACHE_1H, 0) or 0
        elif u.get(F.USAGE_CACHE_CREATION):
            # Total without the TTL split: count it as 5 minute writes, the dearer-than-read default.
            tokens["cache_write_5m"] += u[F.USAGE_CACHE_CREATION] or 0

    calls, skills, keys = 0, [], {}
    for mid in order:
        for b in blocks[mid]:
            calls += 1
            name, inp = b.get(F.TOOL_USE_NAME), b.get(F.TOOL_USE_INPUT) or {}
            key = None
            if name == F.TOOL_READ:
                key = (name, inp.get(F.INPUT_FILE_PATH))
            elif name in (F.TOOL_GREP, F.TOOL_GLOB):
                key = (name, inp.get(F.INPUT_PATTERN), inp.get(F.INPUT_PATH))
            elif name == F.TOOL_SKILL and inp.get(F.INPUT_SKILL):
                skills.append(inp[F.INPUT_SKILL])
            if key:
                keys[key] = keys.get(key, 0) + 1

    ordered = sorted(stamps)
    active = sum(min((b - a).total_seconds(), F.ACTIVE_GAP_CAP_S) for a, b in zip(ordered, ordered[1:]))
    start = min(stamps) if stamps else _utc(now)
    end = max(stamps) if stamps else _utc(now)
    first = recs[0] if recs else {}
    row = UsageRow(
        session_id=session_id or str(first.get(F.SESSION_ID) or path.stem),
        agent_id=None,
        project_dir=str(next((r[F.CWD] for r in recs if F.CWD in r), "")),
        start=start, end=end, wall_s=(end - start).total_seconds(), active_s=active,
        models=models, tokens=tokens, output_estimated=estimated,
        tool_calls=calls, tool_errors=errors,
        repeated_reads=sum(n - 1 for n in keys.values()),
        skills=skills,
        cc_version=str((recs[-1].get(F.VERSION) if recs else "") or ""),
    )
    return row, tool_ids, partial


def read_session(path: Path, now: datetime) -> list:
    """Main row plus one row per subagent log; subagent rows only when the main log is missing."""
    path = Path(path)
    now = _utc(now)
    sub_dir = path.parent / path.stem / "subagents"
    tool_ids: dict = {}
    rows: list = []
    if path.exists():
        recs, partial = _load(path)
        sid = str(next((r[F.SESSION_ID] for r in recs if r.get(F.SESSION_ID)), "") or path.stem)
        groups = _stretches(recs, path)
        for i, grp in enumerate(groups):
            last = i == len(groups) - 1
            row, tids, _ = _parse(path, grp, partial and last, now, sid)
            tool_ids.update(tids)
            if last:
                # The harness total is the whole run's; trust it only when nothing was logged after it.
                after = None
                for r in grp:
                    if r.get(F.TYPE) == F.RECORD_COST_STATE and F.COST_TOTAL in r:
                        after = float(r[F.COST_TOTAL])
                    elif r.get(F.TYPE) == "assistant" and (r.get(F.MESSAGE) or {}).get(F.MSG_MODEL) != F.MODEL_SYNTHETIC:
                        after = None
                row.harness_cost_usd = after
                row.finished = (not partial) and (now - _utc(row.end)).total_seconds() > F.MAIN_IDLE_FINISHED_S
            else:
                row.finished = True
            rows.append(row)
    elif not sub_dir.is_dir():
        raise FileNotFoundError(str(path))
    if sub_dir.is_dir():
        for sp in sorted(sub_dir.glob("agent-*.jsonl")):
            recs, partial = _load(sp)
            row, _, partial = _parse(sp, recs, partial, now)
            aid = sp.stem[len("agent-"):]
            meta = _meta(sp.with_name(sp.stem + ".meta.json"))
            row.agent_id = aid
            row.agent_type = meta.get(F.META_AGENT_TYPE)
            row.description = meta.get(F.META_DESCRIPTION)
            row.parent_tool_use_id = meta.get(F.META_TOOL_USE_ID)
            row.turn_id = tool_ids.get(row.parent_tool_use_id)
            row.finished = bool(meta.get(F.META_FINISHED)) and not partial
            rows.append(row)
    return rows
