# Running the build

## Status lines
One line per checkpoint, for the user: `C-2 done: check ok, 3 of 3 receipts accepted, next C-3.`
A blocked line names what is needed: `C-3 blocked: the check fails on the date parser after 3 fix rounds.`

## Receipts
Workers may return the receipt inline or as a file. For inline text, pipe it to `orch receipt - --brief <path>`.
`--agent-id` and `--transcript` are optional; pass them when the agent result gives them.

## Checking changed files
The brief's FILES are the only files a worker may change. Before the verdict:
- list the changed files in the working tree;
- every one must appear in the receipt's CHANGED and in the brief's FILES;
- a file in CHANGED that did not change is also a defect.
Workers running in parallel share the tree, so compare against the union of the briefs in that checkpoint, then
attribute each file to its owner.

## Blocked and stopped
- A worker returns BLOCKED with questions: ask the user one question at a time, recommendation first, then
  re-dispatch with the answer in the brief.
- A Stop rule fires: stop, write the reason as a Progress line, tell the user, send a phone ping.

## Resuming
"continue the build" reads `plan.md`, takes the claim with `orch claim`, and starts at the first checkpoint without a
Progress line. Addresses use the job id, never a session id.
