# audit

audit shows where your Claude Code usage and time went, grouped by task kind and outcome.
It estimates what a launch of N agents will cost before you start it.
It compares two versions of a plugin or skill, or a plugin against plain Claude Code.

## Install

```
/plugin install audit --marketplace adamospalak/claude-plugins
```

## Commands

All three run through the CLI: `python3 <plugin>/scripts/audit <command>`. Inside Claude Code, the skills `usage`, `estimate` and `compare` run them for you.

### usage

```
$ audit usage --week --by kind
2026-11-28 to 2026-12-04: 41 sessions, 112 subagents, 18.3 h active in main sessions (52 h open).

kind     runs  agents  tokens    time  list $  accepted
build      12      70   38.2M  9.1 h   $41.20      9/12
review      9      28    6.4M  2.3 h    $7.85       8/9
other      20      14    2.1M  6.9 h    $3.10         -
Biggest launch: 2026-12-02, 14 agents, 9.8M tokens, kind build.
List-price dollars are an estimate from the logs, not a bill.
```

Flags: `--since YYYY-MM-DD`, `--week` (default), `--day`, `--by kind|skill|agent|model|outcome|day`, `--all-projects`, `--record`, `--json`.

### estimate

```
$ audit estimate --kind build --agents 3
based on 12 runs
wall time: about 40 min (range 22 to 75)
tokens: about 5.1M (range 2.9M to 9.4M)
window share: about 4.0% (range 2.1 to 7.5)
```

Flags: `--kind` and `--agents` (both required), `--model`, `--json`. With too little history it prints "no estimate".

### compare

```
$ audit compare ./my-plugin --plain --runs 2
cases: 3
runs per side: 6
total runs: 12
expected cost: $0.9000
go? [y/N]
```

Flags: `A` and `B` (plugin or skill paths), `--plain` (A against plain Claude Code), `--setup ARM_FILE` (score a setup through the headless runner), `--cases DIR` (default: the `evals/` folder of side A), `--runs N`, `--yes`. The plan always prints first. `--yes` only skips the question.

## What it reads and writes

- It reads only session logs already on disk. It never sends them anywhere.
- It records numbers and ids, never message text.
- `--record` writes `audit_result` records into the `.records/` folder of the current git repo. Run it from the repo you mean. Rows from other projects (with `--all-projects`) go to the plugin's own data folder, marked restricted so a records sink never sends them off the machine. audit never writes into another project's folder.

## Window share and the meter tap

Window share is your usage as a share of the rate-limit window. It is an estimate: audit fits it from hours when only one session ran, and every figure says its basis. The limit is account-wide, so use on another machine is not seen. It appears only when the meter tap has recorded history. Pipe the statusline JSON into the tap from your statusline script, with `AUDIT_METER_FILE` set to a file you choose:

```
echo "$STATUSLINE_JSON" | AUDIT_METER_FILE=~/.audit-meter python3 <plugin>/scripts/audit meter-tap
```

It prints nothing and never fails, so it cannot break your statusline. You can also set the plugin option `meter_file`.

## What the built-ins cover, and what audit adds

| Tool | Covers |
|---|---|
| `/usage` | Your current limits and use, in total. |
| `/insights` | A narrative report on how you use Claude Code. |
| `claude plugin eval` | Runs one plugin's cases and grades them. |
| OpenTelemetry | Raw metrics and events, per session or per call. |

audit groups by task kind and outcome, estimates a launch before it starts, and compares two versions with the same cases.

## Accuracy

Measured on one Mac: the logs read 8 percent under Claude Code's own cost total (ratio 1.08 over 322 sessions), because side calls are not in the logs. In a clean room, one short `claude -p` session read both ways matched exactly (ratio 1.00). Treat list-price dollars as a floor.

Orchestration vs plain Claude Code, measured once on 4 past tasks from one private repo, 2 runs each, graded by each task's original fix tests: orchestration passed 4 of 8, plain Claude Code 2 of 8, at list prices of $7.56 and $6.17 for the 8 runs. The sample is small and the grade rewards matching the original fix, so read it as a first signal, not a verdict.

## Costs

`usage` and `estimate` make no model calls. `compare` runs real model calls. It says how many runs it will make and the expected cost before it starts, and waits for a yes.

## Sample cases

The `evals/` folder holds two small cases: `usage-week` and `estimate-launch`. Each is graded by a regex on the reply and a check that the Skill tool was used. Run them with `audit compare <plugin path> --plain --runs 1`. They show the case format more than the plugin: inside `claude plugin eval`'s sandbox the skill is called, but its shell call to the plugin's script is outside the run's working folder and is blocked, so the reply check fails on both sides. For a real comparison, use your own cases on your own tasks (`--cases`), or `--setup` to run them in a folder you choose.

## Requirements

Claude Code 2.1.337 or later and Python 3.9 or later. Standard library only.
