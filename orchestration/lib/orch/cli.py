"""The orch command. Exit 0 success, 1 failed check, 2 usage error."""
import argparse
import json
import os
import sys
from pathlib import Path
from typing import List, Optional

from orch import approval, brief, checks, claims, jobs, messages, receipt, records, run, transcript

REQUEST = ".approval-request.json"
YES = "Yes, approve (Recommended)"
NO = "Not yet"
DEFAULT_WINDOW = 200000


class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("orch: %s\n" % message)
        raise SystemExit(2)


def _session() -> str:
    return (os.environ.get("CLAUDE_CODE_SESSION_ID") or os.environ.get("CLAUDE_SESSION_ID")
            or "cli")


def _job(cwd: str, job_id: Optional[str]) -> Path:
    if job_id is None:
        all_jobs = jobs.list_jobs(cwd)
        if not all_jobs:
            raise UsageError("no jobs under docs/jobs")
        return all_jobs[-1]
    try:
        return jobs.find_job(cwd, job_id)
    except FileNotFoundError as e:
        raise UsageError(str(e))


def _stdin_text() -> str:
    if sys.stdin is None or sys.stdin.isatty():
        return ""
    try:
        return sys.stdin.read()
    except (OSError, ValueError):
        return ""


def _out(text: str) -> None:
    sys.stdout.write(text + "\n")


def _cmd_new(a, cwd):
    job = jobs.new_job(cwd, a.slug, _stdin_text())
    _out(str(job))
    return 0


def _cmd_check(a, cwd):
    job = _job(cwd, a.job)
    problems = checks.check(a.phase, job, Path(cwd))
    for p in problems:
        _out(p)
    if problems:
        return 1
    _out("ok: %s %s" % (a.phase, job.name))
    return 0


def _cmd_brief(a, cwd):
    job = _job(cwd, a.job)
    try:
        out = brief.write_brief(job, a.task, model=a.model, calls=a.calls, kind=a.kind)
    except ValueError as e:
        raise UsageError(str(e))
    _out(str(out))
    return 0


def _cmd_receipt(a, cwd):
    text = sys.stdin.read() if a.file == "-" else Path(a.file).read_text(encoding="utf-8")
    rec = receipt.parse(text)
    bpath = Path(a.brief)
    if not bpath.exists():
        raise UsageError("no brief at %s" % a.brief)
    problems = receipt.check(rec, brief.parse_brief(bpath), cwd)
    if problems:
        for p in problems:
            _out(p)
        return 1
    orig = receipt.records.write_record

    def with_links(*args, **kw):
        kw["links"] = list(kw.get("links", ())) + list(a.link or [])
        return orig(*args, **kw)

    receipt.records.write_record = with_links
    try:
        r = receipt.write(rec, bpath, cwd=cwd, session_id=_session(), agent_id=a.agent_id,
                          transcript_path=a.transcript, parent_transcript_path=None)
    finally:
        receipt.records.write_record = orig
    _out("receipt %s" % r["id"])
    return 0


def _cmd_send(a, cwd):
    text = _stdin_text()
    if not text.strip():
        raise UsageError("send needs the message text on stdin")
    job = _job(cwd, a.job)
    try:
        m = messages.send(cwd, job.name, a.kind, text.rstrip("\n"), a.sender)
    except ValueError as e:
        raise UsageError(str(e))
    _out("message %s" % m["id"])
    return 0


def _cmd_verdict(a, cwd):
    ids = [r["id"] for r in records.read_records("receipt", cwd)]
    if a.receipt_id not in ids:
        _out("no receipt %s" % a.receipt_id)
        return 1
    verdict = "accept" if a.accept else "fix" if a.fix else "reject"
    r = records.write_record("verdict", {"receipt_id": a.receipt_id, "verdict": verdict, "why": a.why},
                             cwd=cwd, session_id=_session(), links=[a.receipt_id])
    _out("verdict %s" % r["id"])
    return 0


def _cmd_approval(a, cwd):
    if a.action == "record":
        sys.stderr.write("orch: refusing approval record; only the approval hook records his yes\n")
        return 2
    job = _job(cwd, a.job)
    if not a.scope:
        raise UsageError("approval request needs --scope design|plan")
    shown = _stdin_text()
    if not shown.strip():
        fname, sec = ("design.md", "Approach") if a.scope == "design" else ("plan.md", "Goal and done")
        f = job / fname
        if not f.exists():
            raise UsageError("%s has no %s" % (job.name, fname))
        shown = jobs.sections(f).get(sec, "")
        if a.scope == "plan":
            done = jobs.sections(f).get("Run rules", "")
            shown = shown + ("\n\nRun rules\n" + done if done else "")
    req = {"scope": a.scope, "job": job.name,
           "question": "Approve the %s for job %s?" % (a.scope, job.name),
           "options": [YES, NO], "yes_label": YES, "shown": shown}
    with open(str(job / REQUEST), "w", encoding="utf-8") as fh:
        json.dump(req, fh, indent=2)
        fh.write("\n")
    _out(json.dumps(req))
    return 0


def _cmd_claim(a, cwd):
    job = _job(cwd, a.job)
    ok, holder = claims.claim(cwd, job.name, _session())
    if not ok:
        _out("claimed by session %s" % holder)
        return 1
    _out("claimed %s" % job.name)
    return 0


def _cmd_release(a, cwd):
    job = _job(cwd, a.job)
    claims.release(cwd, job.name, _session())
    _out("released %s" % job.name)
    return 0


