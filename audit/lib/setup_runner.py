"""audit compare --setup: run a case set under one folder and environment through `claude -p`."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from . import compare

DEFAULT_TURNS = 30
DEFAULT_TIMEOUT = 1800
COMMAND_TIMEOUT = 300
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


def _grade_one(gpath: Path, meta: dict, body: str, text: str, copy: Path, env: dict, claude: str) -> dict:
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
        try:
            r = subprocess.run(meta.get("run", "false"), shell=True, cwd=str(copy), env=env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=COMMAND_TIMEOUT)
            out.update(passed=r.returncode == 0, explanation="exit %d" % r.returncode)
        except subprocess.TimeoutExpired:
            out["explanation"] = "command timed out"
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


def _one_run(arm, case, claude, base_env) -> dict:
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
        t0 = time.monotonic()
        data, err = _claude_p(cmd, str(copy), env, _int(meta.get("timeoutSeconds"), DEFAULT_TIMEOUT))
        wall = time.monotonic() - t0
        data = data or {}
        if err is None and data.get("is_error"):
            err = "claude reported an error"
        text = str(data.get("result", "")) if err is None else ""
        graded, judge_cost = [], 0.0
        gdir = case / "graders"
        for g in sorted(gdir.glob("*.md")) if gdir.is_dir() else []:
            gmeta, gbody = _front(g)
            r = _grade_one(g, gmeta, gbody, text, copy, env, claude) if err is None else \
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
                "error": err, "graders": graded}
    finally:
        shutil.rmtree(str(copy), ignore_errors=True)


def _grader_types(case: Path) -> list:
    gdir = case / "graders"
    return [{"name": g.stem, "type": _front(g)[0].get("type", "regex"), "weight": 1}
            for g in (sorted(gdir.glob("*.md")) if gdir.is_dir() else [])]


def _save(dest: Path, cases: list, partial: bool) -> Path:
    cost = sum((r.get("costUsd") or 0) + (r.get("judgeCostUsd") or 0)
               for c in cases for r in c["arms"]["with"])
    secs = sum(r.get("durationSeconds") or 0 for c in cases for r in c["arms"]["with"])
    final = dest / "setup.json"
    tmp = dest / ".setup.part"
    tmp.write_text(json.dumps({"schemaVersion": 1, "costUsd": cost, "durationSeconds": secs,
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
        for _ in range(runs):
            try:
                entry["arms"]["with"].append(_one_run(arm, case, claude, os.environ))
            except KeyboardInterrupt:
                _save(dest, out, True)
                raise
            _save(dest, out, True)
    return _save(dest, out, False)
