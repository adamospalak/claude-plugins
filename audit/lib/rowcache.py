"""Cache of usage rows per session log, so a repeat run rereads only logs that changed."""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, fields
from datetime import datetime
from pathlib import Path

from . import config
from .reader import read_session
from .rows import UsageRow

CACHE_VERSION = 1
_DATES = ("start", "end")


def _entry_path(log: Path) -> Path:
    digest = hashlib.sha256(str(log).encode("utf-8")).hexdigest()[:16]
    return config.plugin_data_dir() / "rowcache" / (digest + ".json")


def _key(log: Path) -> list:
    """(mtime, size) of the log and of every file under its subagents folder."""
    out = []
    sub = log.parent / log.stem / "subagents"
    files = [log] + (sorted(sub.glob("*")) if sub.is_dir() else [])
    for f in files:
        try:
            st = f.stat()
        except OSError:
            out.append([f.name, None, None])
            continue
        out.append([f.name, st.st_mtime_ns, st.st_size])
    return out


def _dump(row: UsageRow) -> dict:
    d = asdict(row)
    for k in _DATES:
        d[k] = d[k].isoformat()
    return d


def _load(d: dict) -> UsageRow:
    names = {f.name for f in fields(UsageRow)}
    d = {k: v for k, v in d.items() if k in names}
    for k in _DATES:
        d[k] = datetime.fromisoformat(d[k])
    return UsageRow(**d)


def _read_cached(path: Path, key: list):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("version") != CACHE_VERSION or data.get("key") != key:
            return None
        return [_load(d) for d in data["rows"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _rows_for_one(log: Path, now: datetime) -> list:
    log = Path(log)
    entry = _entry_path(log)
    key = _key(log)
    rows = _read_cached(entry, key)
    if rows is not None:
        return rows
    rows = read_session(log, now)          # LogFormatError passes through, nothing cached
    if rows and all(r.finished for r in rows):
        try:
            entry.parent.mkdir(parents=True, exist_ok=True)
            entry.write_text(json.dumps({"version": CACHE_VERSION, "key": key, "rows": [_dump(r) for r in rows]}),
                             encoding="utf-8")
        except OSError:
            pass
    return rows


def rows_for(logs, now: datetime) -> list:
    out: list = []
    for log in logs:
        out.extend(_rows_for_one(log, now))
    return out
