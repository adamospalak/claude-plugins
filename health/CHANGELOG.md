# Changelog

## 0.2.0

New
- The weekly job says when the plugin was updated or removed. It never updates or removes itself.
- `health check` says when the weekly job has not finished a run for over 8 days.
- Folders to skip: never searched, offered or cleaned.
- `health history` lists past cleanups with the line that reverses each one.
- `health demo` shows a sample report with made-up names.
- A fixed command, `~/.local/share/agent-health/health`, that works after the plugin is gone.

Fixed
- Setup creates the archive folder. Without it, worktrees and test logs were skipped at cleanup.
- Setup stops if the archive folder is on another disk than a watched folder.
- Changing one setting keeps the others.
- `health check` no longer offers to update a weekly job that was removed.
- `setup --update` and `--install` refuse to run from the weekly job's own copy.
- A failed update puts the old weekly job back, and says so if it cannot.
- An older plugin no longer replaces a newer weekly job.
- Removing the job works when the archive folder is on another disk.
- The undo line of a server works when its program's path holds a space.
- Update messages print a command that runs as shown.

## 0.1.0

First version.
