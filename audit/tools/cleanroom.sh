#!/usr/bin/env bash
# Clean-room run for the audit plugin (PLAN Task 14). Calls the model: about 6 small runs.
# Usage: audit/tools/cleanroom.sh
# Needs the Keychain item "claude-cleanroom-token" (a claude setup-token token).
# Re-runs itself under env -i with only HOME, PATH, TERM, CLAUDE_CODE_OAUTH_TOKEN, a fresh empty
# CLAUDE_CONFIG_DIR and a fresh CLAUDE_PLUGIN_DATA. Prints PASS or FAIL per check; exits 1 on any
# FAIL, 2 if the token is missing. Never deletes anything; temp dirs stay.
set -euo pipefail
WT="Studio""Kalapso"
KP="KALA""PSO_"

SELF="${BASH_SOURCE[0]}"
SELF_DIR="$(cd "$(dirname "$SELF")" && pwd)"
PLUGIN="$(cd "$SELF_DIR/.." && pwd)"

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
    case "$d" in *"$WT"*) return 0 ;; esac
    case "$seen" in *":$d:"*) return 0 ;; esac
    seen="$seen$d:"
    clean_path="${clean_path:+$clean_path:}$d"
  }
  for tool in claude git python3; do
    p="$(command -v "$tool" || true)"
    [ -n "$p" ] && add_dir "$(dirname "$p")"
  done
  for d in /usr/bin /bin /usr/sbin /sbin; do add_dir "$d"; done
  cd "$HOME"   # PWD is passed on even under env -i: never start from inside a work tree
  exec env -i HOME="$HOME" PATH="$clean_path" TERM="${TERM:-dumb}" \
    CLAUDE_CODE_OAUTH_TOKEN="$TOKEN" CLAUDE_CONFIG_DIR="$(mktemp -d)" \
    CLAUDE_PLUGIN_DATA="$(mktemp -d)" PYTHONDONTWRITEBYTECODE=1 \
    /bin/bash "$SELF_DIR/$(basename "$SELF")" --inner
fi

# ---- inside the clean environment ----
FAILS=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILS=$((FAILS + 1)); }
AUDIT="python3 $PLUGIN/scripts/audit"

echo "== Step 1: environment is clean =="
if env | grep -q "^${KP}"; then fail "no ${KP} variable"; else pass "no ${KP} variable"; fi
if env | grep -q "$WT"; then fail "no environment value names the home work tree"; else pass "no environment value names the home work tree"; fi

REPO="$(mktemp -d)"
cd "$REPO"
git init -q
git config user.name "cleanroom"
git config user.email "cleanroom@example.invalid"
echo "# throwaway" > README.md
git add README.md
git commit -qm init

echo "== Step 2: one claude -p run, read both ways =="
set +e
claude -p --model haiku --output-format json "Say ok." < /dev/null > "$REPO/../p-result.json" 2>/dev/null
rc=$?
set -e
if [ "$rc" -eq 0 ]; then pass "claude -p ran"; else fail "claude -p ran (exit $rc)"; fi
HARNESS="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("total_cost_usd", 0))' "$REPO/../p-result.json" 2>/dev/null || echo 0)"
echo "harness total_cost_usd: $HARNESS"

echo "== Step 3: audit usage on the clean room's own session =="
set +e
OUT="$($AUDIT usage --day --json 2>&1)"; rc=$?
set -e
echo "$OUT" | head -c 600; echo
if [ "$rc" -eq 0 ] && echo "$OUT" | python3 -c 'import json,sys; d=json.load(sys.stdin); sys.exit(0 if d.get("sessions",0)>=1 else 1)'; then
  pass "audit usage sees the session"
else
  fail "audit usage sees the session"
fi
LOGUSD="$(echo "$OUT" | python3 -c 'import json,sys; d=json.load(sys.stdin); print(sum(g.get("dollars_equiv") or 0 for g in d.get("groups", [])))' 2>/dev/null || echo 0)"
echo "log list price: $LOGUSD"
python3 -c 'import sys; h,l=float(sys.argv[1]),float(sys.argv[2]); print("log-to-harness ratio: %s" % ("%.2f" % (h/l) if l else "n/a"))' "$HARNESS" "$LOGUSD"
set +e
$AUDIT usage --day --record > /dev/null 2>&1; rc=$?
set -e
n="$( (ls "$REPO/.records/audit_result" 2>/dev/null || true) | wc -l | tr -d ' ')"
# The session ended seconds ago: a main session counts as finished only after 2 h idle (DESIGN 5.2),
# so --record must skip it. Writing records is covered by the unit tests.
if [ "$rc" -eq 0 ] && [ "$n" -eq 0 ]; then pass "usage --record skips the unfinished session"; else fail "usage --record skips the unfinished session (exit $rc, $n files)"; fi

echo "== Step 4: audit compare --plain on the sample cases, 1 run =="
set +e
$AUDIT compare "$PLUGIN" --plain --runs 1 --yes > "$REPO/../compare.txt" 2>&1; rc=$?
set -e
cat "$REPO/../compare.txt" | tail -15
if [ "$rc" -eq 0 ]; then pass "compare --plain"; else fail "compare --plain (exit $rc)"; fi

echo "== Step 5: one sample case through --setup, throwaway arm on an empty folder =="
EMPTY="$(mktemp -d)"; ROOT="$(mktemp -d)"; ONE="$(mktemp -d)"
cp -R "$PLUGIN/evals/usage-week" "$ONE/"
printf '{"name": "throwaway", "folder": "%s", "run_root": "%s", "config": "%s", "env": {}, "args": ["--model", "haiku"]}\n' \
  "$EMPTY" "$ROOT" "$CLAUDE_CONFIG_DIR" > "$REPO/../arm.json"
set +e
$AUDIT compare --setup "$REPO/../arm.json" --cases "$ONE" --runs 1 --yes > "$REPO/../setup.txt" 2>&1; rc=$?
set -e
tail -10 "$REPO/../setup.txt"
if [ "$rc" -eq 0 ]; then pass "compare --setup"; else fail "compare --setup (exit $rc)"; fi

echo
if [ "$FAILS" -eq 0 ]; then echo "CLEANROOM: ALL PASS"; exit 0; else echo "CLEANROOM: $FAILS FAIL"; exit 1; fi
