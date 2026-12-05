---
name: closeout
description: Use when the user says "close it out", "wrap up the job" or "we're done" after a build. Phase 5: settle every receipt and agent, write closeout.md and a BUILD-LOG entry, log corrections and process notes, release the job.
---

# Close out

Phase 5 of a job. Three steps: Settle, Record, Learn. Output: `closeout.md` in the job folder and one entry appended
to `docs/jobs/BUILD-LOG.md`. The CLI is `"${CLAUDE_PLUGIN_ROOT}/scripts/orch"`; run it from the repo.

## 0. Check the job folder first

Find the job under `docs/jobs/<YYYY-MM-DD>-<slug>/`. If the user named none and there is more than one, run
`"${CLAUDE_PLUGIN_ROOT}/scripts/orch" status` and ask which one.

Close out needs `intake.md`, and for a medium or large job also `design.md`, `plan.md` and `verify.md`. A small job
(intake Size small) needs only `intake.md`. When a phase file is missing, say which one and which phase writes it
(intake, shape, plan, build, verify), and offer to run that phase first. Do not close out over a gap unless the user
says so; then write the gap under Not checked.

## 1. Settle

1. Every receipt needs a verdict. Read the receipt and verdict records (see `references/records.md`). For each
   receipt with no verdict, decide and record one:
   `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" verdict <receipt-id> --accept --why "<one line>"`
   (or `--fix` or `--reject`). A receipt you cannot judge gets `--fix` and a line under Left.
2. Stop your own agents. Call TaskStop on each agent this session started that is still running. Then call
   ListAgents and confirm none of yours is left. Never stop an agent another session started; name it under Left.
3. Only when both are done, go on.

## 2. Record

Write `closeout.md` in the job folder with exactly these level 2 sections, each holding text or the word none:

```
# Closeout

## Built

## Left

## Not checked

## Corrections
```

- Built: what now exists, with the files or commands that show it. Take it from `plan.md` Progress and `verify.md`
  Results; claim only what a check passed.
- Left: open items, unanswered questions, tasks not run, agents you could not stop.
- Not checked: anything no check covered, from `verify.md` Not checked and any inconclusive result.
- Corrections: see step 3.

Append one entry to `docs/jobs/BUILD-LOG.md` (create it with a `# Build log` heading if it is missing). Never edit
earlier entries. Shape in `references/build-log.md`.

Carry every open item into `plan.md` Progress so nothing is lost, one line each:
`"${CLAUDE_PLUGIN_ROOT}/scripts/orch" progress <job> "open: <item>"`

Then check the record:
`"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check closeout <job>`
Fix what it names and run it again until it prints ok.

## 3. Learn, log only

Under Corrections in `closeout.md`, list:

- each time the user corrected you during the job, in the user's own words where you have them, one line each;
- each process the user explained, as a suggestion line: `suggest skill: <name>: <one line of what it would do>`.

Log only. Do not propose edits to skills, settings, CLAUDE.md or any other file, and do not make them. If there were
none, write none.

## 4. Release

`"${CLAUDE_PLUGIN_ROOT}/scripts/orch" release <job>`

Then tell the user in a few lines: what was built, what is left, what was not checked, and that the job is released.
