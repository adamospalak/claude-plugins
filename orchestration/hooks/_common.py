"""Shared hook plumbing: read the event, run the handler, never crash the session."""
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Callable, Dict, List, Optional

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

NAME = os.path.splitext(os.path.basename(sys.argv[0] if sys.argv and sys.argv[0] else "hook"))[0]


def log_error(cwd, message: str) -> None:
    """One line in <repo>/.records/hook-errors.log, or stderr outside a repo."""
    line = "%s %s %s" % (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), NAME,
                         " ".join(str(message).split()))
    try:
        root = repo_root(cwd) if isinstance(cwd, str) and cwd else None
        if root:
            d = Path(root) / ".records"
            d.mkdir(parents=True, exist_ok=True)
            with open(str(d / "hook-errors.log"), "a") as f:
                f.write(line + "\n")
            return
    except Exception:
        pass
    try:
        sys.stderr.write(line + "\n")
    except Exception:
        pass


def repo_root(cwd) -> Optional[str]:
    if not isinstance(cwd, str) or not cwd:
        return None
    from orch import records
    return records.repo_root(cwd)


def jobs_root(cwd) -> Optional[str]:
    """The repo root, only when it has docs/jobs; otherwise None (plain Claude Code)."""
    root = repo_root(cwd)
    if root and os.path.isdir(os.path.join(root, "docs", "jobs")):
        return root
    return None


def claimed_job(root: str, session_id) -> Optional[Path]:
    """The job whose .records/claims/<job>.json carries this session id."""
    d = Path(root) / ".records" / "claims"
    if not session_id or not d.is_dir():
        return None
    for p in sorted(d.glob("*.json")):
        try:
            with open(str(p)) as f:
                if json.load(f).get("session_id") == session_id:
                    job = Path(root) / "docs" / "jobs" / p.stem
                    if job.is_dir():
                        return job
        except (OSError, ValueError):
            continue
    return None


def deny(reason: str) -> Dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def context(event: str, text: str) -> Dict:
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def run(handler: Callable[[dict], Optional[dict]]) -> None:
    data = {}  # type: dict
    try:
        raw = sys.stdin.read()
        parsed = json.loads(raw) if raw.strip() else {}
        if not isinstance(parsed, dict):
            raise ValueError("event is not an object")
        data = parsed
        out = handler(data)
        if out:
            if out.get("exit") == 2:
                sys.stderr.write(str(out.get("stderr", "")) + "\n")
                sys.exit(2)
            if "stdout" in out:
                sys.stdout.write(str(out["stdout"]) + "\n")
            else:
                sys.stdout.write(json.dumps(out) + "\n")
    except SystemExit:
        raise
    except BaseException as e:
        log_error(data.get("cwd"), "%s: %s | %s" % (type(e).__name__, e,
                                                   traceback.format_exc().strip().splitlines()[-2:]))
    sys.exit(0)


def read_tail(path, nbytes: int) -> str:
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - nbytes))
        return f.read().decode("utf-8", "replace")


def read_head(path, nbytes: int) -> str:
    with open(path, "rb") as f:
        return f.read(nbytes).decode("utf-8", "replace")


def progress_lines(job: Path) -> List[str]:
    from orch import jobs
    plan = Path(job) / "plan.md"
    if not plan.exists():
        return []
    return [ln for ln in jobs.sections(plan).get("Progress", "").split("\n") if ln.strip()]


def next_checkpoint(job: Path) -> str:
    """First checkpoint id from plan Checkpoints that no Progress line mentions."""
    import re
    from orch import jobs
    plan = Path(job) / "plan.md"
    if not plan.exists():
        return "none"
    ids = re.findall(r"^###\s+(C-\d+)", jobs.sections(plan).get("Checkpoints", ""), re.M)
    done = "\n".join(progress_lines(job)[1:])
    for cid in ids:
        if not re.search(r"\b%s\b" % re.escape(cid), done):
            return cid
    return "closeout"
