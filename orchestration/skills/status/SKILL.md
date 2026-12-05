---
name: status
description: Use when the user asks "where are we", "what's running", "status" or which jobs are open. Lists each job in this repo with its phase, claim holder, open questions and open approval requests. Writes nothing.
---

# Status

Reports the jobs in this repo. This skill writes nothing: no job file, no record, no claim.

## 1. Check the job folder first

Look for `docs/jobs/` in the repo. If it is missing or empty, say there are no jobs here and offer to run intake to
start one.

## 2. Run the CLI

`"${CLAUDE_PLUGIN_ROOT}/scripts/orch" status`

It prints one line per job:

```
<job> | phase: <phase> | claim: <session id or none> | approval request: <unhandled or none>
```

## 3. Add the open questions

For each job with a `plan.md`, read its `## Open questions` section and count the lines with `status: open`. Note
any marked `blocks-build: yes`. A job with no `plan.md` has none yet.

## 4. Report

A few lines, one per job, for example:

```
2026-12-04-rename-add: build, claimed by this session, 1 open question (blocks build), no approval request
```

Then one line on what each job needs next, by phase:

- intake or design done: the next phase (shape or plan);
- an unhandled approval request: the user's answer;
- build: continue the build or verify;
- closeout: nothing, done.

When a job skipped a phase (for example `plan.md` with no `intake.md`), say what is missing and offer to run it.
Do not run any other orch command and do not change any file.
