"""Brief: the task contract a worker gets, written from plan.md."""
import re
from pathlib import Path
from typing import Dict, List

from orch import jobs, records

KINDS = ("build", "review", "research", "verify", "design", "plan")
FIELDS = ("TASK", "KIND", "FILES", "READ FIRST", "INTERFACES", "DONE-WHEN", "MUST NOT ASSUME",
          "BOUNDS", "GIT", "BUDGET", "REPORT", "ESCALATE")
_LIST_FIELDS = ("FILES", "READ FIRST")
_TICKS = re.compile(r"`([^`]*)`")


def _task_block(plan: Path, task_id: str) -> Dict:
    text = jobs.sections(plan).get("Tasks", "")
    cur = None
    for line in text.split("\n"):
        m = re.match(r"###\s+(\S+?):\s*(.*)$", line)
        if m:
            if cur is not None and cur["id"] == task_id:
                break
            cur = {"id": m.group(1), "title": m.group(2).strip(), "bullets": []}
        elif cur is not None and line.strip():
            cur["bullets"].append(line.strip().lstrip("-").strip())
    if cur is None or cur["id"] != task_id:
        raise ValueError("no task %s in %s" % (task_id, plan))
    return cur


def _strip_range(p: str) -> str:
    return re.sub(r":\d+(-\d+)?$", "", p)


def _one_line(s: str) -> str:
    return " ".join(s.split())


def write_brief(job: Path, task_id: str, *, model: str, calls: int, kind: str) -> Path:
    if kind not in KINDS:
        raise ValueError("unknown KIND %r, one of %s" % (kind, ", ".join(KINDS)))
    job = Path(job)
    plan = job / "plan.md"
    task = _task_block(plan, task_id)
    owned, read_first, proofs, notes = [], [], [], []
    for b in task["bullets"]:
        key, _, rest = b.partition(":")
        ticks = [_strip_range(t) for t in _TICKS.findall(rest)]
        if key in ("Create", "Modify", "Test"):
            owned += ticks
        elif key == "Read first":
            read_first += ticks
        elif key == "Proof":
            proofs += _TICKS.findall(rest) or [rest.strip()]
        elif key not in ("Waits on", "Parallel"):
            notes.append(b)
    goal = jobs.sections(plan).get("Goal and done", "")
    criteria = [ln.strip().lstrip("-").strip() for ln in goal.split("\n")
                if re.match(r"\s*-?\s*AC-\d+:", ln)]
    cwd = str(job.parent.parent.parent)
    approx = max(calls - 2, 1)
    fields = {
        "TASK": "%s: %s (plan %s)" % (task_id, task["title"], job.name),
        "KIND": kind,
        "FILES": ", ".join(owned),
        "READ FIRST": ", ".join(read_first) or "none",
        "INTERFACES": _one_line(" ; ".join(notes)) or "none",
        "DONE-WHEN": "proof: %s ; criteria: %s" % (" && ".join(proofs) or "none named",
                                                    " ; ".join(criteria) or "none named"),
        "MUST NOT ASSUME": "write only FILES; do not widen scope; ask by BLOCKED, never guess",
        "BOUNDS": "read anything in the repo; write only FILES; delete nothing",
        "GIT": "forbidden; the lead commits",
        "BUDGET": "model %s, %d tool calls, receipt by call %d" % (model, calls, approx),
        "REPORT": "receipt body in a file or inline in the final message; both legal",
        "ESCALATE": "BLOCKED with questions and a recommended answer, or SCOPE",
    }
    rec = records.write_record("contract", {"job_id": job.name, "task_id": task_id, "kind": kind,
                                            "fields": fields}, cwd=cwd)
    out = job / "briefs" / (task_id + ".md")
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = ["Brief: %s/%s" % (job.name, task_id)]
    lines += ["%s: %s" % (f, fields[f]) for f in FIELDS]
    lines.append("CONTRACT RECORD: %s" % rec["id"])
    with open(str(out), "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return out


def parse_brief(path: Path) -> Dict:
    out = {}  # type: Dict
    for line in Path(path).read_text(encoding="utf-8").split("\n"):
        key, sep, val = line.partition(": ")
        if not sep:
            continue
        key = key.strip()
        if key in FIELDS or key in ("Brief", "CONTRACT RECORD"):
            val = val.strip()
            if key in _LIST_FIELDS:
                out[key] = [] if val == "none" else [v.strip() for v in val.split(",") if v.strip()]
            else:
                out[key] = val
    return out
