"""Session logs: only logs of test projects under a temp path are offered, once untouched for days."""
from __future__ import annotations

from typing import Optional

from ..model import Finding
from ..system import SysError

CHECK = "logs"
TEMP_PREFIXES = ("-private-tmp-", "-tmp-", "-private-var-folders-")


def run(sys, cfg: dict, last: Optional[dict]) -> list:
    """`last` is the previous run's info item ({"total_bytes": n}) or None. Reads sizes through Sys, never a log."""
    try:
        rows = sys.log_folders()
    except SysError as e:
        return [Finding(CHECK, "logs:unchecked", "unchecked", "Session logs could not be checked", why=str(e))]
    days_old = cfg.get("days_old", 14)
    now = sys.now()
    out, total = [], 0
    for r in rows:
        total += r["bytes"]
        name = r["name"]
        if not name.startswith(TEMP_PREFIXES):
            continue
        age = (now - r["newest"]).total_seconds() / 86400.0
        if age < days_old:
            continue
        out.append(Finding(CHECK, "logs:" + name, "offer", name, why="test project logs, untouched %d days" % int(age),
                           path=r["path"], size_bytes=r["bytes"], age_days=age,
                           item={"name": name, "path": r["path"], "bytes": r["bytes"],
                                 "newest": r["newest"].isoformat()}))
    prev = (last or {}).get("total_bytes")
    change = total - prev if isinstance(prev, int) and not isinstance(prev, bool) else None
    out.append(Finding(CHECK, "logs:total", "info", "Session logs", why="total on disk", size_bytes=total,
                       item={"total_bytes": total, "change_bytes": change}))
    return out
