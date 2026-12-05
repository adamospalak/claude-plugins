---
name: setup
description: Use when the user runs /setup or asks "set up orchestration" or what settings the plugin needs. Shows each setting with why and the exact JSON and where it goes. Never edits any settings file.
---

# Setup

Shows the settings this plugin needs. This skill never edits any settings file and never changes a setting itself;
it prints them, and the user adds them. Say so to the user at the start. It writes nothing and needs no job folder.

Print each item below as: the setting, one line of why, where it goes, and the exact JSON to add. Then offer to read
the current files and say which items are already present (reading is fine; changing is the user's).

## 1. Clear context on plan accept (user settings)

Why: after the user accepts a plan, the build starts in a fresh context, so the long planning talk does not crowd it.

Where: user settings (the user-level settings.json that /config edits).

```json
{ "showClearContextOnPlanAccept": true }
```

## 2. Repo settings (`.claude/orchestration.json` in the repo)

Why: per repo choices the hooks and CLI read. Every key is optional; the defaults below apply when it is absent.
Commit this file so every session in the repo sees the same values.

```json
{
  "gate_mode": "observe",
  "observe_since": null,
  "sensitivity": "normal",
  "sink": null,
  "mockup_before_build": false
}
```

One line each, detail in `references/settings.md`:

- `gate_mode`: `observe` logs what the approval gate would block; switch to enforce once the log looks right.
- `observe_since`: the date observe began (YYYY-MM-DD); filled in on first use when null.
- `sensitivity`: `normal`, `private` or `restricted`; restricted never sends records anywhere.
- `sink`: the name of a sink in the plugin's sink map (section 3), or null to send nothing.
- `mockup_before_build`: true makes the plan show a structure mockup before any UI build.

## 3. Sink map (plugin user config)

Why: records leave the repo only through a sink the user names, so the command lives in the user's own config, not in
the repo.

Where: the plugin's user config option `sinks`, set through the plugin settings in Claude Code. It reaches the plugin
as the environment variable `CLAUDE_PLUGIN_OPTION_SINKS`. Value: a JSON object from sink name to the command as a
list of words; each record is piped to it on stdin.

```json
{ "team-log": ["sh", "-c", "cat >> /path/to/records.jsonl"] }
```

## 4. Optional

- Cross session messages. Why: lets another session's note or stop reach this one. Where: user settings.

  ```json
  { "crossSessionInbound": "accept" }
  ```

- Playwright isolated profile. Why: two sessions running browser checks at once do not share one profile. Where: the
  Playwright MCP server args in the user's MCP config; the user adds `--isolated` to its `args` list.

  ```json
  { "args": ["@playwright/mcp@latest", "--isolated"] }
  ```

## 5. Finish

End with one line: nothing was changed; these are for the user to add, and running /setup again shows them again.
