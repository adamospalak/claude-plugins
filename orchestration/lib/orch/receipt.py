"""Worker receipt: parse the body, check its form, write the record."""
import os
import re
from pathlib import Path
from typing import Dict, List, Optional

from orch import brief as brief_mod
from orch import records

STATES = ("COMPLETE", "PARTIAL", "BLOCKED", "REFUSED")
KEYS = ["PREDICATE DID NOT COVER", "DID NOT DO", "MUST-HAVE", "QUESTIONS", "RESIDUE", "CHANGED",
        "INFERRED", "FOUND", "PROOF", "SCOPE", "STATE", "KIND"]
LIST_KEYS = ("FOUND", "INFERRED", "QUESTIONS")
_LINE = re.compile(r"^(%s)(?:\s*\(([^)]*)\))?\s*:\s*(.*)$" % "|".join(re.escape(k) for k in KEYS))


def parse(text: str) -> Dict:
    rec = {}  # type: Dict
    last = None
    for line in text.split("\n"):
        m = _LINE.match(line.strip())
        if m:
            key, tier, val = m.group(1), m.group(2), m.group(3).strip()
            last = key
            if key == "STATE":
                word = re.split(r"[\s;,]", val, maxsplit=1)[0].upper() if val else ""
                rec["STATE"] = word
                if tier:
                    rec["tier"] = tier.strip()
                if ";" in val:
                    rec["STATE note"] = val.split(";", 1)[1].strip()
            elif key in LIST_KEYS:
                rec.setdefault(key, []).append(val)
            else:
                rec[key] = val
        elif line.strip() and last and last not in ("STATE",) and not line.startswith("#"):
            if last in LIST_KEYS:
                rec[last][-1] += " " + line.strip()
            else:
                rec[last] += " " + line.strip()
    return rec


def _norm(p: str, cwd: str) -> str:
    p = re.sub(r":\d+(-\d+)?$", "", p.strip().strip("`"))
    if os.path.isabs(p):
        try:
            p = os.path.relpath(p, os.path.realpath(cwd))
        except ValueError:
            pass
    return os.path.normpath(p)


def _split(val: str) -> List[str]:
    return [x for x in re.split(r"[,|\s]+", val) if x and x.lower() != "none"]


def check(rec: Dict, brief: Dict, cwd: str) -> List[str]:
    problems = []  # type: List[str]
    state = rec.get("STATE")
    if state not in STATES:
        problems.append("STATE must be one of %s, got %r" % (", ".join(STATES), state))
    if brief.get("KIND") and rec.get("KIND") and rec["KIND"] != brief["KIND"]:
        problems.append("KIND %s does not match the brief's %s" % (rec["KIND"], brief["KIND"]))
    if rec.get("CHANGED") and brief.get("FILES") is not None:
        allowed = set(_norm(f, cwd) for f in brief["FILES"])
        extra = [c for c in _split(rec["CHANGED"]) if _norm(c, cwd) not in allowed]
        if extra:
            problems.append("CHANGED names files outside FILES: %s" % ", ".join(extra))
    if state == "PARTIAL" and not rec.get("RESIDUE"):
        problems.append("RESIDUE is required on PARTIAL (retryable or barred-by-bound)")
    if rec.get("QUESTIONS") and state != "BLOCKED":
        problems.append("QUESTIONS only with STATE BLOCKED")
    if state == "BLOCKED" and not rec.get("QUESTIONS"):
        problems.append("BLOCKED needs QUESTIONS with a recommended answer")
    return problems


def write(rec: Dict, brief_path: Path, *, cwd: str, session_id: str, agent_id: Optional[str],
          transcript_path: Optional[str], parent_transcript_path: Optional[str]) -> Dict:
    b = brief_mod.parse_brief(brief_path)
    body = dict(rec)
    body.update({
        "brief": str(brief_path),
        "brief_id": b.get("Brief"),
        "kind": rec.get("KIND") or b.get("KIND"),
        "agent_id": agent_id,
        "transcript_path": transcript_path,
        "parent_transcript_path": parent_transcript_path,
    })
    links = [b["CONTRACT RECORD"]] if b.get("CONTRACT RECORD") else []
    return records.write_record("receipt", body, cwd=cwd, session_id=session_id, links=links)
