---
name: compare
description: Use only when the user explicitly asks to compare two versions of a plugin or skill, or a plugin against plain Claude Code, with sample cases. This runs real model calls. Never run it unasked.
---

# Compare

Runs cases through `claude plugin eval` for side A and side B (or A against plain Claude Code).
This makes real model calls and uses real usage. Never run it unless the user asked for it.

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/audit compare [A] [B] [--plain] [--setup ARM_FILE] [--cases DIR] [--runs N]
```

Steps, in order:

1. Show the plan first. Run the command with the user's flags and no `--yes`, and answer no to the prompt so nothing runs:
   `printf 'n\n' | python3 ${CLAUDE_PLUGIN_ROOT}/scripts/audit compare <flags>`
2. Show the printed plan as is: cases, runs per side, total runs, expected cost.
3. Ask the user for an explicit go. Wait for a clear yes in their own words.
4. Only then run the same command again with `--yes` added, and show the output as is.

Rules:

- No go, no run. Silence or a vague answer is not a go.
- Do not add `--yes` on the first run.
- If the user changes the flags or `--runs`, show a new plan and ask again.
- If the plan prints "no cases found", stop and say so.
