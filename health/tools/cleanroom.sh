#!/usr/bin/env bash
# Clean-room run for the health and operations plugins (PLAN Task 13). One small model call.
# Usage: health/tools/cleanroom.sh
# Needs the Keychain item "claude-cleanroom-token" (a claude setup-token token).
# Re-runs itself under env -i with only HOME, PATH, TERM, CLAUDE_CODE_OAUTH_TOKEN, a fresh empty
# CLAUDE_CONFIG_DIR and a fresh AGENT_HEALTH_HOME. Copies both plugins out of their repo, plants one
# old merged worktree and one parentless dev server, and checks what the plugins say about them.
# Prints PASS or FAIL per check; exits 1 on any FAIL, 2 if the token is missing.
# Never deletes anything: temp dirs stay. Stops only the one server it started, by its pid.
set -euo pipefail
WT="Studio""Kalapso"
KP="KALA""PSO_"

SELF="${BASH_SOURCE[0]}"
SELF_DIR="$(cd "$(dirname "$SELF")" && pwd)"
HEALTH_SRC="$(cd "$SELF_DIR/.." && pwd)"
OPS_SRC="$(cd "$HEALTH_SRC/../operations" && pwd)"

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
  cd "$HOME"
  exec env -i HOME="$HOME" PATH="$clean_path" TERM="${TERM:-dumb}" \
    CLAUDE_CODE_OAUTH_TOKEN="$TOKEN" CLAUDE_CONFIG_DIR="$(mktemp -d)" \
    AGENT_HEALTH_HOME="$(mktemp -d)" PYTHONDONTWRITEBYTECODE=1 \
    HEALTH_SRC="$HEALTH_SRC" OPS_SRC="$OPS_SRC" \
    /bin/bash "$SELF_DIR/$(basename "$SELF")" --inner
fi

# ---- inside the clean environment ----
FAILS=0
pass() { echo "PASS: $1"; }
fail() { echo "FAIL: $1"; FAILS=$((FAILS + 1)); }

echo "== Step 1: environment is clean =="
if env | grep -q "^${KP}"; then fail "no ${KP} variable"; else pass "no ${KP} variable"; fi
if env | grep -q "$WT"; then fail "no environment value names the home work tree"; else pass "no environment value names the home work tree"; fi

ROOT="$(mktemp -d)"
mkdir -p "$ROOT/plugins" "$ROOT/watch" "$ROOT/archive"
cp -R "$HEALTH_SRC" "$ROOT/plugins/health"
cp -R "$OPS_SRC" "$ROOT/plugins/operations"
H="python3 $ROOT/plugins/health/scripts/health"
P="python3 $ROOT/plugins/operations/scripts/progress"
if grep -rIl -e "$WT" -e "$KP" "$ROOT/plugins" > /dev/null; then fail "copied plugins carry no private term"; else pass "copied plugins carry no private term"; fi

echo "== Step 2: both plugins validate and their tests pass out of the repo =="
for pl in health operations; do
  if claude plugin validate --strict "$ROOT/plugins/$pl" > /dev/null 2>&1; then pass "validate --strict $pl"; else fail "validate --strict $pl"; fi
  for py in /usr/bin/python3 python3; do
    set +e
    out="$(cd "$ROOT/plugins/$pl" && $py -m unittest discover -s tests 2>&1 | tail -1)"; rc=$?
    set -e
    if [ "$rc" -eq 0 ] && [ "$out" = "OK" -o "${out#OK}" != "$out" ]; then pass "$pl tests on $py: $out"; else fail "$pl tests on $py: $out"; fi
  done
done