def _cmd_progress(a, cwd):
    job = _job(cwd, a.job)
    try:
        jobs.append_progress(job, a.line)
    except (ValueError, OSError) as e:
        _out(str(e))
        return 1
    return 0


def _cmd_context(a, cwd):
    if not a.transcript:
        raise UsageError("context needs --transcript <path>")
    tokens = transcript.last_context_tokens(a.transcript)
    _out(json.dumps({"tokens": tokens, "hard_line": int(a.window * 0.9), "window": a.window}))
    return 0 if tokens is not None else 1


def _cmd_status(a, cwd):
    holders = {}
    for p in (records.records_dir(cwd) / "claims").glob("*.json") if (records.records_dir(cwd) / "claims").is_dir() else []:
        holders[p.stem] = claims._holder(p)
    for job in jobs.list_jobs(cwd):
        req = (job / REQUEST).exists()
        _out("%s | phase: %s | claim: %s | approval request: %s" % (
            job.name, jobs.latest_phase(job), holders.get(job.name) or "none", "unhandled" if req else "none"))
    return 0


def _cmd_flush(a, cwd):
    _out("flushed %d" % records.flush(cwd))
    return 0


def _cmd_run(a, cwd):
    chosen = [x for x in (a.request, a.job, a.contract) if x]
    if len(chosen) != 1:
        raise UsageError("run needs exactly one of --request, --job, --contract")
    if a.request:
        return run.run_claude(cwd, run.request_prompt(a.request), "request", _session())
    if a.job:
        job = _job(cwd, a.job)
        if not (job / "plan.md").exists():
            raise UsageError("%s has no plan.md" % job.name)
        ok, changed = approval.valid(cwd, job, "plan")
        if not ok:
            _out("refusing: plan approval not valid for %s: %s" % (job.name, ", ".join(changed)))
            return 1
        return run.run_claude(cwd, run.job_prompt(job.name), "job " + job.name, _session())
    contract = Path(a.contract)
    if not contract.is_file():
        raise UsageError("no contract at %s" % a.contract)
    if not run.contract_approved(cwd, contract):
        _out("refusing: no matching contract approval for %s" % contract.resolve())
        return 1
    return run.run_claude(cwd, run.contract_prompt(contract.resolve()), "contract", _session())


def _cmd_resume(a, cwd):
    job = _job(cwd, a.job)
    holder = run.claim_holder(cwd, job.name)
    if holder and holder != _session():
        _out("refusing: %s is claimed by session %s" % (job.name, holder))
        return 1
    phase = jobs.latest_phase(job)
    return run.run_claude(cwd, run.resume_prompt(job.name, phase), "resume " + job.name, _session())


def _build() -> argparse.ArgumentParser:
    p = _Parser(prog="orch")
    sub = p.add_subparsers(dest="cmd", parser_class=_Parser)
    sub.required = True

    def add(name, fn):
        sp = sub.add_parser(name)
        sp.set_defaults(fn=fn)
        return sp

    add("new", _cmd_new).add_argument("slug")
    sp = add("check", _cmd_check)
    sp.add_argument("phase", choices=checks.PHASES)
    sp.add_argument("job", nargs="?")
    sp = add("brief", _cmd_brief)
    sp.add_argument("job")
    sp.add_argument("task")
    sp.add_argument("--model", required=True)
    sp.add_argument("--calls", type=int, required=True)
    sp.add_argument("--kind", required=True)
    sp = add("receipt", _cmd_receipt)
    sp.add_argument("file")
    sp.add_argument("--brief", required=True)
    sp.add_argument("--agent-id", dest="agent_id")
    sp.add_argument("--transcript")
    sp.add_argument("--link", action="append", default=[])
    sp = add("send", _cmd_send)
    sp.add_argument("job")
    sp.add_argument("--kind", required=True)
    sp.add_argument("--from", dest="sender", required=True)
    sp = add("verdict", _cmd_verdict)
    sp.add_argument("receipt_id")
    g = sp.add_mutually_exclusive_group(required=True)
    for k in ("accept", "fix", "reject"):
        g.add_argument("--" + k, action="store_true")
    sp.add_argument("--why", required=True)
    sp = add("approval", _cmd_approval)
    sp.add_argument("action", choices=["request", "record"])
    sp.add_argument("job", nargs="?")
    sp.add_argument("--scope", choices=["design", "plan"])
    add("claim", _cmd_claim).add_argument("job")
    add("release", _cmd_release).add_argument("job")
    sp = add("progress", _cmd_progress)
    sp.add_argument("job")
    sp.add_argument("line")
    sp = add("context", _cmd_context)
    sp.add_argument("--transcript")
    sp.add_argument("--window", type=int, default=DEFAULT_WINDOW)
    add("status", _cmd_status)
    add("flush", _cmd_flush)
    sp = add("run", _cmd_run)
    sp.add_argument("--request")
    sp.add_argument("--job")
    sp.add_argument("--contract")
    add("resume", _cmd_resume).add_argument("job")
    return p


def main(argv: List[str]) -> int:
    try:
        a = _build().parse_args(argv)
        cwd = os.getcwd()
        if a.cmd == "approval" and a.action == "request" and not a.job:
            raise UsageError("approval request needs a job")
        return a.fn(a, cwd)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    except UsageError as e:
        sys.stderr.write("orch: %s\n" % e)
        return 2
    except (OSError, ValueError) as e:
        sys.stderr.write("orch: %s\n" % e)
        return 1
