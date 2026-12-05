# intake.md: sections and an example

Every section starts with a level 2 heading whose text must match exactly. `orch new` writes the skeleton;
replace each `TBD` by editing the file. `## His words` holds the user's words byte for byte and is never edited.

What `orch check intake` reads:

- `## Size`: starts with one of `small`, `medium`, `large`. Extra words after it are fine.
- `## Approaches`: a line `Pick: <approach>` (a leading `- ` is fine).
- Every section has content and none holds `TBD` or `TODO` (His words is exempt).

What the next phases rely on:

- `## Intent`: every item of the user's words, numbered by order, mapped to an intent or ruled out.
  An item is one ask, fact or wish. Long brain dumps produce long lists; that is the point.
- `## His answers`: each answer verbatim, in quotes, with the date from `date +%F`. Write `none` when no
  question was asked.

## Example (medium)

```
# Intake

## Size

medium. 5 files in one area; one approach to pick; 2 questions.

## His words

Add CSV export to the reports page. Also the date column is wrong in Safari. Maybe dark mode later.

## Intent

- 1 CSV export on the reports page: a button that downloads the current report as CSV.
- 2 date column wrong in Safari: fix the date parsing so Safari shows the same dates as other browsers.
- 3 dark mode later: out: the user said later; logged as a follow-up.

## Approaches

- A: build the CSV on the server, one new endpoint.
- B: build the CSV in the browser from the loaded table.
- Pick: B

## His answers

- 2026-01-05: "B. Only the visible columns."
```

## Example (small)

```
## Size

small. One file, reversible, nothing to weigh.

## Intent

- 1 rename add to sum_two in calc.py: rename the function and its callers.

## Approaches

- Pick: as asked

## His answers

none
```

BUILD-LOG line for that small job, appended to `docs/jobs/BUILD-LOG.md`:

```
2026-01-05 2026-01-05-rename-add: renamed add to sum_two in calc.py; python3 -m unittest passed
```
