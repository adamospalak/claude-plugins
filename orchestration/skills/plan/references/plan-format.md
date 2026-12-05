# plan.md format

`orch check plan` reads these sections and lines. Headings are level 2 (`## `) and must match exactly.

## Goal and done
One or two sentences of goal, then one criterion per line:
- AC-1: WHEN <situation> THE SYSTEM SHALL <testable result>.

## Decisions
Each decision with the alternative rejected and why. Mark your own calls "My call:".

## Tasks
```
### T-1: title
- Create: `path` [`path` ...]      (path need not exist)
- Modify: `path:10-20`             (path must exist; line range optional)
- Test: `path`                     (counts as owned, need not exist)
- Read first: `path`               (path must exist)
- Proof: `command that proves the task`
- Waits on: T-n because ...        (or "- Parallel: yes")
```
A task owns its Create, Modify and Test paths.

## Checkpoints
```
### C-1: title
- Tasks: T-1, T-2
- Check: `command run after the checkpoint`
```
No two tasks in one checkpoint share an owned file.

## Proof
- AC-1: `command` ; mutation: the one-line change that should make it fail

The mutation part is required when intake Size is medium or large.

## Run rules
- Budget: 40 tool calls in total
- Stop: two red checks in a row
- Fix rounds: at most 3

## Open questions
`Q-1: question | blocks-build: yes|no | status: open|answered`, or the word none.

## Approval
Empty. The plugin hook fills the record when the user answers yes.

## Progress
Line 1 `plan: <job-id>`, then one line per checkpoint, appended by `orch progress` during the build.

## Deferred
Out-of-scope findings, or none.

What the yes covers: intake "His words", plan "Goal and done", "Decisions" and "Run rules". Editing those after the
yes changes the hash and the gate refuses workers until a new yes. Editing Tasks, Progress or Deferred does not.
