"""audit compare --setup: run a case set under one folder and environment through `claude -p`."""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import compare, prices, reader, report

DEFAULT_TURNS = 30
DEFAULT_TIMEOUT = 1800
COMMAND_TIMEOUT = 300
DEFAULT_SUITE_TIMEOUT = 1800
_FLAGS = {"i": re.IGNORECASE, "m": re.MULTILINE, "s": re.DOTALL}


def load_arm(path) -> dict:
    """Read and check an arm file: {name, folder, run_root, config: "own" or a folder path, env: {str: str}}."""
    try:
        arm = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ValueError("arm file unreadable: %s" % e.__class__.__name__)
    if not isinstance(arm, dict):
        raise ValueError("arm file must hold an object")
    for key in ("name", "folder", "run_root", "config"):
        if not isinstance(arm.get(key), str) or not arm[key].strip():
            raise ValueError("arm file needs a non-empty text %s" % key)
    if not Path(arm["folder"]).is_dir():
        raise ValueError("arm folder is not a folder: %s" % arm["folder"])
    folder = Path(arm["folder"]).resolve()
    run_root = Path(arm["run_root"]).resolve()
    if run_root == folder or folder in run_root.parents:
        raise ValueError("run_root must be outside the arm folder: %s" % arm["run_root"])
    env = arm.get("env", {})
    if not isinstance(env, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in env.items()):
        raise ValueError("arm env must map text to text")
    args = arm.get("args", [])
    if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
        raise ValueError("arm args must be a list of text")
    return {"name": arm["name"], "folder": arm["folder"], "run_root": arm["run_root"],
            "config": arm["config"], "env": dict(env), "args": list(args)}


def _front(path: Path):
    """(front matter dict of key: value lines, body) of a markdown file."""
    text = path.read_text(encoding="utf-8")
    meta, body = {}, text
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() == "---":
                body = "\n".join(lines[i + 1:])
                break
            if ":" in lines[i]:
                k, v = lines[i].split(":", 1)
                meta[k.strip()] = v.strip()
        else:
            meta = {}
    return meta, body.strip()


def _int(v, default):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


def _claude_p(cmd, cwd, env, timeout):
    """Run one headless call; (parsed JSON dict or None, error text or None). Kills the child on any exit."""
    with open(os.devnull, "rb") as nul:
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=nul, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            out, _ = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            return None, "timeout after %ds" % timeout
        except BaseException:
            proc.kill()
            proc.wait()
            raise
    try:
        data = json.loads(out.decode("utf-8", errors="replace"))
    except ValueError:
        return None, "exit %d, output not JSON" % proc.returncode
    if not isinstance(data, dict):
        return None, "exit %d, output not an object" % proc.returncode
    return data, None


