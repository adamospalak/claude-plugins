---
name: clean
description: Use when the user says "clean up" or asks to stop quiet sessions or old servers, or to archive merged worktrees, merged branches or test logs that a health check found. Asks which groups before it does anything.
---

# Health clean

Nothing is deleted. Sessions and servers get a normal stop signal; worktrees, branches and logs are moved or saved
under an archive name, and every action prints its way back. The code refuses to clean without a recorded pick, so
the order below is not optional.

## 1. Check, then name the sessions

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health check --json
```

Read the JSON. Keep the `"id"` (the report id). If the exit code is 3, say which check could not run and stop.
If it is 0, say there is nothing to clean up and stop.

Show the user the report (run `health check` without `--json` if you want its text, but then use the report id it
saved, printed by `--details`). Then name every quiet session, one line each: the `item.name` of each finding with
check `sessions` and kind `offer`, its age, and the session id. Say plainly that a session which asked a question in
plain text looks quiet, so the user should leave any such session out. Name every quiet session, not a count.

## 2. Ask

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health ask --report <id>
```

It prints JSON with a `questions` list. Pass that list to AskUserQuestion exactly as printed: the same question
text, headers, options and labels, with nothing added, reordered or preselected. The recorded pick only matches the
printed questions. Exit 1 means nothing is offered. Exit 4 means no pick can be recorded here (a headless run). Say so and stop.

Never run `health clean` before the answer comes back. Do not guess an answer, and do not ask in plain text instead.

## 3. Clean what the user picked

Map each chosen label to its group name: Quiet sessions `sessions`, Old servers `orphans`, Merged worktrees
`worktrees`, Merged branches `branches`, Test logs `logs`. "None" is no group. If nothing is chosen, stop.

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health clean --report <id> --groups sessions,worktrees
```

Use the same report id that `ask` used, with no new `check` in between. To narrow a group in words ("all but the CRM
one"), add `--except <key>` for each item left out (keys are in the JSON); narrowing needs no new answer, widening
does: if the user wants more than they picked, go back to step 2.

Exit 0 means all done, exit 1 means some were skipped, exit 4 means no valid pick (it ran out after 30 minutes, or the
answer did not match): ask again from step 2.

## 4. Report

Say what was done, what was skipped and why (a skipped line means the item changed since the report; nothing was
touched), and the undo line printed for each item, as printed. To stop leaving an item in the next report:
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health mute <key> --why "<reason>"`, only when the user asks.

The undo lines are kept: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health history` lists them later.
