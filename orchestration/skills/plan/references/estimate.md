# The estimate

The estimate comes from a separate audit tool when it is installed.

1. Check: `command -v audit`. macOS ships an unrelated `/usr/sbin/audit`, so a path alone proves nothing.
2. Run per kind of work in the plan:
   `audit estimate --kind <kind> --agents <n> --model <model> --json`
3. Accept the output only when it is JSON whose shape field reads `audit.estimate/1`. Read time, tokens and window
   share from it and put one line per kind in the yes summary.
4. Anything else (command missing, non-zero exit, other output): write "Estimate: <n> agents" with the agent count
   and the models, and say that no estimate tool is installed.

Never invent a time or token figure.
