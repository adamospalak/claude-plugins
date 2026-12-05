"""audit compare: run two plugins (or one against plain Claude Code) through `claude plugin eval`."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import config
from .reader import LogFormatError, read_session

NOT_CALIBRATED = "judge not calibrated"
_SKIP = shutil.ignore_patterns(".git", "__pycache__", "results")


def _claude_bin() -> str:
    return os.environ.get("AUDIT_CLAUDE_BIN") or "claude"


def case_dirs(cases_dir) -> list:
    """Case folders: the subfolders of cases_dir that hold a prompt.md."""
    root = Path(cases_dir)
    if not root.is_dir():
        return []
    return sorted(p for p in root.iterdir() if p.is_dir() and (p / "prompt.md").exists())


def _in_git_repo(path: Path) -> bool:
    probe = Path(path).resolve()
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        out = subprocess.run(["git", "-C", str(probe), "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return out.returncode == 0


def results_root(cases_dir) -> Path:
    """Private results folder: never inside a git repo. Inside one, the plugin data folder keyed by
    the cases path; otherwise a results folder beside the cases folder."""
    cases_dir = Path(cases_dir)
    if _in_git_repo(cases_dir):
        digest = hashlib.sha256(str(cases_dir.resolve()).encode()).hexdigest()[:12]
        return config.plugin_data_dir() / "compare" / digest
    return cases_dir.parent / "results"


def _result_files(root: Path) -> list:
    if not root.is_dir():
        return []
    return sorted(p for p in root.glob("*/*.json") if not p.name.endswith("-aggregate.json"))


def _runs_of(result: dict) -> list:
    return [r for c in result.get("cases", []) for arm in (c.get("arms") or {}).values() for r in arm]


def _past_cost_per_run(root: Path):
    cost, n = 0.0, 0
    for f in _result_files(root):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        k = len(_runs_of(d))
        if k and isinstance(d.get("costUsd"), (int, float)):
            cost += float(d["costUsd"])
            n += k
    return cost / n if n else None


def plan_runs(sides, cases_dir, runs, plain: bool = False) -> dict:
    n = len(case_dirs(cases_dir))
    arms = 2 if plain else 1
    total = len(list(sides)) * n * runs * arms
    per = _past_cost_per_run(results_root(cases_dir))
    return {"cases": n, "runs_per_case": runs, "sides": len(list(sides)),
            "runs_per_side": n * runs * arms, "total_runs": total,
            "expected_cost_usd": None if per is None else per * total}


def stage(side, cases_dir) -> Path:
    """Copy the side plugin and the case folders into a fresh temp folder (outside any repo)."""
    staged = Path(tempfile.mkdtemp(prefix="audit-compare-"))
    try:
        shutil.copytree(str(side), str(staged), ignore=_SKIP, dirs_exist_ok=True)
        evals = staged / "evals"
        evals.mkdir(exist_ok=True)
        if Path(cases_dir).resolve() != (Path(side) / "evals").resolve():
            for child in list(evals.iterdir()):
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child)
                else:
                    child.unlink()
        for c in case_dirs(cases_dir):
            target = evals / c.name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(str(c), str(target), ignore=_SKIP)
    except BaseException:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    return staged


def _tokens(trace) -> int | None:
    try:
        p = Path(trace)
        if not p.is_file():
            return None
        return sum(r.total_tokens for r in read_session(p, datetime.now(timezone.utc)))
    except (OSError, LogFormatError, ValueError, TypeError):
        return None


def run_side(staged, runs, plain, claude=None, dest=None, label="side", results_root_dir=None) -> Path:
    """Run plugin eval on a staged plugin, copy the results to the private folder, return the file."""
    staged = Path(staged)
    claude = claude or _claude_bin()
    out = staged / "eval-result.json"
    cmd = [claude, "plugin", "eval", str(staged), "--json", str(out), "--trust-plugin", "--no-publish",
           "--ablation", "with-without" if plain else "none", "--runs", str(runs)]
    err_path = staged / "eval-stderr.txt"
    with open(os.devnull, "rb") as nul, open(str(err_path), "wb") as err:
        proc = subprocess.Popen(cmd, stdin=nul, stdout=subprocess.DEVNULL, stderr=err)
        try:
            code = proc.wait()
        except BaseException:
            proc.kill()
            proc.wait()
            raise
    # plugin eval exits 1 when a case scores below its threshold and 2 when its cost ceiling stops it;
    # both still write the results file, which is what counts
    if code not in (0, 1, 2) or not out.exists():
        try:
            tail = err_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
        except OSError:
            tail = []
        raise RuntimeError("plugin eval failed for %s (exit %d)%s" % (label, code, (": " + " | ".join(tail)) if tail else ""))
    data = json.loads(out.read_text(encoding="utf-8"))
    for run in _runs_of(data):
        run["tokens"] = _tokens(run.get("tracePath")) if run.get("tracePath") else None
    if dest is None:
        base = Path(results_root_dir) if results_root_dir else config.plugin_data_dir() / "compare"
        dest = base / datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / (label + ".json")
    tmp = dest / ("." + label + ".part")
    tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(final))
    for agg in sorted((staged / "evals" / "results").glob("*/aggregate-result.json")):
        shutil.copyfile(str(agg), str(dest / (label + "-aggregate.json")))
    return final


def _side_stats(runs: list):
    n = len(runs)
    if not n:
        return None
    passes = sum(1 for r in runs if r.get("passed"))
    toks = [r.get("tokens") for r in runs]
    if not toks[0:1] or any(t is None for t in toks) or not passes:
        # tokens fall back to the trace when the copy has none
        toks = [r.get("tokens") if r.get("tokens") is not None else _tokens(r.get("tracePath") or "") for r in runs]
    tokens = None if (not passes or any(t is None for t in toks)) else sum(toks) / passes
    secs = [r.get("durationSeconds") for r in runs]
    seconds = None if (not passes or any(s is None for s in secs)) else sum(secs) / passes
    return {"runs": n, "passes": passes, "pass_rate": passes / n, "pass_k": 1 if passes == n else 0,
            "tokens_per_pass": tokens, "seconds_per_pass": seconds}


def compare_table(results_a, results_b) -> dict:
    a = json.loads(Path(results_a).read_text(encoding="utf-8"))
    b = json.loads(Path(results_b).read_text(encoding="utf-8")) if results_b else None
    by_a = {c["name"]: c for c in a.get("cases", [])}
    by_b = {c["name"]: c for c in (b or {}).get("cases", [])}
    cases, cost = {}, float(a.get("costUsd") or 0)
    if b is not None:
        cost += float(b.get("costUsd") or 0)
    for name in list(by_a) + [n for n in by_b if n not in by_a]:
        ca, cb = by_a.get(name), by_b.get(name)
        sa = _side_stats(((ca or {}).get("arms") or {}).get("with", []))
        if b is None:
            sb = _side_stats(((ca or {}).get("arms") or {}).get("without", []))
        else:
            sb = _side_stats(((cb or {}).get("arms") or {}).get("with", []))
        graders = [g for c in (ca, cb) if c for g in c.get("graders", [])]
        cases[name] = {"a": sa, "b": sb, "judge_not_calibrated": any(g.get("type") == "llm" for g in graders)}
    return {"cases": cases, "cost_usd": cost}


def side_summary(table: dict, key: str, results_path) -> dict:
    """One side's numbers across all cases, for its audit-result record."""
    sides = [c[key] for c in table["cases"].values() if c[key] is not None]
    runs = sum(s["runs"] for s in sides)
    passes = sum(s["passes"] for s in sides)

    def mean(field):
        vals = [s[field] for s in sides]
        return None if not vals or any(v is None for v in vals) else sum(vals) / len(vals)
    try:
        cost = float(json.loads(Path(results_path).read_text(encoding="utf-8")).get("costUsd") or 0)
    except (OSError, ValueError):
        cost = None
    return {"cases": len(sides), "runs": runs, "passes": passes,
            "pass_rate": passes / runs if runs else None,
            "pass_k": 1 if sides and all(s["pass_k"] == 1 for s in sides) else 0,
            "tokens_per_pass": mean("tokens_per_pass"), "seconds_per_pass": mean("seconds_per_pass"),
            "harness_cost_usd": cost,
            "judge_not_calibrated": any(c["judge_not_calibrated"] for c in table["cases"].values())}


