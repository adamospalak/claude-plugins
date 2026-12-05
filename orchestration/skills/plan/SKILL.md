---
name: plan
description: Use when the user says "plan it", or a shaped job needs tasks, agents and the user's yes before building. Writes plan.md with tasks, checkpoints, proofs and run rules, then asks for the plan yes.
---

# Plan

Phase 3. Turns the job's intake (and design, for large jobs) into `plan.md`, then gets the user's yes.
The CLI is `"${CLAUDE_PLUGIN_ROOT}/scripts/orch"`. Section names and line formats: `references/plan-format.md`.

## 0. Check the job folder first

- Find the job: the one the user named, else the newest folder under `docs/jobs/`.
- No job folder or no `intake.md`: say so and offer to run `orchestration:intake` first. Stop.
- Intake Size is large and there is no `design.md`: say design is missing and offer `orchestration:shape`. Stop.
- Size small: small jobs stop after intake. Say so; plan only if the user asks for it.
- A `plan.md` already exists: read it and continue from where it stands, do not start over.

## 1. Tasks

Split the design into tasks. Each task:
- owns its files (`Create:`, `Modify:`, `Test:` lines; every Modify path must exist);
- names the command that proves it (`Proof:`);
- says `Parallel: yes` or `Waits on: T-n because ...`.

Group tasks into checkpoints that each work on their own (`### C-1: ...`, `Tasks:`, `Check:`). No two tasks in one
checkpoint share an owned file.

Every done criterion (`AC-1: ...` in Goal and done) gets a line in Proof with a runnable test. For medium and large
jobs each line also carries `; mutation: <the one-line change that should make it fail>`.

Mockup: read `.claude/orchestration.json`. When `mockup_before_build` is true and the job has any screen work, add a
grey-box structure mockup task first, in its own checkpoint, and list it in the yes summary. Screens wait on it.

## 2. Agents

For each task decide: agent (`orchestration:worker` builds; `orchestration:reader` researches), model, call budget,
kind (build, review, research, verify, design, plan), parallel or waits-on. Use a worktree only for a task that runs
its own server or tests. Then write one brief per task by script:

```
"${CLAUDE_PLUGIN_ROOT}/scripts/orch" brief <job-id> T-1 --model <model> --calls <n> --kind <kind>
```

It prints the brief path. Never hand-write a brief.

Estimate: if an `audit` command is on PATH, run
`audit estimate --kind <kind> --agents <n> --model <model> --json` and read the `audit.estimate/1` shape (time,
tokens, window share). If the command is missing or does not print that shape (macOS ships an unrelated `audit`),
state the agent count instead. Details: `references/estimate.md`.

## 3. Write and check plan.md

Write `plan.md` in the job folder with all sections: Goal and done, Decisions, Tasks, Checkpoints, Proof, Run rules
(a `Budget:` line and at least one `Stop:` line, plus `Fix rounds: at most 3`), Open questions, Approval (left empty),
Progress, Deferred. Then run:

```
"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check plan <job-id>
```

Fix every line it prints and run it again until it prints `ok: plan <job-id>`. Never ask for the yes on a failing check.
A blocking open question goes to the user first, one at a time, recommendation first.

## 4. The yes

Medium and large jobs need the user's yes. Small jobs need it only when agents run or anything leaves the machine.

1. Write the summary, one message, starting with the exact line `If you say yes, you are agreeing to:` then: the goal,
   the checkpoints, the agents and models, the estimate (or agent count), the stop rules, and your own calls.
2. Request the approval, piping that same summary on stdin so the record holds what was shown:

   ```
   printf '%s\n' "<summary>" | "${CLAUDE_PLUGIN_ROOT}/scripts/orch" approval request <job-id> --scope plan
   ```

   It prints JSON with `question`, `options` and `yes_label`.
3. Show the summary, then call AskUserQuestion with that `question` and those `options` verbatim (header `Plan yes`,
   single select). Change no word: the plugin's hook matches the answer against the exact yes label.
4. Only that AskUserQuestion answer, recorded by the plugin hook, is the yes. Typed text such as "yes" in chat never
   counts; if the user types it, ask the question again. Never write an approval record yourself.
5. Confirm the hook took it: `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" status` shows `approval request: none` for the job.
   If the answer was "Not yet", ask what to change, edit `plan.md`, rerun `orch check plan`, and ask again.

## 5. The clean break

After the yes, build starts in a cleared context that reads only `plan.md`.

- If plan mode is available: call EnterPlanMode, then ExitPlanMode with the plan text exactly:

  `Run the orchestration:build skill on docs/jobs/<job-id>/plan.md. Do not re-plan.`

  (with the real job id in place of `<job-id>`). Tell the user to pick "Yes, clear context and use auto mode". This
  step only carries the hand-off; ExitPlanMode never records the yes.
- Otherwise print the one line to type after `/clear`: `continue the build`

## Output

`docs/jobs/<job-id>/plan.md`, passing `orch check plan`, and one brief per task under the job's `briefs/`.
Send a phone ping when the yes question is waiting and the user may be away.
