# Plan

## Goal and done

He can import GREETING from test_jobs.py and a test proves it.

- AC-1: WHEN test_jobs.py is imported THE SYSTEM SHALL expose a non-empty GREETING.
- AC-2: WHEN the test suite runs THE SYSTEM SHALL pass.

## Decisions

- Approach A, one constant. Alternative B (a function) rejected: nothing to compute. My call: the name GREETING.

## Tasks

### T-1: Add the greeting
- Modify: `test_jobs.py`
- Read first: `test_jobs.py:1-1` for the current value
- Proof: `python3 -m unittest greeting_test`
- Parallel: yes
- Add the greeting.

### T-2: Add the test
- Create: `greeting_test.py`
- Proof: `python3 -m unittest greeting_test`
- Waits on: T-1 because the test imports the constant.

## Checkpoints

### C-1: Greeting works
- Tasks: T-1
- Check: `python3 -m unittest greeting_test`

### C-2: Test in place
- Tasks: T-2
- Check: `python3 -m unittest`

## Proof

- AC-1: `python3 -c "import test_jobs; assert test_jobs.GREETING"` ; mutation: set GREETING to an empty string
- AC-2: `python3 -m unittest` ; mutation: change the asserted text in the test

## Run rules

- Budget: 40 tool calls in total
- Stop: two red checks in a row
- Fix rounds: at most 3

## Open questions

- Q-1: Which greeting text? | blocks-build: no | status: answered

## Approval

2026-01-01 10:00 yes, hash recorded by the hook.

## Progress

plan: 2026-01-01-sample
C-1 done, check ok, commit 0000001

## Deferred

none
