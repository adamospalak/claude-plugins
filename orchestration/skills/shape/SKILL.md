---
name: shape
description: Use when the user says "shape it", "research and design this", or a medium or large job has finished Intake. Phase 2 of a job: research what the design needs, ask what is left open, write the design. Writes design.md.
---

# Shape

Phase 2 of a job: Research, Questions, Design. Output: `docs/jobs/<job>/design.md`.
Check: `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check design <job>` exits 0.

## 0. Check the job folder first

Run `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" status` and pick the job (the user's, else the newest).
Then run `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check intake <job>`.

- No job, no `intake.md`, or the intake check fails: say what is missing in one line (for example
  "This job has no intake.md: the size and the user's pick are missing.") and offer to run `orchestration:intake` first.
- Size small: say small jobs end after Intake and Shape is not needed; go on only if the user still asks.
- Read `intake.md` in full: the user's words, Intent, the pick and the answers are the scope.

## 1. Research, only what the design needs

List the questions the design cannot answer without research. Drop any the intake already answers.

- Repo questions go to `orchestration:reader` agents; web questions go to `/deep-research`.
- Agent width: medium up to 3, large up to 5. Say the agent count first, in one line, before dispatch:
  "Research: 3 readers, on X, Y and Z."
- Past about 70% of the 5-hour usage window, ask the user before starting any agent.
- Every claim is tagged and carries a dated source:
  - `FOUND`: read in a source (file:line or URL, and the date read).
  - `INFERRED`: drawn from FOUND lines; the source names what it rests on.
  - `SELF`: a party's claim about its own work (a vendor's docs about its own product, a tool's own changelog).
- Open the source before keeping a claim. Drop any claim with no source.

Brief format, widths and how to merge results: [references/research.md](references/research.md).

## 2. Questions, one at a time

Ask only what research left open and the design needs.

- One question per AskUserQuestion call, your recommended option first and marked "(Recommended)".
- At most 3 per round. Send a PushNotification only when the user may be away.
- Save each answer verbatim and dated in `## Decisions`: `- His: B (2026-01-05: "B, keep it local.")`.
- Run headless: stop BLOCKED with the open questions and your recommendations.

## 3. Design

Write `design.md` in the job folder. Section headings, exactly these, in this order:

```
# Design

## Why
## Goals
## Non-goals
## Anti-goals
## Constraints
## Approach
## Decisions
## Research
## Left to the builder
```

- `## Decisions`: each line says whose call it is: `- His: ...` (from the intake pick and answers) or `- My call: ...`.
- `## Research`: one tagged line per claim, `- FOUND: claim (source: path:line, 2026-01-05)`, or the word `none`.
- No TBD, TODO or `[NEEDS CLARIFICATION` anywhere. Section detail and an example: [references/design-file.md](references/design-file.md).

Then run:

```
"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check design <job>
```

Fix every line it prints and run it again until it exits 0.

## 4. Large jobs: builder check, then design approval

Medium jobs skip this: the design is shown inside the plan yes.

1. Builder check, one round: start one fresh `orchestration:reviewer` agent. Its brief: read `design.md` and
   `intake.md` as the builder who must build from them; list what is unclear, missing or contradicts the user's words.
   Fix what it finds in `design.md`, run `orch check design` again. One round only; anything left goes in `## Decisions`
   as a My call or back to the user as a question.
2. Design approval: run

   ```
   "${CLAUDE_PLUGIN_ROOT}/scripts/orch" approval request <job> --scope design < /dev/null
   ```

   It prints JSON with `question`, `options` and `shown` (the Approach section). Show the user a plain summary of the
   design, then call AskUserQuestion with the printed `question` and `options` verbatim, in the printed order.
   A hook records the answer as the approval. Never write an approval record yourself, and typed text is not the yes.
3. If the user picks "Not yet", ask what to change, edit `design.md`, check again, and request approval again.

## 5. Hand on

Say "Design done. Next: plan it." and run `orchestration:plan` when the user agrees or has already said to go on.
