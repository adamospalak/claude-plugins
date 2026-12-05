---
name: build
description: Use when the user says "build it" or "continue the build", or a cleared session is told to run orchestration:build on a plan.md. Runs the approved plan checkpoint by checkpoint with workers, then verifies.
---

# Build

Phase 4. Runs an approved `plan.md`, one checkpoint at a time, then hands to `orchestration:verify`.
The CLI is `"${CLAUDE_PLUGIN_ROOT}/scripts/orch"`. You are the lead: you write no code, workers never commit.

## 0. Check the job folder first

- Read only `plan.md` and the files it names. Nothing else is preloaded; do not re-plan.
- No `plan.md`: say the plan is missing and offer to run `orchestration:plan`. Stop.
- Medium or large job and no recorded yes (`"${CLAUDE_PLUGIN_ROOT}/scripts/orch" status` still shows
  `approval request: unhandled`, or no request was ever made): say the plan yes is missing and offer
  `orchestration:plan`. Stop.
- Take the claim before anything else:

  ```
  "${CLAUDE_PLUGIN_ROOT}/scripts/orch" claim <job-id>
  ```

  Exit 1 prints `claimed by session <id>`: refuse, name that holder to the user, and stop. Never build a job another
  session holds.
- Resume: the Progress section says which checkpoints are done. Start at the next one.

## 1. Per checkpoint

1. Say the agent count first: "Starting C-2: 3 workers in parallel."
2. Dispatch one `orchestration:worker` per task. The prompt's first line is exactly `Brief: <path>` (the brief path
   from the job's `briefs/`), nothing before it. Run tasks in parallel only when their owned files are disjoint;
   a `Waits on:` task runs after the task it names.
3. For each returned receipt:
   - Compare the files actually changed (`git status --porcelain`, `git diff --name-only`) with the receipt's
     CHANGED and the brief's files. A file outside the brief is a defect: send it back as a fix.
   - Record it, from a file or stdin:

     ```
     "${CLAUDE_PLUGIN_ROOT}/scripts/orch" receipt <receipt-file|-> --brief <brief-path>
     ```

     It prints `receipt <id>`, or the problems with exit 1 (fix the form and record again).
   - Give the verdict, one per receipt:

     ```
     "${CLAUDE_PLUGIN_ROOT}/scripts/orch" verdict <receipt-id> --accept --why "<one line>"
     ```

     (or `--fix` / `--reject` with the reason).
4. Run the checkpoint's `Check:` command yourself and read its output.
5. Commit the checkpoint (workers never commit). Message: `C-n: <title>`.
6. Append one Progress line:

   ```
   "${CLAUDE_PLUGIN_ROOT}/scripts/orch" progress <job-id> "C-2 done, check ok, commit <sha>"
   ```

7. Show the user one status line: checkpoint, result, what is next.

## 2. Mid-run rule

Anything new is written into `plan.md` before it is built.
- New tasks that serve the approved goal and fit the budget: add them under Tasks (and a checkpoint), write their
  briefs with `orch brief`, then run them.
- A change to the goal, the done criteria, the decisions or the budget: stop and ask the user once, showing only the
  change. That edit changes the approval hash, so a new yes is needed before workers run again.
- Out-of-scope findings go to the Deferred section, not into the build.

## 3. Fix rounds

A red check or a `--fix` verdict starts a fix round: brief the fix, dispatch, check again. At most 3 fix rounds per
checkpoint; stop early when a round repeats the last one's findings. What is left goes to the user. The plan's
`Stop:` lines also apply.

## 4. Verify, then report

When every checkpoint is done, run the `orchestration:verify` skill on the committed tree. It writes `verify.md` and
the Verified-by line for the final commit.

Send a phone ping when the build is done or blocked on the user. Details on status lines, blocked runs and resuming:
`references/run.md`.

## Output

Progress lines in `plan.md` (through `orch progress`), receipts and verdicts in the records, one commit per
checkpoint, and `verify.md` from the verify step.
