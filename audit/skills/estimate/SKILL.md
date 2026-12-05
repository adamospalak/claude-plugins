---
name: estimate
description: Use when the user asks what launching N agents of a kind will usually cost in time, tokens and window share, before they start a big launch. Estimates from past runs of that kind.
---

# Estimate

Run the audit CLI with the flags the user gave and show its output as is.

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/audit estimate --kind KIND --agents N [--model MODEL] [--json]
```

- `--kind` and `--agents` are required. If the user did not give them, ask for them. Do not guess.
- `--model` narrows the history to one model.
- `--json` prints JSON.

Rules:

- Print the CLI output unchanged. It shows a range, not one number.
- If it says "no estimate", pass that on. There is not enough history for that kind yet.
- Window share appears only when the meter tap has recorded history.
