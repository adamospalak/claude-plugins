#!/usr/bin/env python3
"""PreToolUse: approval-path guard, dispatch gate, handback receipt check."""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common  # noqa: E402

GUARD_TOOLS = ("Write", "Edit", "MultiEdit", "Bash")
WORKER = "orchestration:worker"
MAX_DENIALS = 3


def _job_of_brief(cwd, root, brief_path):
    p = Path(brief_path)
    if not p.is_absolute():
        p = Path(cwd) / p
    parts = p.parts
    for i in range(len(parts) - 2):
        if parts[i] == "jobs" and i > 0 and parts[i - 1] == "docs":
            return Path(*parts[:i + 2]), p
    return None, p


def _gate(data, cwd, tin):
    from orch import approval, config, brief
    root = _common.repo_root(cwd)
    gate_mode = "observe"
    if root:
        gate_mode = str(config.load(cwd).get("gate_mode", "observe"))
    problems = []
    job = None
    brief_file = None
    if data.get("tool_name") == "Agent":
        first = str(tin.get("prompt", "")).split("\n", 1)[0].strip()
        m = re.match(r"^Brief:\s*(\S.*)$", first)
        if not m:
            problems.append("the prompt's first line must be 'Brief: <path>'")
        else:
            job, brief_file = _job_of_brief(cwd, root, m.group(1).strip())
            if not brief_file.is_file():
                problems.append("brief file does not exist: %s" % m.group(1).strip())
            elif job is None:
                problems.append("brief is not inside docs/jobs/<job>/briefs")
    else:
        job = _common.claimed_job(root, data.get("session_id")) if root else None
        if job is None:
            problems.append("no claimed job for this session")
    ok, why = (False, ["no approval"])
    if job is not None and job.is_dir():
        ok, why = approval.valid(cwd, job, "plan")
    elif brief_file is not None and brief_file.is_file():
        ok, why = _contract_ok(cwd, brief_file)
    if problems and gate_mode != "enforce":
        _common.log_error(cwd, "observe gate, brief problem: " + "; ".join(problems))
    if not ok:
        label = "no approval" if why == ["no approval"] else "his approval no longer covers: " + ", ".join(why)
        return _common.deny("%s; ask for his yes (orch approval request) before dispatching a worker" % label)
    if problems:
        if gate_mode == "enforce":
            return _common.deny("Dispatch refused, brief problem: " + "; ".join(problems))
    return None


def _contract_ok(cwd, brief_file):
    import hashlib
    from orch import records
    for r in reversed(records.read_records("approval", cwd)):
        b = r.get("body", {})
        if b.get("scope") == "contract" and b.get("contract_path") == str(brief_file.resolve()):
            digest = hashlib.sha256(brief_file.read_bytes()).hexdigest()
            if b.get("approved") and digest == b.get("contract_sha256"):
                return True, []
            return False, ["contract"]
    return False, ["no approval"]


def _handback(data, cwd, tin):
    from orch import approval, brief, config, receipt
    root = _common.jobs_root(cwd)
    if not root:
        return None
    msg = tin.get("message") if isinstance(tin, dict) else None
    if not isinstance(msg, str):
        raise ValueError("SubagentHandback has no message")
    job = _common.claimed_job(root, data.get("session_id"))
    b = {}
    if job is not None:
        briefs = sorted((job / "briefs").glob("*.md"), key=lambda p: p.stat().st_mtime) \
            if (job / "briefs").is_dir() else []
        if briefs:
            b = brief.parse_brief(briefs[-1])
    problems = receipt.check(receipt.parse(msg), b, cwd)
    if not problems:
        return None
    mode = str(config.load(cwd).get("gate_mode", "observe"))
    if mode != "enforce":
        _common.log_error(cwd, "observe handback receipt: " + "; ".join(problems))
        return None
    key = "%s-%s" % (data.get("session_id"), data.get("agent_id") or "main")
    d = Path(root) / ".records" / "handback-denials"
    d.mkdir(parents=True, exist_ok=True)
    f = d / (re.sub(r"[^A-Za-z0-9_.-]", "_", key) + ".count")
    n = int(f.read_text()) if f.exists() else 0
    if n >= MAX_DENIALS:
        _common.log_error(cwd, "handback let through after %d denials: %s" % (n, "; ".join(problems)))
        return None
    f.write_text(str(n + 1))
    return _common.deny("Receipt refused (try %d of %d): %s" % (n + 1, MAX_DENIALS, "; ".join(problems)))


STOP_REASON = ("A stop message for job %s is unhandled (message %s from %s). Allowed now: edits to the job's "
               "plan.md, scripts/orch commands, TaskStop and SubagentHandback. Write the Progress section "
               "of plan.md, then write a PARTIAL receipt that links the stop id (orch receipt <file> --brief "
               "<brief> --link %s), then end your turn. Tool refused: %s.")
_ORCH_FIRST = re.compile(r"^\s*(?:[\w.~${}\"'/-]*/)?scripts/orch(?:[\"']|\s|$)")


def _orch_only(command):
    if "`" in command or "$(" in command:
        return False
    first = command.strip().split("\n", 1)[0]
    if re.search(r"[;&|>]|<<<", first.replace("<<", "")) or not _ORCH_FIRST.match(first):
        return False
    return True


def _stop_allows(tool, tin, job, cwd):
    if tool in ("TaskStop", "SubagentHandback"):
        return True
    if not isinstance(tin, dict):
        return False
    if tool in ("Edit", "Write"):
        fp = tin.get("file_path")
        if not isinstance(fp, str) or not fp:
            return False
        p = os.path.normpath(fp if os.path.isabs(fp) else os.path.join(cwd, fp))
        return p.endswith(os.sep + os.path.join("docs", "jobs", job.name, "plan.md"))
    if tool == "Bash":
        return isinstance(tin.get("command"), str) and _orch_only(tin["command"])
    return False


def _stop_check(data, cwd, tool, tin):
    root = _common.jobs_root(cwd)
    if not root:
        return None
    job = _common.claimed_job(root, data.get("session_id"))
    if job is None:
        return None
    from orch import messages
    stops = messages.unhandled(cwd, job.name, "stop")
    if not stops or _stop_allows(tool, tin, job, cwd):
        return None
    s = stops[0]
    return _common.deny(STOP_REASON % (job.name, s["id"], s.get("body", {}).get("sender"), s["id"], tool))


def handler(data):
    cwd = data.get("cwd")
    tool = data.get("tool_name")
    tin = data.get("tool_input")
    if data.get("hook_event_name") != "PreToolUse" or not isinstance(tool, str):
        return None
    if tool in GUARD_TOOLS and isinstance(tin, dict):
        target = tin.get("command") if tool == "Bash" else json.dumps(tin)
        if isinstance(target, str) and ".records/approval" in target:
            return _common.deny("Approval records are written only by the approval hook, never by an agent.")
    stop = _stop_check(data, cwd, tool, tin)
    if stop:
        return stop
    if tool == "Agent" and isinstance(tin, dict) and tin.get("subagent_type") == WORKER:
        return _gate(data, cwd, tin)
    if tool == "Workflow" and isinstance(tin, dict) and WORKER in json.dumps(tin):
        return _gate(data, cwd, tin)
    if tool == "SubagentHandback":
        return _handback(data, cwd, tin)
    return None


if __name__ == "__main__":
    _common.run(handler)
