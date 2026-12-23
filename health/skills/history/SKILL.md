---
name: history
description: Use when the user asks what health cleaned up before, wants something back that a health cleanup stopped, moved or archived, or says "undo the cleanup". Lists past cleanups with the line that reverses each one, and runs one only after a yes.
---

# Health history

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health history
```

Show the list as printed, newest first: 20 by default, `--limit N` for more, `--json` for paths. The list is kept on
this Mac and nothing in it is sent. It does not know whether an item was already brought back.

## Bringing something back

1. Ask which item, unless the user already named exactly one.
2. Show its undo line word for word and say what it does. An old server's line starts that program again, but quotes inside its arguments are lost, so read it first; a session's
   line opens the session, so give it to the user to run in a new terminal.
3. Run the line only after a yes to that line. Run it exactly as printed, one item at a time.
4. Report what it printed. If it fails, say so and stop. Do not try another way.
