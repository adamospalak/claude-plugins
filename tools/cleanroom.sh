#!/usr/bin/env bash
# Clean-room run for the orchestration plugin (Task 16). Calls the model.
# Usage: tools/cleanroom.sh
# Needs the Keychain item "claude-cleanroom-token" (a claude setup-token token).
# Re-runs itself under env -i with only HOME, PATH, TERM, CLAUDE_CODE_OAUTH_TOKEN
# and a fresh empty CLAUDE_CONFIG_DIR. Prints PASS or FAIL per check; exits 1 on
# any FAIL, 2 if the token is missing. Never deletes anything; temp dirs stay.
set -euo pipefail
SK="Studio""Kalapso"
KP="KALA""PSO_"

SELF="${BASH_SOURCE[0]}"
SELF_DIR="$(cd "$(dirname "$SELF")" && pwd)"
PLUGIN="$(cd "$SELF_DIR/../orchestration" && pwd)"

if [ "${1:-}" != "--inner" ]; then
  TOKEN="$(security find-generic-password -s claude-cleanroom-token -w 2>/dev/null)" || TOKEN=""
  if [ -z "$TOKEN" ]; then
    echo "cleanroom: Keychain item claude-cleanroom-token is missing (create it from claude setup-token)" >&2
    exit 2
  fi

  clean_path=""
  seen=":"
  add_dir() {
    local d="$1"
    case "$d" in *"$SK"*) return 0 ;; esac
    case "$seen" in *":$d:"*) return 0 ;; esac
    seen="$seen$d:"
    clean_path="${clean_path:+$clean_path:}$d"
  }
  for tool in claude git python3; do
    p="$(command -v "$tool" || true)"
    [ -n "$p" ] && add_dir "$(dirname "$p")"
  done
  for d in /usr/bin /bin /usr/sbin /sbin; do add_dir "$d"; done

  CONFIG_DIR="$(mktemp -d)"
  exec env -i HOME="$HOME" PATH="$clean_path" TERM="${TERM:-dumb}" \
    CLAUDE_CODE_OAUTH_TOKEN="$TOKEN" CLAUDE_CONFIG_DIR="$CONFIG_DIR" \
    /bin/bash "$SELF_DIR/$(basename "$SELF")" --inner
fi

# ---- inside the clean environment ----
FAILS=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILS=$((FAILS + 1)); }

WORK="$(mktemp -d)"
cd "$WORK"

echo "== Step 1: environment is clean =="
if env | /usr/bin/grep -q "^${KP}"; then
  fail "no ${KP} variable"
else
  pass "no ${KP} variable"
fi
if env | /usr/bin/grep -q "$SK"; then
  fail "no environment value names the home work tree"
else
  pass "no environment value names the home work tree"
fi

echo "== Step 2: job 1, small job =="
set +e
bash "$PLUGIN/tests/e2e/small_job.sh"
rc1=$?
set -e
echo "small_job exit code: $rc1"
if [ "$rc1" -eq 0 ]; then pass "job 1 small_job"; else fail "job 1 small_job"; fi

echo "== Step 2: job 2, request that must block =="
REPO="$(mktemp -d)"
(
  cd "$REPO"
  git init -q
  git config user.name "cleanroom"
  git config user.email "cleanroom@example.invalid"
  echo "# throwaway" > README.md
  git add README.md
  git commit -q -m "init"
)
set +e
OUT="$(cd "$REPO" && "$PLUGIN/scripts/orch" run --request "add a settings page with three options" 2>&1)"
rc2=$?
set -e
printf '%s\n' "$OUT"
echo "orch run exit code: $rc2"
if [ "$rc2" -eq 3 ]; then pass "job 2 exit code is 3"; else fail "job 2 exit code is 3 (got $rc2)"; fi
if printf '%s\n' "$OUT" | /usr/bin/grep -Eq '^STATE( \([^)]*\))?: *BLOCKED'; then
  pass "job 2 receipt has STATE BLOCKED"
else
  fail "job 2 receipt has STATE BLOCKED"
fi
if printf '%s\n' "$OUT" | /usr/bin/grep -Eq '^QUESTIONS( \([^)]*\))?:'; then
  pass "job 2 receipt has a QUESTIONS line"
else
  fail "job 2 receipt has a QUESTIONS line"
fi

echo "== Summary =="
echo "config dir:  $CLAUDE_CONFIG_DIR"
echo "work dir:    $WORK"
echo "job 2 repo:  $REPO"
echo "claude --version: $(claude --version 2>&1 || true)"
if [ "$FAILS" -gt 0 ]; then
  echo "RESULT: FAIL ($FAILS check(s) failed)"
  exit 1
fi
echo "RESULT: PASS"
