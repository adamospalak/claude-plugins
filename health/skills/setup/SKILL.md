---
name: setup
description: Use when the user says "set up health" or "update health", or wants the weekly health check installed, updated, changed or removed on this Mac. Asks for the settings one at a time, shows everything it would do, and installs only after a yes.
---

# Health setup

For a new install, follow steps 1 to 3. For an update, one changed setting or a removal, go to "Later".

Installs a weekly job that runs the check and sends one line. Nothing is installed until the user says yes to exactly
what `--print` shows. Setup is not done until the user says the test notification arrived.

## 1. Ask, one at a time

Ask one item per message and wait for the answer. Offer the default where there is one.

1. The folders to watch for repos (worktrees and branches are checked there).
2. Folders inside those to skip, if any (`ignore`): old archives, or repos to leave alone. Nothing in them is searched,
   offered or cleaned. The report says how many folders are skipped.
3. The archive folder. It must be on the same disk as the watched folders, so a move is a rename. Setup creates it.
4. The day and time (default Monday 09:00).
5. Whether to include `/doctor` in the weekly report. Off unless the user chooses it. One run takes about 35 seconds and
   costs about $0.23; it is capped.
6. An optional notify command. It is run with the one summary line as its argument, so any service can carry it to
   a phone. Leave empty for the Mac notification only.
7. An optional send command for finding records. Sending stays off until the keep-private list below is answered,
   even if the answer is "none".
8. The keep-private folders, then the keep-private words. A finding that touches either is never sent. Ask for both
   explicitly, and say that client or employer folders belong here.

Write the answers as a JSON object with the keys `watch`, `ignore`, `archive`, `when`, `doctor`, `notify_command`,
`send_command`, `private_folders`, `private_words` in a temporary file.

## 2. Show, then wait

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --print --answers <file>
```

Show the whole output: the settings, the folder the job runs from, the launcher, the archive folder, the LaunchAgent and the load command. Then ask
whether to install it. Do not install on anything but a clear yes.

## 3. Install, only after a yes

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --install --answers <file>
```

It sends a test notification. Ask whether it arrived. If it did not, setup is not done: check the notify command,
rerun, and ask again. Say "setup is done" only after the user says the notification arrived.

## Later

**Update health** (the plugin was updated, the weekly job still runs its old copy). Show the output of
`python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --print`, then, only after a yes:

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --update
```

It prints the version the job now runs. If it says the job is newer than this plugin, this session still uses the old
plugin: ask the user to restart Claude Code and say "update health" again. If it says the job is off, say so plainly.

**Change a setting.** Write only the settings that change to the answers file. The rest keep their saved value, and
`null` puts one back to its default. Then follow steps 2 and 3.

**Remove the job**, only after a yes:

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --remove
```

Tell the user to do this before uninstalling the plugin, or the job keeps running. If the plugin is already gone,
`~/.local/share/agent-health/health setup --remove` does the same. Reports, settings and undo lines stay.