def _shell(cmd: str, cwd, env, timeout):
    """Run a shell command in its own process group; (exit code or None on timeout, stdout, stderr)."""
    with open(os.devnull, "rb") as nul:
        proc = subprocess.Popen(cmd, shell=True, cwd=str(cwd), env=env, stdin=nul, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
        try:
            out, err = proc.communicate(timeout=timeout)
            return proc.returncode, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")
        except subprocess.TimeoutExpired:
            _kill(proc)
            out, err = proc.communicate()
            return None, out.decode("utf-8", errors="replace"), err.decode("utf-8", errors="replace")
        except BaseException:
            _kill(proc)
            proc.wait()
            raise


def _kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        proc.kill()


def _write_output(path: Path, code, out: str, err: str, word: str = "exit "):
    """First line the exit code (`exit N` with word, bare N without) or `timeout`, then stdout and stderr."""
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "timeout" if code is None else "%s%d" % (word, code)
    path.write_text(head + "\n" + out + err, encoding="utf-8")


def _suite(meta: dict, copy: Path, env: dict, outfile: Path):
    """Run the case's suite command in the copy and save its output; the exit code, or None (no suite, timeout)."""
    cmd = meta.get("suite")
    if not cmd:
        return None
    code, out, err = _shell(cmd, copy, env, _int(meta.get("suiteTimeoutSeconds"), DEFAULT_SUITE_TIMEOUT))
    _write_output(outfile, code, out, err)
    return code


def _git(copy: Path, args, env=None):
    """Stdout of a git command in the copy, or None when it fails."""
    try:
        r = subprocess.run(["git", "-C", str(copy)] + args, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    except OSError:
        return None
    return r.stdout if r.returncode == 0 else None


def _start_commit(copy: Path):
    if not (copy / ".git").exists():
        return None
    out = _git(copy, ["rev-parse", "HEAD"])
    return out.decode().strip() if out else None


def _save_diff(copy: Path, start: str, outfile: Path):
    """Every change since `start`, committed, staged, unstaged and untracked, through a throwaway index."""
    tmp = tempfile.mkdtemp(dir=str(copy.parent))
    try:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(tmp, "index"))
        if _git(copy, ["read-tree", "HEAD"], env) is None or _git(copy, ["add", "-A"], env) is None:
            return
        diff = _git(copy, ["diff", "--cached", "--binary", start], env)
        if diff is not None:
            outfile.parent.mkdir(parents=True, exist_ok=True)
            outfile.write_bytes(diff)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _log_cost(session_id, config_dir: Path):
    """(list cost, tokens) of the run from its own session log, or (None, None)."""
    if not session_id:
        return None, None
    found = sorted((config_dir / "projects").glob("*/%s.jsonl" % session_id))
    if not found:
        return None, None
    try:
        rows = reader.read_session(found[0], datetime.now(timezone.utc))
    except Exception:
        return None, None
    return (sum(d for d in (report._dollars(r) for r in rows) if d is not None),
            sum(r.total_tokens for r in rows))


def _tokens(usage) -> int | None:
    if not isinstance(usage, dict):
        return None
    cc = usage.get("cache_creation")
    if isinstance(cc, dict) and ("ephemeral_5m_input_tokens" in cc or "ephemeral_1h_input_tokens" in cc):
        write = (cc.get("ephemeral_5m_input_tokens") or 0) + (cc.get("ephemeral_1h_input_tokens") or 0)
    else:
        write = usage.get("cache_creation_input_tokens") or 0
    return (usage.get("input_tokens") or 0) + (usage.get("output_tokens") or 0) \
        + (usage.get("cache_read_input_tokens") or 0) + write


def _grade_one(gpath: Path, meta: dict, body: str, text: str, copy: Path, env: dict, claude: str,
               adir: Path | None = None) -> dict:
    gtype = meta.get("type", "regex")
    out = {"name": gpath.stem, "type": gtype, "weight": 1, "passed": False, "skipped": False}
    if gtype == "regex":
        if meta.get("target", "last_message") != "last_message":
            out.update(skipped=True, explanation="target not supported")
            return out
        try:
            flags = 0
            for ch in meta.get("flags", ""):
                flags |= _FLAGS.get(ch, 0)
            found = re.search(meta.get("pattern", ""), text, flags) is not None
        except re.error:
            out["explanation"] = "pattern invalid"
            return out
        want = meta.get("match", "contains") != "not_contains"
        out.update(passed=found == want, explanation="pattern %s" % ("found" if found else "absent"))
    elif gtype == "file_exists":
        target = (copy / meta.get("path", "")).resolve()
        inside = str(target).startswith(str(copy.resolve()) + os.sep)
        out.update(passed=bool(meta.get("path")) and inside and target.exists(),
                   explanation="file present" if target.exists() else "file absent")
    elif gtype == "command":
        code, gout, gerr = _shell(meta.get("run", "false"), copy, env, COMMAND_TIMEOUT)
        if adir is not None:
            _write_output(adir / ("grader-%s.txt" % gpath.stem), code, gout, gerr, word="")
        if code is None:
            out["explanation"] = "command timed out"
        else:
            out.update(passed=code == 0, explanation="exit %d" % code)
    elif gtype == "llm":
        prompt = ("Grade the answer against the criteria. Reply PASS or FAIL as the first word.\n\n"
                  "Criteria:\n%s\n\nAnswer:\n%s" % (body, text))
        data, err = _claude_p([claude, "-p", "--model", "opus", "--output-format", "json", prompt],
                              str(copy), env, DEFAULT_TIMEOUT)
        reply = str((data or {}).get("result", "")).lstrip()
        out.update(passed=err is None and reply.upper().startswith("PASS"),
                   explanation="judge not calibrated", judgeCostUsd=(data or {}).get("total_cost_usd") or 0)
    else:
        out.update(skipped=True, explanation="grader type not supported")
    return out


def _one_run(arm, case, claude, base_env, dest: Path | None = None, n: int = 1) -> dict:
    meta, prompt = _front(case / "prompt.md")
    env = dict(base_env)
    env.update(arm["env"])
    if arm["config"] != "own":
        env["CLAUDE_CONFIG_DIR"] = arm["config"]
    run_root = Path(arm["run_root"])
    run_root.mkdir(parents=True, exist_ok=True)
    copy = Path(tempfile.mkdtemp(dir=str(run_root)))
    try:
        shutil.copytree(arm["folder"], str(copy), dirs_exist_ok=True, symlinks=True)
        # arm args (for example --permission-mode, --max-budget-usd, --plugin-dir) go before the prompt
        cmd = [claude, "-p", "--output-format", "json", "--max-turns",
               str(_int(meta.get("max_turns"), DEFAULT_TURNS))] + list(arm.get("args", [])) + [prompt]
        start = _start_commit(copy)
        t0 = time.monotonic()
        data, err = _claude_p(cmd, str(copy), env, _int(meta.get("timeoutSeconds"), DEFAULT_TIMEOUT))
        wall = time.monotonic() - t0
        data = data or {}
        if err is None and data.get("is_error"):
            err = "claude reported an error"
        text = str(data.get("result", "")) if err is None else ""
        rel = "runs/%s/%d" % (case.name, n)
        adir = (dest / rel) if dest is not None else None
        suite_exit = None
        if adir is not None:
            if start:
                _save_diff(copy, start, adir / "diff.patch")
            suite_exit = _suite(meta, copy, env, adir / "suite.txt")
        cfg = Path(arm["config"]) if arm["config"] != "own" else \
            Path(env.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"))
        log_usd, log_tok = _log_cost(data.get("session_id"), cfg)
        graded, judge_cost = [], 0.0
        gdir = case / "graders"
        for g in sorted(gdir.glob("*.md")) if gdir.is_dir() else []:
            gmeta, gbody = _front(g)
            r = _grade_one(g, gmeta, gbody, text, copy, env, claude, adir) if err is None else \
                {"name": g.stem, "type": gmeta.get("type", "regex"), "weight": 1, "passed": False,
                 "skipped": False, "explanation": "run failed"}
            judge_cost += r.pop("judgeCostUsd", 0) or 0
            graded.append(r)
        passed = err is None and bool(graded) and all(r["passed"] and not r["skipped"] for r in graded)
        dur = data.get("duration_ms")
        return {"score": 1 if passed else 0, "passed": passed, "turns": data.get("num_turns"),
                "costUsd": data.get("total_cost_usd"), "judgeCostUsd": judge_cost,
                # our own clock: claude -p's duration_ms covers only the last stretch when the run used
                # background tasks; the harness figure is kept beside it
                "durationSeconds": round(wall, 3),
                "harnessDurationSeconds": None if not isinstance(dur, (int, float)) else dur / 1000.0,
                "tokens": _tokens(data.get("usage")), "sessionId": data.get("session_id"),
                "error": err, "graders": graded, "artifacts": None if adir is None else rel,
                "startCommit": start, "suiteExit": suite_exit, "logCostUsd": log_usd, "logTokens": log_tok}
    finally:
        shutil.rmtree(str(copy), ignore_errors=True)


def _grader_types(case: Path) -> list:
    gdir = case / "graders"
    return [{"name": g.stem, "type": _front(g)[0].get("type", "regex"), "weight": 1}
            for g in (sorted(gdir.glob("*.md")) if gdir.is_dir() else [])]


def _baseline(arm, case: Path, dest: Path):
    """When the case has a suite, run it once on a fresh copy of the untouched arm folder."""
    meta = _front(case / "prompt.md")[0]
    if not meta.get("suite"):
        return
    env = dict(os.environ)
    env.update(arm["env"])
    if arm["config"] != "own":
        env["CLAUDE_CONFIG_DIR"] = arm["config"]
    run_root = Path(arm["run_root"])
    run_root.mkdir(parents=True, exist_ok=True)
    copy = Path(tempfile.mkdtemp(dir=str(run_root)))
    try:
        shutil.copytree(arm["folder"], str(copy), dirs_exist_ok=True, symlinks=True)
        _suite(meta, copy, env, dest / "baseline" / case.name / "suite.txt")
    finally:
        shutil.rmtree(str(copy), ignore_errors=True)


def _save(dest: Path, cases: list, partial: bool, arm: dict | None = None) -> Path:
    cost = sum((r.get("costUsd") or 0) + (r.get("judgeCostUsd") or 0)
               for c in cases for r in c["arms"]["with"])
    secs = sum(r.get("durationSeconds") or 0 for c in cases for r in c["arms"]["with"])
    final = dest / "setup.json"
    tmp = dest / ".setup.part"
    tmp.write_text(json.dumps({"schemaVersion": 1, "arm": (arm or {}).get("name"), "args": list((arm or {}).get("args", [])),
                               "costUsd": cost, "durationSeconds": secs,
                               "partial": partial, "cases": cases}, indent=1), encoding="utf-8")
    os.replace(str(tmp), str(final))
    return final


def run_setup(arm: dict, cases_dir, runs: int, claude=None, dest=None) -> Path:
    """Run every case `runs` times under the arm; write results in the compare_table shape, return the file."""
    claude = claude or compare._claude_bin()
    cases_dir = Path(cases_dir)
    if dest is None:
        dest = compare.results_root(cases_dir) / datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = []
    for case in compare.case_dirs(cases_dir):
        entry = {"name": case.name, "dir": case.name, "graders": _grader_types(case),
                 "runsPerCase": runs, "arms": {"with": []}}
        out.append(entry)
        _baseline(arm, case, dest)
        for n in range(1, runs + 1):
            try:
                entry["arms"]["with"].append(_one_run(arm, case, claude, os.environ, dest, n))
            except KeyboardInterrupt:
                _save(dest, out, True, arm)
                raise
            _save(dest, out, True, arm)
    return _save(dest, out, False, arm)
