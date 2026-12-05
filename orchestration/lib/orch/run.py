"""Headless runs: one `claude -p` process per run, its receipt parsed and recorded."""
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from orch import receipt, records

PLUGIN_ROOT = Path(__file__).resolve().parents[2]

HEADLESS = (
    "This is a headless run: there is no one to answer. Never take your own recommendation as the "
    "user's answer. At the first question or approval point, stop and end your reply with a receipt "
    "in the worker receipt line format (lines such as STATE, QUESTIONS, FOUND, RESIDUE) whose STATE is "
    "BLOCKED, with one QUESTIONS line per question, each carrying a recommended answer. "
    "If the work finishes with nothing to ask, end with a receipt whose STATE is COMPLETE."
)

PHASE_SKILL = {"intake": "intake", "design": "shape", "plan": "plan", "build": "build",
               "closeout": "closeout"}


def claude_bin() -> str:
    return os.environ.get("ORCH_CLAUDE_BIN") or "claude"


def build_argv(prompt: str) -> List[str]:
    return [claude_bin(), "-p", prompt, "--permission-mode", "auto", "--plugin-dir", str(PLUGIN_ROOT),
            "--output-format", "json"]


def request_prompt(text: str) -> str:
    return ("Use the orchestration:intake, orchestration:shape and orchestration:plan skills, in that "
            "order, as the job needs, from Intake through Plan, for this request:\n\n%s\n\n%s"
            % (text, HEADLESS))


def job_prompt(job_name: str) -> str:
    return ("Use the orchestration:build and then the orchestration:closeout skills on "
            "docs/jobs/%s/plan.md. The plan is approved; run Build, then Close out.\n\n%s"
            % (job_name, HEADLESS))


def contract_prompt(path: Path) -> str:
    return ("Run the one task in the task contract at %s. Read it first and stay inside it. "
            "Use the orchestration:build skill's worker rules.\n\n%s" % (path, HEADLESS))


def resume_prompt(job_name: str, phase: str) -> str:
    skill = PHASE_SKILL.get(phase, "build")
    return ("Continue job docs/jobs/%s from its latest phase (%s) with the orchestration:%s skill.\n\n%s"
            % (job_name, phase, skill, HEADLESS))


def contract_approved(cwd: str, contract: Path) -> bool:
    import hashlib
    path = str(contract.resolve())
    try:
        now = hashlib.sha256(contract.read_bytes()).hexdigest()
    except OSError:
        return False
    for r in reversed(records.read_records("approval", cwd)):
        b = r.get("body", {})
        if b.get("scope") == "contract" and b.get("contract_path") == path:
            return bool(b.get("approved")) and b.get("contract_sha256") == now
    return False


def _headless_brief(cwd: str, label: str) -> Path:
    d = records.records_dir(cwd) / "headless"
    d.mkdir(exist_ok=True)
    out = d / (records.uuid7() + ".brief.md")
    out.write_text("Brief: headless/%s\nTASK: %s\n" % (out.name[:-len(".brief.md")], label), encoding="utf-8")
    return out


def run_claude(cwd: str, prompt: str, label: str, session_id: str,
               out=None, err=None) -> int:
    """Run claude once, record and print its receipt. Exit 3 BLOCKED, 0 COMPLETE, 1 otherwise."""
    out = out or sys.stdout
    err = err or sys.stderr
    try:
        proc = subprocess.run(build_argv(prompt), cwd=cwd, capture_output=True, text=True)
    except OSError as e:
        err.write("orch: cannot run claude: %s\n" % e)
        return 1
    try:
        text = json.loads(proc.stdout).get("result") or ""
    except (ValueError, AttributeError):
        err.write("orch: claude printed no JSON result (exit %s)\n%s\n" % (proc.returncode, proc.stderr))
        return 1
    rec = receipt.parse(text)
    out.write(text.rstrip("\n") + "\n")
    if rec.get("STATE") not in receipt.STATES:
        err.write("orch: reply carried no receipt STATE\n")
        return 1
    rec["channel"] = "headless"
    receipt.write(rec, _headless_brief(cwd, label), cwd=cwd, session_id=session_id, agent_id=None,
                  transcript_path=None, parent_transcript_path=None)
    return {"BLOCKED": 3, "COMPLETE": 0}.get(rec["STATE"], 1)


def claim_holder(cwd: str, job_name: str) -> Optional[str]:
    from orch import claims
    return claims._holder(records.records_dir(cwd) / "claims" / (job_name + ".json"))
