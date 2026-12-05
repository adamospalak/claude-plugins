#!/usr/bin/env python3
"""SessionStart: phase-skill note and unfinished build jobs; on compact, the claimed job's essentials."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common  # noqa: E402

NOTE = ("This repo uses the orchestration plugin. Use the orchestration phase skills (intake, shape, "
        "plan, build, verify, closeout) for any job, and check docs/jobs for work in progress.")
WORDS_LIMIT = 2000


def _compact(root, job):
    from orch import jobs
    secs = jobs.sections(job / "plan.md") if (job / "plan.md").exists() else {}
    words = jobs.words(job) if (job / "intake.md").exists() else ""
    prog = _common.progress_lines(job)
    parts = ["Job %s (phase %s)." % (job.name, jobs.latest_phase(job)),
             "Goal and done:\n%s" % secs.get("Goal and done", "none"),
             "His words (first %d characters; full text at %s):\n%s"
             % (WORDS_LIMIT, job / "intake.md", words[:WORDS_LIMIT]),
             "Last Progress line: %s" % (prog[-1] if prog else "none")]
    return "\n\n".join(parts)


def handler(data):
    root = _common.jobs_root(data.get("cwd"))
    if not root:
        return None
    from orch import jobs
    source = data.get("source")
    if source == "compact":
        job = _common.claimed_job(root, data.get("session_id"))
        if job is None:
            return None
        return _common.context("SessionStart", _compact(root, job))
    if source not in ("startup", "clear"):
        return None
    lines = [NOTE]
    for job in jobs.list_jobs(root):
        if jobs.latest_phase(job) == "build":
            lines.append("Unfinished build job %s, next checkpoint %s: say 'continue the build'."
                         % (job.name, _common.next_checkpoint(job)))
    return _common.context("SessionStart", "\n".join(lines))


if __name__ == "__main__":
    _common.run(handler)
