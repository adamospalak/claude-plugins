#!/usr/bin/env python3
"""SubagentStop for orchestration:worker: write the receipt record."""
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common  # noqa: E402

TAIL = 2 * 1024 * 1024
HEAD = 256 * 1024


def _handback_message(path):
    try:
        text = _common.read_tail(path, TAIL)
    except (OSError, TypeError):
        return None
    for line in reversed(text.split("\n")):
        if "SubagentHandback" not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        content = (obj.get("message") or {}).get("content")
        for part in content if isinstance(content, list) else []:
            if isinstance(part, dict) and part.get("name") == "SubagentHandback":
                msg = (part.get("input") or {}).get("message")
                if isinstance(msg, str):
                    return msg
    return None


def _brief_for(root, job, text, transcript):
    cands = [text]
    try:
        cands.append(_common.read_head(transcript, HEAD))
    except (OSError, TypeError):
        pass
    for c in cands:
        m = re.search(r"^Brief:\s*(\S+\.md)\s*$", c or "", re.M)
        if m:
            p = Path(m.group(1))
            if not p.is_absolute():
                p = Path(root) / p
            if p.is_file():
                return p
    if job is not None and (job / "briefs").is_dir():
        found = sorted((job / "briefs").glob("*.md"), key=lambda p: p.stat().st_mtime)
        if found:
            return found[-1]
    return None


def handler(data):
    if data.get("agent_type") != "orchestration:worker":
        return None
    cwd = data.get("cwd")
    root = _common.jobs_root(cwd)
    if not root:
        return None
    from orch import receipt
    transcript = data.get("agent_transcript_path")
    text = _handback_message(transcript) or data.get("last_assistant_message")
    if not isinstance(text, str) or not text.strip():
        _common.log_error(cwd, "worker stopped with no receipt text")
        return None
    job = _common.claimed_job(root, data.get("session_id"))
    brief_path = _brief_for(root, job, text, transcript)
    if brief_path is None:
        _common.log_error(cwd, "worker receipt has no findable brief; no record written")
        return None
    receipt.write(receipt.parse(text), brief_path, cwd=cwd, session_id=data.get("session_id"),
                  agent_id=data.get("agent_id"), transcript_path=transcript,
                  parent_transcript_path=data.get("transcript_path"))
    return None


if __name__ == "__main__":
    _common.run(handler)