def _record_sides(table: dict, files: list) -> None:
    from . import recording
    for i, f in enumerate(files):
        label = "a" if i == 0 else "b"
        recording.record_compare_side(label, f, side_summary(table, label, f), Path.cwd())


def _fmt(v, spec="%.0f") -> str:
    return "unknown" if v is None else spec % v


def format_table(table: dict, two: bool) -> str:
    lines = []
    for name, c in table["cases"].items():
        for key in ("a", "b"):
            s = c[key]
            if s is None:
                continue
            side = key.upper() if two or key == "a" else "plain"
            lines.append("%s side %s: passes %d/%d, pass rate %.2f, pass^k %d, tokens per pass %s, seconds per pass %s"
                         % (name, side, s["passes"], s["runs"], s["pass_rate"], s["pass_k"],
                            _fmt(s["tokens_per_pass"]), _fmt(s["seconds_per_pass"], "%.1f")))
        if c["judge_not_calibrated"]:
            lines.append("%s: %s" % (name, NOT_CALIBRATED))
    lines.append("comparison cost: $%.4f" % table["cost_usd"])
    return "\n".join(lines)


def _cli_setup(args) -> int:
    from . import setup_runner
    try:
        arm = setup_runner.load_arm(args.setup)
    except ValueError as e:
        print(str(e))
        return 2
    cases_dir = Path(args.cases) if args.cases else (Path(args.a) / "evals" if args.a else None)
    if cases_dir is None or not case_dirs(cases_dir):
        print("no cases found: give --cases with a folder of cases")
        return 2
    runs = max(1, int(args.runs or 1))
    n = len(case_dirs(cases_dir))
    print("cases: %d" % n)
    print("runs per case: %d" % runs)
    print("total runs: %d" % (n * runs))
    print("arm: %s" % arm["name"])
    print("run root: %s" % arm["run_root"])
    if not args.yes:
        print("go? [y/N] ", end="", flush=True)
        import sys
        if sys.stdin.readline().strip().lower() != "y":
            print("stopped, nothing ran")
            return 1
    dest = results_root(cases_dir) / datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
    try:
        path = setup_runner.run_setup(arm, cases_dir, runs, dest=dest)
    except KeyboardInterrupt:
        print("interrupted; the copy in progress removed, results so far kept in %s" % dest)
        return 130
    except (shutil.Error, OSError) as e:
        print("setup run failed: %s" % e.__class__.__name__)
        return 1
    table = compare_table(path, None)
    _record_sides(table, [path])
    print(format_table(table, two=False))
    return 0


