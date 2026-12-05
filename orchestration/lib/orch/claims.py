"""Job claims: one session at a time continues a job."""
import json
import os
import time
from typing import Optional, Tuple

from orch import records


def _dir(cwd: str):
    d = records.records_dir(cwd) / "claims"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _holder(path) -> Optional[str]:
    try:
        with open(str(path)) as f:
            return json.load(f).get("session_id")
    except (OSError, ValueError):
        return None


def claim(cwd: str, job_id: str, session_id: str) -> Tuple[bool, Optional[str]]:
    """Exclusive create. (True, None) on success; (False, holder) when another session holds it."""
    path = _dir(cwd) / (job_id + ".json")
    body = json.dumps({"job_id": job_id, "session_id": session_id,
                       "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, indent=2) + "\n"
    try:
        with open(str(path), "x") as f:
            f.write(body)
        return True, None
    except FileExistsError:
        holder = _holder(path)
        if holder == session_id:
            return True, None
        return False, holder


def release(cwd: str, job_id: str, session_id: str) -> None:
    """Rename the claim into claims/released/; nothing is deleted. Only the holder releases."""
    d = _dir(cwd)
    path = d / (job_id + ".json")
    if not path.exists() or _holder(path) != session_id:
        return
    out = d / "released"
    out.mkdir(exist_ok=True)
    os.rename(str(path), str(out / ("%s-%s.json" % (job_id, records.uuid7()))))
