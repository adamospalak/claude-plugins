# operations

Plain progress bars for long jobs, with a step counter that reads a plan file.

## Install

```
/plugin install operations --marketplace adamospalak/claude-plugins
```

## Use

Ask "progress bar", "how far along" or "how much is left". The `operations:progress` skill counts the plan or checklist
in the repo, fills in categories, owners and outstanding items, and draws the block.

```
scripts/progress count <file> [--json]   counts checkpoints or checkboxes, exit 2 if there are no steps
scripts/progress render < input.json     draws the block, exit 2 on bad input or a label over 21 characters
```

Fields use `open_agent_steps` and `open_your_steps`. Hours left are an estimate from counts: `PROGRESS_HOURS_AGENT`
(default 0.10) and `PROGRESS_HOURS_YOU` (default 0.15) per open step. Each run adds a line to `progress.jsonl` in
`$CLAUDE_PLUGIN_DATA`, else `~/.local/share/agent-progress/`, so the rates can be checked later.

It never edits a plan or ticks a box.

## Compared with built-ins

Reported, not gated: `/usage` shows plan limits, not job progress. The session task list shows one session's tasks, with
no bars, owners or hours left.

## Tests

```
/usr/bin/python3 -m unittest discover -s operations/tests
```
