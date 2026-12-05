#!/usr/bin/env python3
"""PostToolUse: record his yes from an AskUserQuestion answer, only against an open request."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common  # noqa: E402


def handler(data):
    if data.get("tool_name") != "AskUserQuestion":
        return None
    cwd = data.get("cwd")
    root = _common.jobs_root(cwd)
    if not root:
        return None
    from orch import approval, jobs
    resp = data.get("tool_response")
    answers = resp.get("answers") if isinstance(resp, dict) else None
    if not isinstance(answers, dict):
        return None
    for job in jobs.list_jobs(root):
        path = job / ".approval-request.json"
        if not path.is_file():
            continue
        with open(str(path)) as f:
            req = json.load(f)
        answer = answers.get(req.get("question"))
        if not isinstance(answer, str):
            continue
        approval.record(cwd, job, scope=req["scope"], shown=req.get("shown", ""), question=req["question"],
                        options=req.get("options", []), answer=answer, channel="AskUserQuestion",
                        session_id=data.get("session_id"))
        os.rename(str(path), str(job / ".approval-request.done.json"))
    return None


if __name__ == "__main__":
    _common.run(handler)
