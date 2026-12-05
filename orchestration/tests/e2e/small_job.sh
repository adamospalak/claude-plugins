#!/usr/bin/env bash
# End-to-end small job. Calls the model; not run in CI.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN="$(cd "$SCRIPT_DIR/../.." && pwd)"
TMP="$(mktemp -d)"
FAILS=0

check() {
  # check <label> <command...>; PASS when the command succeeds
  local label="$1"
  shift
  if "$@" >/dev/null 2>&1; then
    echo "PASS: $label"
  else
    echo "FAIL: $label"
    FAILS=$((FAILS + 1))
  fi
}

cd "$TMP"
git init -q
git config user.name "e2e"
git config user.email "e2e@example.invalid"
printf 'def add(a, b):\n    return a + b\n' > calc.py
git add calc.py
git commit -q -m "calc"

args=(-p "let's brainstorm: rename function add to sum_two in calc.py"
  --plugin-dir "$PLUGIN" --permission-mode auto --output-format json)
if [ -n "${ORCH_E2E_MODEL:-}" ]; then
  args+=(--model "$ORCH_E2E_MODEL")
fi
if [ -n "${ORCH_E2E_CLAUDE_ARGS:-}" ]; then
  # shellcheck disable=SC2206
  extra=($ORCH_E2E_CLAUDE_ARGS)
  args+=("${extra[@]}")
fi
claude "${args[@]}" > "$TMP/result.json" || echo "note: claude exited non-zero"

intakes=(docs/jobs/*/intake.md)
one_intake() { [ "${#intakes[@]}" -eq 1 ] && [ -f "${intakes[0]}" ]; }
check "exactly one docs/jobs/*/intake.md" one_intake

JOB=""
if one_intake; then
  JOB="$(basename "$(dirname "${intakes[0]}")")"
fi

size_small() {
  awk 'tolower($0) ~ /^#+[ \t]+size/ {f=1; next}
       f && NF {print; exit}' "${intakes[0]}" | grep -qi '^[^A-Za-z]*small'
}
check "intake Size section starts with small" size_small

calc_renamed() { grep -q 'sum_two' calc.py && ! grep -q 'def add' calc.py; }
check "calc.py has sum_two and no 'def add'" calc_renamed

check "orch check intake exits 0" "$PLUGIN/scripts/orch" check intake "$JOB"

buildlog_names_job() { [ -n "$JOB" ] && grep -q -- "$JOB" docs/jobs/BUILD-LOG.md; }
check "BUILD-LOG.md has a line naming the job" buildlog_names_job

no_approval() {
  [ -z "$(find . -name .approval-request.json -print -quit)" ] &&
    [ -z "$(find . -path '*/.records/approval/*' -type f -print -quit)" ]
}
check "no approval request or approval record" no_approval

echo "temp repo: $TMP"
[ "$FAILS" -eq 0 ] || exit 1