def cli(args) -> int:
    if getattr(args, "setup", None):
        return _cli_setup(args)
    if not args.a:
        print("audit compare needs a plugin path")
        return 2
    plain = bool(args.plain)
    sides = [Path(args.a)] if (plain or not args.b) else [Path(args.a), Path(args.b)]
    cases_dir = Path(args.cases) if args.cases else sides[0] / "evals"
    if not case_dirs(cases_dir):
        print("no cases found in %s" % cases_dir)
        return 2
    runs = max(1, int(args.runs or 1))
    plan = plan_runs(sides, cases_dir, runs, plain=plain)
    print("cases: %d" % plan["cases"])
    print("runs per side: %d" % plan["runs_per_side"])
    print("total runs: %d" % plan["total_runs"])
    print("expected cost: %s" % (_fmt(plan["expected_cost_usd"], "$%.4f")))
    if not args.yes:
        print("go? [y/N] ", end="", flush=True)
        import sys
        if sys.stdin.readline().strip().lower() != "y":
            print("stopped, nothing ran")
            return 1
    root = results_root(cases_dir)
    dest = root / datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
    staged_all, files = [], []
    try:
        for i, side in enumerate(sides):
            label = "a" if i == 0 else "b"
            staged = stage(side, cases_dir)
            staged_all.append(staged)
            try:
                files.append(run_side(staged, runs, plain, dest=dest, label=label))
            finally:
                shutil.rmtree(staged, ignore_errors=True)
        table = compare_table(files[0], files[1] if len(files) > 1 else None)
    except KeyboardInterrupt:
        print("interrupted; temp folders removed, results so far kept in %s" % dest)
        return 130
    except RuntimeError as e:
        print(str(e))
        return 1
    finally:
        for s in staged_all:
            shutil.rmtree(s, ignore_errors=True)
    _record_sides(table, files)
    print(format_table(table, two=len(sides) > 1))
    return 0
