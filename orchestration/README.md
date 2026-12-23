# orchestration

Runs bigger jobs in Claude Code from files in your repository: plan it, get your yes, build it with worker agents, then
have an agent that did not build it check the result.

## Install

Needs Claude Code 2.1.337 or later and Python 3.9 or later. It uses only the Python standard library.

```
/plugin install orchestration --marketplace adamospalak/claude-plugins
```

## First five minutes

1. Say "set up orchestration". It shows each setting and why. It changes nothing itself.
2. In a git repository, say "let's brainstorm" and describe what you want. It writes your words and the agreed goal down.
3. Say "plan it". You get a plan with tasks, a proof command per goal and a budget, then a question asking for your yes.
4. After your yes, say "build it".

## The phases

Each job is a folder, `docs/jobs/<date>-<name>/`, with one markdown file per phase, so a new session can pick it up.

| Say | Skill | What it does | Writes |
|---|---|---|---|
| "let's brainstorm" | `intake` | captures your words, sizes the job, agrees the goal | `intake.md` |
| "shape it" | `shape` | research, open questions and a design, for medium and large jobs | `design.md` |
| "plan it" | `plan` | tasks, checkpoints, proofs and run rules, then asks for your yes | `plan.md` |
| "build it" | `build` | runs the plan one checkpoint at a time with workers | progress in `plan.md` |
| "check your work" | `verify` | a second look by an agent that did not build it | `verify.md` |
| "close it out" | `closeout` | settles what is open and writes the build log | `closeout.md` |
| "where are we" | `status` | lists jobs, phases and open questions | nothing |

`setup` explains the settings.

## How approval works

- The yes is read from your answer to the approval question. A yes typed in chat, or passed on by another session, is
  never recorded as one.
- Until there is a recorded yes, the hook refuses to send out an `orchestration:worker` agent.
- The yes covers your words, the goal, the decisions and the run rules. Change one of those and it lapses. Editing the
  tasks does not affect it.
- Another session can stop a job. It cannot approve one.

## Settings

Optional, in `.claude/orchestration.json` in your repository.

| Key | Default | Meaning |
|---|---|---|
| `gate_mode` | `observe` | `observe` logs problems with worker briefs and receipts; `enforce` refuses them. A missing yes is refused in both. |
| `sensitivity` | `normal` | `normal`, `private` or `restricted`; restricted records are never sent anywhere |
| `sink` | none | the name of a command that receives records; none means nothing is sent |
| `mockup_before_build` | `false` | `true` makes the plan show a structure mockup before any UI build |

## Known limits

- Any answer that starts with "yes" or "approve" counts, so a typed "Yes, but do not start yet" is recorded as a yes. To
  hold off, pick or type an answer that starts with something else.
- The approval gate catches mix-ups. It is not a security boundary: a program that can run shell commands as you could
  write a yes itself, and the hook does not check which session answered.
- Only `orchestration:worker` agents are gated. Edits by the main session and other agent types are not.
- If a hook hits an error it logs it and lets the call through.
- `verify` is a skill the model follows, not an automatic check.

## Tests

```
python3 -m unittest discover -s orchestration/tests
```
