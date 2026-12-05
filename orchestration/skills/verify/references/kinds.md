# Verifying by kind of work

## Code
- Run the full suite, not only the new tests. Name every failure, including ones the build did not cause.
- Run the feature end to end once, through its real entry point.
- Mutation check (medium and large): apply the plan's one-line mutation on a scratch copy, run the proof, expect a
  failure, discard the copy. A proof that still passes is a fail for that criterion.

## UI
- Use a copy of the data, restored per page, because clicks can change data.
- Playwright, one isolated browser per session. Screenshot each changed page at 390 px and 1280 px wide.
- Look at every screenshot: layout, overflow, empty states, text that is cut off. Passing tests do not prove a
  screen is right.
- Phone flows that cross the network (sign-in, push, links) need a real HTTP request, not a test client.

## Documents
- Render to the format the reader gets and look at every page.
- Re-derive each number from its source and compare. Trace each claim to a file and line or a cited source.
- Check names, dates and units against the source, not against the draft.

## Results
- pass: the proof ran and showed the criterion holds.
- fail: the proof ran and showed it does not.
- inconclusive: the proof could not run, or did not reach the criterion. Say why under Not checked.
