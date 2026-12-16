"""Blind judge: one change, one rubric, one reference fix, one JSON verdict from a tool-less claude call."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile

MAX_CHANGE = 150000
SOLVED = ("yes", "partial", "no")
RISK = ("none", "low", "high")


def build_prompt(rubric: str, task: str, change: str, reference: str) -> str:
    note = ""
    if len(change) > MAX_CHANGE:
        note = "\n[NOTE: the change was cut here: %d of %d characters shown]" % (MAX_CHANGE, len(change))
        change = change[:MAX_CHANGE]
    return (rubric.rstrip() + "\n\n"
            "=== TASK TEXT (exactly as the agent got it) ===\n" + task.strip() + "\n=== END TASK TEXT ===\n\n"
            "=== CHANGE (the agent's work, to grade) ===\n" + change.rstrip() + note + "\n=== END CHANGE ===\n\n"
            "=== REFERENCE FIX (one accepted answer, not the only one) ===\n" + reference.rstrip()
            + "\n=== END REFERENCE FIX ===\n\nReply with only the JSON object.\n")


def _first_object(text: str):
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            c = text[i]
            if in_str:
                if esc:
                    esc = False
                elif c == "\\":
                    esc = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[start:i + 1])
                    except ValueError:
                        break
        start = text.find("{", start + 1)
    return None


def _check(v: dict):
    if v.get("solved") not in SOLVED:
        return "bad field: solved"
    if v.get("in_scope") not in ("yes", "no"):
        return "bad field: in_scope"
    q = v.get("quality")
    if isinstance(q, bool) or not isinstance(q, int) or not 1 <= q <= 5:
        return "bad field: quality"
    if v.get("risk") not in RISK:
        return "bad field: risk"
    if not isinstance(v.get("out_of_scope"), list):
        return "bad field: out_of_scope"
    return None


def judge_one(prompt: str, claude: str, env=None, timeout: int = 900) -> dict:
    out = {"costUsd": None, "error": None}
    work = tempfile.mkdtemp(prefix="judge-")
    try:
        try:
            r = subprocess.run([claude, "-p", "--model", "opus", "--output-format", "json", "--tools", "", "--", prompt],  # --tools takes a list: -- ends it
                               cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            out["error"] = "timeout"
            return out
        except OSError as e:
            out["error"] = "cannot run claude: %s" % e.__class__.__name__
            return out
        try:
            data = json.loads(r.stdout)
        except ValueError:
            out["error"] = "not JSON: claude output"
            return out
        if not isinstance(data, dict):
            out["error"] = "not JSON: claude output"
            return out
        cost = data.get("total_cost_usd")
        out["costUsd"] = cost if isinstance(cost, (int, float)) else None
        if data.get("is_error"):
            out["error"] = "claude reported an error"
            return out
        text = data.get("result")
        verdict = _first_object(text) if isinstance(text, str) else None
        if not isinstance(verdict, dict):
            out["error"] = "not JSON: reply"
            return out
        bad = _check(verdict)
        out.update(verdict)
        out["error"] = bad
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)
