# design.md: sections and an example

Every section starts with a level 2 heading whose text must match exactly. What `orch check design` reads:

- All nine sections are present: Why, Goals, Non-goals, Anti-goals, Constraints, Approach, Decisions, Research,
  Left to the builder.
- No section holds `TBD`, `TODO` or `[NEEDS CLARIFICATION`.
- `## Research`: each line starts with `FOUND:`, `INFERRED:` or `SELF:` and carries a source, or the section is the
  word `none`.

What each section holds:

- Why: the reason for the job, in the user's terms.
- Goals: what done looks like, one bullet each.
- Non-goals: what this job does not do (may be done later).
- Anti-goals: what this job must not cause.
- Constraints: limits the build must keep (versions, platforms, budgets, rules of the repo).
- Approach: the chosen approach in a few lines. This is the text shown with the design approval.
- Decisions: `- His: ...` for the user's calls, with their dated words; `- My call: ...` for yours.
- Research: the tagged, sourced claims.
- Left to the builder: what the design leaves open on purpose.

## Example

```
# Design

## Why

Reports can only be read on screen; the user needs them in a spreadsheet.

## Goals

- A CSV button on the reports page downloads the visible columns.

## Non-goals

- Dark mode (logged for later).

## Anti-goals

- No new server endpoint.

## Constraints

- Works in Safari and Chrome.

## Approach

Build the CSV in the browser from the loaded table and download it as a file.

## Decisions

- His: approach B, visible columns only (2026-01-05: "B. Only the visible columns.")
- My call: the file name is <report>-<date>.csv.

## Research

- FOUND: the table holds all rows in memory (source: web/reports.js:88, 2026-01-05)

## Left to the builder

The button's place in the toolbar.
```
