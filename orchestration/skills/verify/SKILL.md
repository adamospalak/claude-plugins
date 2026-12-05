---
name: verify
description: Use when the user says "verify this" or "check your work", or the build skill reaches its verify step. Checks finished work against its done criteria with a second look by an agent that did not build it, and writes verify.md.
---

# Verify

The Verify step on any work; the build skill also runs it after the last checkpoint. Writes `verify.md` in the job
folder. The CLI is `"${CLAUDE_PLUGIN_ROOT}/scripts/orch"`.

## 0. Check the job folder first

- Find the job: the one named, else the newest folder under `docs/jobs/`.
- No `plan.md`: there are no done criteria to check. Say what is missing and offer to run `orchestration:plan`
  (or `orchestration:intake` when there is no job folder). If the user declines, verify against the request as stated
  and report inline, marking every result inconclusive where no criterion exists.
- Uncommitted changes in the tree: verify runs on the committed tree. Say so and stop until they are committed.
- Base commit: the commit before the build's first checkpoint (the parent of the first commit named in Progress).
  Note it as `<base>`.

## 1. Rules from the base commit

Read the rules and checks the work is judged by from `<base>`, never from the working tree, so a change cannot edit
its own check:

```
git show <base>:docs/jobs/<job-id>/plan.md
git show <base>:<path of any test or lint config the proofs use>
```

## 2. Cheap checks first

On the committed tree: the full test suite, linters, type checks, each Proof command from `plan.md`. For medium and
large jobs, try each Proof line's mutation on a scratch copy and confirm the proof fails; then restore.

## 3. The real thing, per kind of work

- Code: run it the way a user would (the command, the endpoint, the script) and read the output.
- UI: open every changed screen with Playwright and take screenshots at phone width (390 px) and desktop width
  (1280 px), on a copy of the data, never live data. Look at each screenshot yourself before passing it.
- Documents: render them (PDF, HTML, slides) and look at the result; re-derive every number from its source; trace
  every claim to its source.

Details per kind: `references/kinds.md`.

## 4. One second look

By an agent that did not build it, once:
- code: run `/code-review` once on the diff from `<base>`;
- anything with a screen, and documents going to someone else: dispatch a fresh `orchestration:reviewer` with the
  screenshots or the rendered document and the criteria, and nothing from the build.

## 5. Fix rounds

Findings go back to the build as fixes (worker, receipt, verdict, commit). At most 3 rounds; stop early when a round
repeats the last one's findings. What is left goes to the user.

## 6. Write verify.md and check it

Sections, headings exactly:
- `## Results`: one line per criterion, `- AC-1: pass|fail|inconclusive | <proof command and its last line>`.
- `## Rounds`: rounds used and what each fixed.
- `## Not checked`: what was not checked and why, or none.
- `## Verified-by`: who gave the second look and when, e.g. `/code-review, 2026-01-01` or
  `fresh orchestration:reviewer, 2026-01-01`.

Then run:

```
"${CLAUDE_PLUGIN_ROOT}/scripts/orch" check verify <job-id>
```

Fix what it prints until it prints `ok: verify <job-id>`. Add the Verified-by line to the final commit message as a
trailer: `Verified-by: <same text>`.

## Output

`docs/jobs/<job-id>/verify.md`, passing `orch check verify`, and the Verified-by trailer on the final commit.
Tell the user the result in one line; send a phone ping when it needs the user.
