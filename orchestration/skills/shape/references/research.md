# Research for Shape

## What to research

Only what the design needs. Start from the job's `intake.md`: each Intent line and the pick. A question is worth an
agent when the answer changes the approach, a constraint or a decision. Questions the user already answered, or that
one Read or Grep settles, need no agent.

## Width

| Size | Agents at most |
|---|---|
| medium | 3 |
| large | 5 |

Say the count first, in one line, before any dispatch. Past about 70% of the 5-hour usage window, ask the user first.

## Who gets which question

- Repo questions (how this code works, where a thing lives, what a test proves): one `orchestration:reader` agent
  per question, started with the Agent tool. Read-only.
- Web questions (how a library or service behaves, prior art, limits): `/deep-research`.

## Brief for a reader

One question, the paths or URLs to start from, and the answer shape:

```
Question: <one question>
Start from: <paths or URLs>
Answer: the direct answer first, then one claim per line tagged FOUND, INFERRED or SELF,
each with a source and a date.
```

## Tags

- FOUND: read in a source. Source is `path:line` or a URL, plus the date read.
- INFERRED: a conclusion from FOUND lines. The source names the lines it rests on.
- SELF: a party's claim about its own work, such as a vendor's page about its own product. Keep it marked SELF, so the
  design does not treat it as an outside check.

## Merging into design.md

Copy each kept claim into `## Research` as one line:

```
- FOUND: the export endpoint streams rows (source: api/export.py:40, 2026-01-05)
- INFERRED: streaming avoids the memory limit (source: the FOUND line above and config/limits.py:12)
- SELF: the vendor says the API takes 10 requests a second (source: https://example.com/limits, 2026-01-05)
```

Drop claims with no source. When two sources disagree, keep both and say which the design follows in `## Decisions`.
