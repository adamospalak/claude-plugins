---
name: progress
description: Use when the user asks for a progress bar, progress in percent, "how far along" something is, "how much is left", or how long until a job is done. Counts steps from a plan or checklist file and draws grouped text bars with hours left.
---

# Progress

Draws one grouped block: an overall bar, categories with stages indented, what is still outstanding with an owner,
and hours left. This skill never edits a plan, ticks a box or writes to the project. Its only write is one log line per
run in `${CLAUDE_PLUGIN_DATA}` (else `~/.local/share/agent-progress/`).

## 1. Find the numbers

Look for a plan file (`plan.md`, `PLAN.md`, a job's plan) in the repo, then count it:

```
${CLAUDE_PLUGIN_ROOT}/scripts/progress count <file> --json
```

- In a `plan.md` with checkpoints, bars count checkpoints. A checkpoint is done only on a Progress line such as
  `C-2 done`. A line that mentions it is not proof. Hours count the open tasks.
- Otherwise it counts markdown checkboxes grouped by heading. `~~struck~~` items are dropped, not done. Boxes inside code
  blocks are ignored.
- Exit 2 means no steps were found. Say so. Never show 0 percent or 100 percent for it.

A counted file has no categories, owners or outstanding list. You supply them, and you say which parts you supplied.

With no file, set `done` for each stage from evidence on disk (receipts, commits, output files) and name that evidence.
No evidence means 0 percent.

## 2. Draw it

Hours left use counts of steps, never guesses of hours: 0.10 h per open step an agent does and 0.15 h per open step that
waits on the user. Override with `PROGRESS_HOURS_AGENT` and `PROGRESS_HOURS_YOU`. Label them an estimate.

```
${CLAUDE_PLUGIN_ROOT}/scripts/progress render <<'JSON'
{"project": "...", "due": "...", "finished_when": "...",
 "categories": [{"name": "Build", "count": {"done": 5, "total": 10, "unit": "steps"},
   "stages": [{"name": "A  Core", "done": 100, "note": "max 6 words",
     "open_agent_steps": 0, "open_your_steps": 0}]}],
 "outstanding": [{"item": "...", "owner": "you"}],
 "source": "counted from plan.md, 5 of 10 checkpoints"}
JSON
```

Labels are at most 21 characters, stage names included with their two-space indent. Exit 2 means a label is too long or
the input is bad: shorten the label and rerun. Owners are `you` or `agent`.

Paste the output in one code block. The last line of the block is the source line. Then add one line saying which parts
were counted from the file and which parts you supplied (categories, owners, outstanding items, steps).
