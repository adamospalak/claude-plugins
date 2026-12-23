# health

Finds what agent work left behind on a Mac, tells you once a week in one line, and cleans up only what you pick.
Nothing is deleted, and every cleanup prints the line that reverses it.

```
DEMO  made-up names; nothing on this Mac was read or changed

The notification, once a week:
  health: 5 things to clean up. Open Claude and say "clean up".

The report:

HEALTH  demo-mac  health check, Mon 05 Jan          5 things to clean up

1  Quiet sessions     2 open, idle up to 6 days
2  Old servers        1 with no owner, oldest 9 days
3  Merged worktrees   3 clean, safe to archive
4  Merged branches    2, already merged
5  Test logs          2 test folders, 340 MB

For info  session logs 3.0 GB, up 400 MB since last time
Not offered  2 worktrees (1 uncommitted changes, 1 used recently); 1 sessions (1 waiting on you)
Skipped folders  1 (your setting)
Not checked  nothing

Say "clean up" and pick numbers.

After "clean up" and your pick, each item says how to get it back:

done  worktree dark-mode: moved to the archive folder
  undo: git -C ~/code/shop worktree move ~/archive/shop/dark-mode ~/code/shop-dark-mode
done  branch typo-fix: saved, name removed
  undo: git -C ~/code/shop branch typo-fix refs/archive/demo/typo-fix
```

## Install

Needs macOS, Claude Code 2.1.337 or later and Python 3.9 or later. It uses only the Python standard library.

```
/plugin install health --marketplace adamospalak/claude-plugins
```

## First five minutes

1. Say "show me the health demo" for the sample above. It touches nothing.
2. Say "set up health". It asks for your folders, shows everything it would install, and waits for your yes.
3. Say "health check" for your own report, then "clean up" to pick what goes.

## What it finds

| Group | Offered for cleanup when |
|---|---|
| Quiet sessions | open and idle over 72 h, not waiting on you, nothing still running under them |
| Old servers | dev servers, MCP servers, headless browsers and `claude -p` runs with no parent, over 24 h old |
| Merged worktrees | merged into the default branch, clean, over 14 days old, no process working inside |
| Merged branches | merged, not checked out anywhere, over 14 days old, not on the keep list |
| Test logs | session logs of test projects that lived under a temp folder, untouched 14 days |

Everything else is counted under "Not offered" with the reason. "Not checked" always appears; a check that could not
run is never reported as fine. Thresholds are settings. Folders you choose to skip are never searched or cleaned, and the
report says how many there are.

## What it never does

- Delete anything. Worktrees are moved, branches are saved under `refs/archive/<run id>/<name>` first, logs are moved.
- Force or group-kill. A session or server gets a normal stop signal to one exact pid, after the pid, start time and
  command are checked again.
- Clean without your pick. `health clean` refuses unless a pick from this session, in the last 30 minutes, matches the
  report. A headless run cannot ask, so it can never clean.
- Put a name or a path in a notification. Notifications and `--line` carry counts, and whether the plugin was updated
  or removed.
- Send a finding that touches a keep-private folder or word.
- Update or remove itself.

## What leaves your Mac

Nothing, unless you turn it on in setup:

| Setting | What goes out |
|---|---|
| Notify command | the one-line summary, to the command you chose |
| Send command | finding records with names and paths, to the command you chose, minus anything that touches a keep-private folder or word |
| `/doctor` | one Claude request a week, capped at $1 |

Like any Claude Code session, what a skill prints is read by Claude.

## Use

- `health:check` ("health check"): show the report, change nothing.
- `health:clean` ("clean up"): names every quiet session, asks what to stop and what to archive, then cleans.
- `health:history` ("undo the cleanup"): past cleanups, each with its way back.
- `health:setup` ("set up health", "update health"): the weekly job and its settings.

The CLI is `scripts/health`: `check [--only NAME] [--json | --line] [--details] [--sessions F]`, `checks`, `ask`,
`clean`, `mute`, `history`, `demo`, `setup`, `weekly`, `send`. Exit codes for `check`: 0 nothing to clean up, 1 something to clean up,
2 bad usage, 3 a check could not run.

## Undo

Every action prints its way back (the undo line), and "undo the cleanup" lists those lines later. They are kept in
health's own folder (`~/.local/share/agent-health/`, or `$AGENT_HEALTH_HOME`).

| Group | Way back |
|---|---|
| Quiet sessions | `claude --resume <id>` |
| Old servers | the command and folder it ran from, as `ps` showed them; quotes around arguments are lost |
| Worktrees | the `git worktree move` in reverse |
| Branches | `git branch <name> refs/archive/<run id>/<name>` |
| Test logs | the move-back line |

## Updating

The weekly job runs from its own copy, so a plugin update does not change it. After an update, the next weekly
notification says so, and "update health" moves the job to the new version once you say yes. The weekly job compares
its copy with the version installed on your Mac; it does not look online for newer ones.

`health check` also tells you when the weekly job has not finished a run for over 8 days.

## Uninstalling

Remove the weekly job before uninstalling the plugin: ask Claude to "remove the weekly health job", or run the command
below, which also works when the plugin is already gone. It unloads the job and moves its file to the archive folder.
Without it the job keeps running from its own copy, and says so each week.

```
~/.local/share/agent-health/health setup --remove
```

Reports, settings and undo lines stay in `~/.local/share/agent-health/` until you remove that folder yourself.

## Compared with the built-ins

Reported, not gated. Health does not replace these; it covers what they leave out.

| Built-in | What it does | What health adds |
|---|---|---|
| `/doctor` | checks installation and settings | the weekly job can attach its text as advice; type `/doctor` yourself in a session, a skill cannot start it |
| `claude doctor` | the same check from the shell | nothing; health never runs it |
| `/skill-doctor` | checks skills | not covered |
| `claude agents` | lists sessions | idle time, and a cleanup for quiet ones |
| `/usage` | plan usage | not covered; see the audit plugin |
| `/insights` | a report on your sessions | not covered |
| the session task list | one session's tasks | not covered |

## Known limits

- A question asked in plain text looks idle to Claude Code's session state. That is why `clean` names every quiet
  session before you pick, and why you can leave any out.
- The pick guard stops mistakes, not a determined program running as you: one that writes the pick itself, points
  `AGENT_HEALTH_HOME` somewhere else, or claims another session's id is not stopped.
