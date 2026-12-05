---
name: usage
description: Use when the user asks where their Claude Code usage, tokens or time went, for a usage report, or for usage grouped by task kind, skill, agent, model, outcome or day. Reads session logs already on disk.
---

# Usage

Run the audit CLI with the flags the user gave and show its output as is.

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/audit usage [flags]
```

Flags (pass only the ones the user asked for; with none, the last 7 days):

- `--since YYYY-MM-DD`, `--week`, `--day` set the period.
- `--by kind|skill|agent|model|outcome|day` sets the grouping.
- `--all-projects` reads every project on this machine, not just this one.
- `--record` writes audit_result records into the current git repo's `.records/`. Use it only when the user asks.
- `--json` prints the table as JSON.

Rules:

- Print the CLI output unchanged. Do not reword, round or summarize the numbers.
- If it exits non-zero, show the message and stop.
- Never read session logs yourself. The CLI does that and keeps numbers and ids only.
