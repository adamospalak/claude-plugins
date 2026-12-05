"""Messages between sessions: records of type message, handled once a receipt links to them."""
from typing import Dict, List, Optional

from orch import records

KINDS = ("note", "ruling", "stop")


def send(cwd: str, to_job: str, kind: str, text: str, sender: str) -> Dict:
    if kind not in KINDS:
        raise ValueError("unknown message kind: %s" % kind)
    return records.write_record("message", {"to_job": to_job, "kind": kind, "text": text, "sender": sender},
                                cwd=cwd)


def handled_ids(cwd: str) -> set:
    out = set()
    for r in records.read_records("receipt", cwd):
        out.update(x for x in r.get("links", []) if isinstance(x, str))
    return out


def unhandled(cwd: str, job_id: str, kind: Optional[str] = None) -> List[Dict]:
    done = handled_ids(cwd)
    out = []
    for m in records.read_records("message", cwd):
        b = m.get("body", {})
        if b.get("to_job") != job_id or m.get("id") in done:
            continue
        if kind is not None and b.get("kind") != kind:
            continue
        out.append(m)
    return out
