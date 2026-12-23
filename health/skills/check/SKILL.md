---
name: check
description: Use when the user says "health check" or asks what is left over, what agent work left behind, or what is old on this Mac (quiet sessions, old servers, merged worktrees and branches, test logs). Runs the check and shows the report; it changes nothing.
---

# Health check

Runs the check and shows the report. This skill changes nothing: no stop, no move, no archive.

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health check
```

Show the output as printed. Add `--details` only if you asked for names; `--only NAME` runs one check
(`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health checks` lists them).

Exit codes: 0 nothing to clean up, 1 something to clean up, 2 bad usage, 3 a check could not run. On 3, say which
check could not run (the "Not checked" line names it). Never say "nothing to clean up" after a 3.

## After the report

- If it offers something, say that "clean up" starts the cleanup, where you pick what goes. Do not clean from here.
- If the report ends with a line saying the weekly job's copy is older than the plugin, offer to update it:
  `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --update`. Run it only after a yes.
- If it says the weekly job has not finished a run, show the last lines of the log it names and say what they mean.
- If the user wants to see what health looks like without using their own Mac's data, run
  `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health demo`. It uses made-up names and touches nothing.
- Skills cannot start `/doctor`. If the user wants Claude Code's own advice on settings or installs, tell them to
  type `/doctor` themselves. Never start it by any other route either.
