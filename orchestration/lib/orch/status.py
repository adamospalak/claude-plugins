"""Session status records: written only when a session's state changes."""
import time
from typing import Dict, Optional

from orch import records

STATES = ("working", "waiting_on_user", "idle", "stopped")


def emit(cwd: str, state: str, session_id: str, job_id: Optional[str] = None,
         waiting_for: Optional[str] = None) -> Dict:
    if state not in STATES:
        raise ValueError("unknown state: %s" % state)
    last = None
    for r in records.read_records("session_status", cwd):
        if r.get("session_id") == session_id:
            last = r
    if last is not None and last.get("body", {}).get("state") == state:
        return last
    body = {"state": state, "job": job_id, "waiting_for": waiting_for,
            "last_activity": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    return records.write_record("session_status", body, cwd=cwd, session_id=session_id)
