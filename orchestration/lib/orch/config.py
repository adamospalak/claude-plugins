"""Reads .claude/orchestration.json with defaults."""
import datetime
import json
import os
from typing import Dict


def _root(cwd: str) -> str:
    from orch import records
    return records.repo_root(cwd) or cwd


def load(cwd: str, write: bool = False) -> Dict:
    cfg = {
        "gate_mode": "observe",
        "observe_since": None,
        "sensitivity": "normal",
        "sink": None,
        "mockup_before_build": False,
    }
    path = os.path.join(_root(cwd), ".claude", "orchestration.json")
    stored = {}
    try:
        with open(path) as f:
            data = json.load(f)
        if isinstance(data, dict):
            stored = data
    except (OSError, ValueError):
        stored = {}
    cfg.update(stored)
    if not cfg.get("observe_since"):
        cfg["observe_since"] = datetime.date.today().isoformat()
        if not write:
            return cfg
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            merged = dict(stored)
            merged["observe_since"] = cfg["observe_since"]
            with open(path, "w") as f:
                json.dump(merged, f, indent=2)
                f.write("\n")
        except OSError:
            pass
    return cfg
