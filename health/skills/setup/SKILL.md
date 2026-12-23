---
name: setup
description: Use when the user says "set up health" or wants the weekly health check installed, changed or removed on this Mac. Asks for the settings one at a time, shows everything it would do, and installs only after a yes.
---

# Health setup

Installs a weekly job that runs the check and sends one line. Nothing is installed until the user says yes to exactly
what `--print` shows. Setup is not done until the user says the test notification arrived.

## 1. Ask, one at a time

Ask one item per message and wait for the answer. Offer the default where there is one.

1. The folders to watch for repos (worktrees and branches are checked there).
2. The archive folder. It must be on the same disk as the watched folders, so a move is a rename.
3. The day and time (default Monday 09:00).
4. Whether to include `/doctor` in the weekly report. Off unless he chooses it. One run takes about 35 seconds and
   costs about $0.23; it is capped.
5. An optional notify command. It is run with the one summary line as its argument, so any service can carry it to
   a phone. Leave empty for the Mac notification only.
6. An optional send command for finding records. Sending stays off until the keep-private list below is answered,
   even if the answer is "none".
7. The keep-private folders, then the keep-private words. A finding that touches either is never sent. Ask for both
   explicitly, and say that client or employer folders belong here.

Write the answers as a JSON object with the keys `watch`, `archive`, `when`, `doctor`, `notify_command`,
`send_command`, `private_folders`, `private_words` in a temporary file.

## 2. Show, then wait

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --print --answers <file>
```

Show the whole output: the settings, the folder the job runs from, the LaunchAgent and the load command. Then ask
whether to install it. Do not install on anything but a clear yes.

## 3. Install, only after a yes

```
python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --install --answers <file>
```

It sends a test notification. Ask whether it arrived. If it did not, setup is not done: check the notify command,
rerun, and ask again. Say "setup is done" only after the user says the notification arrived.

## Later

- Update the weekly copy after the plugin updates: `health setup --update`, only after a yes.
- Remove the job: `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/health setup --remove`. Tell the user to run it before
  uninstalling the plugin, or the job keeps running.
