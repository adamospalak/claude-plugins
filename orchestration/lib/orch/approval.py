"""His yes, recorded from tool data, and whether it still holds."""
import hashlib
from pathlib import Path
from typing import List, Optional, Tuple

from orch import jobs, records

SCOPES = ("design", "plan", "contract")


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _is_yes(answer: str, channel: str, options: List[str]) -> bool:
    """Only an offered yes option counts; typed text such as "Yes, but not yet" does not."""
    if channel == "ExitPlanMode":
        return True
    a = (answer or "").strip().lower()
    return a.startswith(("yes", "approve")) and a in [str(o).strip().lower() for o in options]


def record(cwd: str, job: Optional[Path], *, scope: str, shown: str, question: str,
           options: List[str], answer: str, channel: str, session_id: str,
           contract: Optional[Path] = None) -> dict:
    if scope not in SCOPES:
        raise ValueError("unknown approval scope: %s" % scope)
    body = {
        "scope": scope,
        "job_id": Path(job).name if job is not None else None,
        "shown": shown,
        "question": question,
        "options": list(options),
        "answer": answer,
        "channel": channel,
        "approved": _is_yes(answer, channel, options),
        "covered_hash": None,
        "covered_parts": None,
        "contract_path": None,
        "contract_sha256": None,
    }
    if scope == "contract":
        if contract is None:
            raise ValueError("scope contract needs the contract path")
        body["contract_path"] = str(Path(contract).resolve())
        body["contract_sha256"] = _sha256_file(Path(contract))
    else:
        if job is None:
            raise ValueError("scope %s needs a job" % scope)
        body["covered_parts"] = jobs.covered_parts(job)
        body["covered_hash"] = jobs.covered_hash(job)
    return records.write_record("approval", body, cwd=cwd, session_id=session_id)


def valid(cwd: str, job: Optional[Path], scope: str = "plan") -> Tuple[bool, List[str]]:
    job_id = Path(job).name if job is not None else None
    mine = [r for r in records.read_records("approval", cwd)
            if r.get("body", {}).get("scope") == scope and r.get("body", {}).get("job_id") == job_id]
    if not mine or not mine[-1]["body"].get("approved"):
        return False, ["no approval"]
    body = mine[-1]["body"]
    if scope == "contract":
        try:
            now = _sha256_file(Path(body["contract_path"]))
        except (OSError, TypeError, KeyError):
            return False, ["contract"]
        return (True, []) if now == body.get("contract_sha256") else (False, ["contract"])
    changed = jobs.changed_covered_sections(job, body.get("covered_parts") or {})
    if changed:
        return False, changed
    return True, []
