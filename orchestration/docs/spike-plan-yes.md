# Spike: the plan-yes path (PLAN Task 2)

Run 2026-12-04, 22:37 to 22:41, Claude Code 2.1.337, interactive session in tmux `spike-planyes`, started with
`--settings '{"showClearContextOnPlanAccept":true}' --plugin-dir <probe> --permission-mode plan` in a throwaway git
repo in the scratchpad. The probe plugin logged stdin for PreToolUse and PostToolUse (matcher
`ExitPlanMode|AskUserQuestion`), SessionStart and UserPromptSubmit.

Decision: DESIGN section 5 fallback (AskUserQuestion yes, then print the line to type). The ExitPlanMode path with
"Yes, clear context and use auto mode" fires no PostToolUse at all, so no hook sees his choice in tool data.

## Options on screen (2.1.337)

The ExitPlanMode prompt "Would you like to proceed?" showed:

1. Yes, clear context (5% used) and use auto mode
2. Yes, and use auto mode
3. Yes, manually approve edits
4. Tell Claude what to change

## Finding 1: option 1 (clear context) gives no PostToolUse

Events logged, in order: SessionStart, UserPromptSubmit, PreToolUse AskUserQuestion, PostToolUse AskUserQuestion,
PreToolUse ExitPlanMode (22:38:22), then nothing from the old session. Next event is a SessionStart in a new session:

```json
{"session_id":"b6370f64-bcab-4fd5-a297-eb798a21dc94","hook_event_name":"SessionStart","source":"clear"}
```

(transcript_path, cwd and scratchpad_dir trimmed.) The old session's transcript has no tool_result for the
ExitPlanMode call; its last record is:

```json
{"type":"data-flow-records","v":1,"sessionId":"5bb2770a-b8f8-48fe-9851-4e894cd6213f","records":[{"tool_name":"ExitPlanMode","tool_use_id":"toolu_012N17jSFd3QYDTd2VCvVE37","no_message":true}]}
```

So: no hook event and no tool data field carries the choice. The only traces are PreToolUse ExitPlanMode (fires
before he chooses, so it is not his yes) and SessionStart `source:"clear"` (also fired by a typed `/clear`, and it
carries no plan, no tool_use_id and no link to the old session).

## Finding 2: the cleared session did receive the plan text

The new session's first user message (transcript line 9) was injected by Claude Code, not typed, and did not fire
UserPromptSubmit:

```json
"Implement the following plan:\n\n# Rename `add` → `sum_two` (PLANMARK-7731)\n\n**Context:** ... \n\nIf you need specific details from before exiting plan mode (...), read the full transcript at: ~/.claude/projects/<scratch-repo-project>/5bb2770a-b8f8-48fe-9851-4e894cd6213f.jsonl"
```

First thing the cleared session did: it implemented the plan straight away in auto mode (one Bash call: sed rename,
cat, the plan's verify command; "Allowed by auto mode"), then reported done. It did not start any skill. For the
design this means: the cleared session starts from the ExitPlanMode plan text, so that text would need to say
"run orchestration:build on plan.md" if this path were ever used.

## Finding 3: option 2 (no clear) does give PostToolUse, but no choice field

Second round in the same session, option 2 picked. PostToolUse fired:

```json
{"session_id":"b6370f64-bcab-4fd5-a297-eb798a21dc94","prompt_id":"487b5dcb-59d0-46d9-b168-d332bdec38bf","permission_mode":"auto","effort":{"level":"high"},"hook_event_name":"PostToolUse","tool_name":"ExitPlanMode","tool_input":{},"tool_response":{"plan":"# Rename `sum_two` → `sum2` (PLANMARK-2222)\n\n...","isAgent":false,"filePath":"~/.claude/plans/first-use-the-askuserquestion-humming-kazoo-of-5bb2770a-b8f8-48fe-9851-4e894cd6213f.md"},"tool_use_id":"toolu_01LPc8MgXLcsmHHQooZwzRLk","duration_ms":6}
```

No field names the option picked. The only hint is top-level `permission_mode` ("auto" after, "plan" in the
PreToolUse). `tool_input` comes back empty; the plan is in `tool_response.plan`. Option 3 was not tried.

## Finding 4: AskUserQuestion answers do reach PostToolUse

```json
{"permission_mode":"plan","hook_event_name":"PostToolUse","tool_name":"AskUserQuestion","tool_input":{"questions":[{"question":"What should the function `add` in calc.py be renamed to?","header":"New name","options":[{"label":"sum_two","description":"Rename add → sum_two"},{"label":"add_two","description":"Rename add → add_two"}],"multiSelect":false}],"answers":{"What should the function `add` in calc.py be renamed to?":"sum_two"},"annotations":{}},"tool_response":{"questions":[...],"answers":{"What should the function `add` in calc.py be renamed to?":"sum_two"},"annotations":{}},"tool_use_id":"toolu_01KRyF5RV7KYsEKHzCr3WzoK","duration_ms":3}
```

The choice is in `tool_response.answers` (also echoed in `tool_input.answers`), keyed by the question text, value
the option label. This is the field `post_tool.py` (Task 6) should read for the approval record.

## Notes for Task 6 and Task 10

- Read the yes from PostToolUse `tool_name == "AskUserQuestion"`, `tool_response.answers[<question>]`, matched
  against the exact yes label the plan skill wrote.
- If ExitPlanMode is kept for showing the plan, option 2 is the only yes that reaches PostToolUse; it carries no
  option field, so treat it as display only, not as the approval.
- Plan mode writes the plan to `~/.claude/plans/<slug>.md` (`planFilePath`); the plugin's `plan.md` is separate.
