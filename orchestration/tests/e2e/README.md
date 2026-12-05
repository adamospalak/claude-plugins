# End-to-end small job
small_job.sh makes a temp git repo with calc.py and runs one `claude -p` brainstorm request that renames add to sum_two.
It calls the model, so it costs usage and is not run in CI.
Run: `bash orchestration/tests/e2e/small_job.sh`; it prints PASS or FAIL per assertion and the temp repo path (never deleted, JSON in result.json), and exits 1 on any FAIL.
Env: `ORCH_E2E_MODEL` (passed as --model) and `ORCH_E2E_CLAUDE_ARGS` (extra claude args, word-split).
