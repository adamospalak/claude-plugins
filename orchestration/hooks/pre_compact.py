#!/usr/bin/env python3
"""PreCompact: print the keep list for the claimed job; nothing when there is none."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common  # noqa: E402


def handler(data):
    root = _common.jobs_root(data.get("cwd"))
    if not root:
        return None
    job = _common.claimed_job(root, data.get("session_id"))
    if job is None:
        return None
    from orch import jobs
    plan = job / "plan.md"
    intake = job / "intake.md"
    secs = jobs.sections(plan) if plan.exists() else {}
    lines = ["Keep in the summary, verbatim:",
             "- Job: %s (phase %s)" % (job.name, jobs.latest_phase(job)),
             "- Current checkpoint: %s" % _common.next_checkpoint(job),
             "- Open questions: %s" % (secs.get("Open questions", "none") or "none").replace("\n", " | ")]
    if intake.exists():
        ans = jobs.sections(intake).get("His answers", "")
        lines.append("- His latest answers: %s" % (ans or "none").replace("\n", " | "))
    return {"stdout": "\n".join(lines)}


if __name__ == "__main__":
    _common.run(handler)