echo "== Step 3: plant one old merged worktree and one parentless dev server =="
REPO="$ROOT/watch/repo"
mkdir -p "$ROOT/watch/skipped"
mkdir -p "$REPO"
cd "$REPO"
git init -q -b main
git config user.name "cleanroom"
git config user.email "cleanroom@example.invalid"
echo "# throwaway" > README.md
git add README.md
OLD="$(python3 -c 'import datetime as d; print((d.datetime.now()-d.timedelta(days=20)).strftime("%Y-%m-%dT%H:%M:%S"))')"
GIT_COMMITTER_DATE="$OLD" GIT_AUTHOR_DATE="$OLD" git commit -qm init
GIT_COMMITTER_DATE="$OLD" git worktree add -q -b planted-old "$ROOT/watch/planted-wt"
git init -q -b main "$ROOT/watch/skipped/repo2"
GIT_COMMITTER_DATE="$OLD" git -C "$ROOT/watch/skipped/repo2" -c user.name=cleanroom -c user.email=cleanroom@example.invalid commit -q --allow-empty -m init
GIT_COMMITTER_DATE="$OLD" git -C "$ROOT/watch/skipped/repo2" worktree add -q -b skipped-old "$ROOT/watch/skipped/skipped-wt"
( cd "$ROOT"; nohup python3 -m http.server 0 --bind 127.0.0.1 > "$ROOT/server.log" 2>&1 & )
sleep 2
# A launcher (a waiting shell, or the /usr/bin/python3 shim) may sit between launchd and the server.
# Stop those launchers, found by pid in this run's own fresh folder, so the server is left parentless:
# the state the check looks for. Then record every server pid so Step 8 stops exactly those.
REAL_ROOT="$(cd "$ROOT" && pwd -P)"
SPIDS="$(python3 - "$REAL_ROOT" <<'PY'
import os, signal, subprocess, sys, time
root = sys.argv[1]

def mine():
    out = subprocess.run(["lsof", "-a", "-d", "cwd", "-u", str(os.getuid()), "-Fpn"],
                         stdout=subprocess.PIPE, universal_newlines=True).stdout
    pid, found = None, {}
    for ln in out.splitlines():
        if ln.startswith("p"):
            pid = int(ln[1:])
        elif ln.startswith("n") and ln[1:] == root and pid is not None and pid != os.getpid():
            row = subprocess.run(["ps", "-o", "ppid=,command=", "-p", str(pid)], stdout=subprocess.PIPE,
                                 universal_newlines=True).stdout.strip()
            if row:
                ppid, cmd = row.split(None, 1)
                found[pid] = (int(ppid), cmd)
    return found

procs = mine()
servers = [p for p, (pp, c) in procs.items() if "http.server" in c and not any(q != p and procs[q][0] == p for q in procs)]
for p in servers:
    pp = procs[p][0]
    if pp != 1 and pp in procs:
        os.kill(pp, signal.SIGTERM)  # the launcher in our own folder, never the server
time.sleep(1)
print(" ".join(str(p) for p in servers))
PY
)"
SPID=""
for p in $SPIDS; do
  if [ -z "$SPID" ] && [ "$(ps -o ppid= -p "$p" | tr -d ' ')" = "1" ]; then SPID="$p"; fi
done
PPID_NOW="none"
if [ -n "$SPID" ]; then PPID_NOW="$(ps -o ppid= -p "$SPID" | tr -d ' ')"; fi
echo "planted server processes: $SPIDS; parentless one $SPID, parent $PPID_NOW"
python3 - "$ROOT" <<'PY'
import json, os, sys
root = sys.argv[1]
home = os.environ["AGENT_HEALTH_HOME"]
s = {"watch": [os.path.join(root, "watch")], "archive": os.path.join(root, "archive"), "hours_orphan": 0,
     "ignore": [os.path.join(root, "watch", "skipped")]}
open(os.path.join(home, "settings.json"), "w").write(json.dumps(s))
PY

echo "== Step 4: health check finds both =="
set +e
$H check --json > "$ROOT/check.json" 2> "$ROOT/check.err"; rc=$?
set -e
echo "check exit $rc"
RID="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$ROOT/check.json")"
if python3 - "$ROOT/check.json" "$ROOT/watch/planted-wt" <<'PY'
import json, os, sys
d = json.load(open(sys.argv[1]))
want = os.path.realpath(sys.argv[2])
ok = any(f["check"] == "worktrees" and f["kind"] == "offer" and os.path.realpath(f["path"]) == want for f in d["findings"])
sys.exit(0 if ok else 1)
PY
then pass "planted merged worktree is offered"; else fail "planted merged worktree is offered"; fi
if [ "$PPID_NOW" = "1" ] && python3 - "$ROOT/check.json" "$SPID" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
ok = any(f["check"] == "orphans" and f["kind"] == "offer" and f["item"].get("pid") == int(sys.argv[2]) for f in d["findings"])
sys.exit(0 if ok else 1)
PY
then pass "planted orphan server is offered"; else fail "planted orphan server is offered (parent $PPID_NOW)"; fi
if grep -q "skipped-wt" "$ROOT/check.json"; then fail "a skipped folder stays out"; else pass "a skipped folder stays out"; fi
LINE="$($H check --line || true)"
echo "$LINE"
case "$LINE" in *"$ROOT"*|*planted*) fail "--line carries no name or path" ;; *) pass "--line carries no name or path" ;; esac

