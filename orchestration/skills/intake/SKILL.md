---
name: intake
description: Use when the user says "let's brainstorm", gives a brain dump, types /intake, or brings a new request to build. Phase 1 of a job: capture their words, size the job, align on what to build. Writes intake.md.
---

# Intake

Phase 1 of a job: Capture, Size, Align. Output: `docs/jobs/<date>-<slug>/intake.md`.
Check: `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check intake <job>` exits 0.

## 0. Check the job folder first

Run `"${CLAUDE_PLUGIN_ROOT}/scripts/orch" status`. Intake is the first phase, so nothing earlier can be missing.
If a job for this same request already has an `intake.md`, continue that one and say so in one line;
do not start a second job. Otherwise start a new one in step 1.

## 1. Capture

Save the user's words verbatim, brain dumps whole, with no tidying. Create the job and its skeleton
`intake.md` by passing the words on standard input (the CLI saves them byte for byte):

```
"${CLAUDE_PLUGIN_ROOT}/scripts/orch" new <slug> <<'WORDS'
<the user's words, exactly as given>
WORDS
```

The command prints the job folder. Then read what the user pointed at (files, links, earlier jobs).
Never edit the `## His words` section after this; every other section you fill by editing the file.

## 2. Size, one line

Tick the signals, write which fired, take the bigger size when they split:

| Size | Signals (any one fires it, except small, which needs all) |
|---|---|
| small | clear what and done; 1-2 files; reversible; nothing to weigh; nothing leaves the machine |
| medium | one area, about 3-10 files; an approach to pick; 1-3 questions for the user |
| large | 10+ files or several areas; parallel pieces; sourced research needed; risky areas (money, auth, deleting data, anything leaving the machine); more than 3 questions |

Say it in one line and go on, for example: "Medium, 4 files, one approach to pick. Say small or large to change it."
One word from the user overrides the call. Write `## Size` as the size word first, then the signals that fired:
`medium. 4 files in one area; one approach to pick.`

**Small jobs end in Intake.** Do it now in this session, run the check that proves it, append one line
to `docs/jobs/BUILD-LOG.md` (create it if absent): date, job folder, what changed, the check and its result.
Fill `intake.md` (Intent, `Pick: as asked`, His answers `none`), run `orch check intake`, done.
No Shape, no Plan, no approval, unless agents run or anything leaves the machine: then treat it as medium.

## 3. Align, one message

One message holds: what the user wants, in your words; what you found; your recommendation; 2-3 approaches.
Then ask only the questions that change the build. Ask "why" only when their words do not answer it.
Their pick is their sign-off.

Questions:
- At most 3 per round, one AskUserQuestion call, your recommended option first and marked "(Recommended)".
- Send a PushNotification only when the user may be away (no reply for a while, or they said they would step out).
- Save each answer verbatim and dated in `## His answers`: `- 2026-01-05: "B, and keep the old name."`
- Run headless (no one to ask): stop BLOCKED with the questions and your recommendations; never take your own
  recommendation as their answer.

## 4. Write intake.md

Sections and formats are in [references/intake-file.md](references/intake-file.md). In short:

- `## Size`: the size word first, then the signals that fired.
- `## His words`: written by `orch new`; never edited.
- `## Intent`: one line per item of the user's words, in their order, every item accounted for:
  `- <item>: <intent>` or `- <item>: out: <reason>`.
- `## Approaches`: the 2-3 approaches as bullets, then `Pick: <approach>`.
- `## His answers`: the dated verbatim answers, or `none`.

No TBD or TODO may remain. Then run:

```
"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check intake <job>
```

Fix every line it prints and run it again until it exits 0.

## 5. Hand on

- small: done after the BUILD-LOG line. Tell the user in one line what changed and the check that passed.
- medium or large: say "Intake done. Next: shape it." and run `orchestration:shape` when the user agrees
  or has already said to go on.