echo "== Step 4b: demo touches nothing; setup --print names the archive folder =="
DEMO_HOME="$ROOT/demo-home"
if AGENT_HEALTH_HOME="$DEMO_HOME" $H demo | grep -q "^DEMO" && [ ! -e "$DEMO_HOME" ]; then pass "demo prints and writes nothing"; else fail "demo prints and writes nothing"; fi
if $H setup --print | grep -q "^Create the archive folder: "; then pass "setup --print names the archive folder"; else fail "setup --print names the archive folder"; fi

echo "== Step 5: clean refuses with no pick =="
set +e
CLAUDE_CODE_SESSION_ID="cleanroom-session" $H clean --report "$RID" --groups worktrees,orphans > "$ROOT/clean.txt" 2>&1; rc=$?
set -e
cat "$ROOT/clean.txt"
if [ "$rc" -eq 4 ] && [ -d "$ROOT/watch/planted-wt" ] && [ -n "$SPID" ] && kill -0 "$SPID" 2>/dev/null; then
  pass "clean exits 4 with no pick and touches nothing"
else
  fail "clean exits 4 with no pick and touches nothing (exit $rc)"
fi

echo "== Step 6: progress bars from a planted plan =="
cat > "$ROOT/plan.md" <<'MD'
# Throwaway plan

## Build
- [x] one
- [x] two
- [ ] three

## Ship
- [ ] four
- [ ] ~~five~~
MD
set +e
COUNT="$($P count "$ROOT/plan.md" 2>&1)"; rc=$?
set -e
echo "$COUNT"
if [ "$rc" -eq 0 ] && echo "$COUNT" | head -1 | grep -q "^2 of 4 steps"; then pass "count reads 2 of 4 steps"; else fail "count reads 2 of 4 steps (exit $rc)"; fi
BARS="$(printf '%s' '{"project":"throwaway","finished_when":"both steps done","categories":[{"name":"Build","count":{"done":2,"total":3,"unit":"steps"},"stages":[{"name":"  A  Core","done":100,"open_agent_steps":0,"open_your_steps":0},{"name":"  B  Rest","done":0,"open_agent_steps":1,"open_your_steps":0}]}],"outstanding":[]}' | $P render 2>&1 || true)"
echo "$BARS"
if echo "$BARS" | grep -q "^Build .* 67%  2 of 3 steps"; then pass "bars draw with the count beside the percent"; else fail "bars draw with the count beside the percent"; fi

echo "== Step 7: one claude -p run sees both plugins' skills =="
set +e
claude -p --model haiku --plugin-dir "$ROOT/plugins/health" --plugin-dir "$ROOT/plugins/operations" \
  "List the names of the skills available to you that start with health: or operations:, one per line, nothing else." \
  < /dev/null > "$ROOT/skills.txt" 2>&1; rc=$?
set -e
cat "$ROOT/skills.txt"
if [ "$rc" -eq 0 ] && grep -q "health:clean" "$ROOT/skills.txt" && grep -q "operations:progress" "$ROOT/skills.txt"; then
  pass "both plugins load"
else
  fail "both plugins load (exit $rc)"
fi

echo "== Step 8: stop the planted server processes (their pids only) =="
for p in $SPIDS; do kill -TERM "$p" 2>/dev/null || true; done
sleep 1
left=""
for p in $SPIDS; do kill -0 "$p" 2>/dev/null && left="$left $p"; done
if [ -z "$SPIDS" ]; then fail "planted server found"; elif [ -n "$left" ]; then fail "planted server stopped (still running:$left)"; else pass "planted server stopped ($SPIDS)"; fi

echo
echo "temp folder kept: $ROOT"
if [ "$FAILS" -eq 0 ]; then echo "CLEANROOM: ALL PASS"; exit 0; else echo "CLEANROOM: $FAILS FAIL"; exit 1; fi
