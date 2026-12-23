"""Shared records library: one immutable JSON file per record."""
import hashlib
import json
import os
import random
import socket
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

from orch import config

RECORD_TYPES = ("contract", "receipt", "verdict", "audit_result",
                "health_finding", "session_status", "message", "approval")

SENSITIVITIES = ("normal", "private", "restricted")

_lock = threading.Lock()
_last_ms = [0]
_last_rand = [0]


def _git(cwd: str, *args: str) -> Optional[str]:
    try:
        out = subprocess.run(["git"] + list(args), cwd=cwd, capture_output=True,
                             text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip()


def _common_dir(cwd: str) -> Optional[str]:
    if not os.path.isdir(cwd):
        return None
    out = _git(cwd, "rev-parse", "--git-common-dir")
    if not out:
        return None
    return os.path.realpath(os.path.join(cwd, out))


def repo_root(cwd: str) -> Optional[str]:
    common = _common_dir(cwd)
    if common is None:
        return None
    return os.path.dirname(common)


def _exclude_once(common: str) -> None:
    path = os.path.join(common, "info", "exclude")
    try:
        existing = ""
        if os.path.exists(path):
            with open(path) as f:
                existing = f.read()
        if ".records/" in [ln.strip() for ln in existing.splitlines()]:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a") as f:
            if existing and not existing.endswith("\n"):
                f.write("\n")
            f.write(".records/\n")
    except OSError:
        pass


def records_dir(cwd: str) -> Path:
    common = _common_dir(cwd)
    if common is not None:
        d = Path(os.path.dirname(common)) / ".records"
        d.mkdir(parents=True, exist_ok=True)
        _exclude_once(common)
        return d
    base = os.environ.get("CLAUDE_PLUGIN_DATA") or os.path.join(
        os.path.expanduser("~/.cache/orchestration"))
    digest = hashlib.sha256(os.path.realpath(cwd).encode()).hexdigest()[:12]
    d = Path(base) / digest
    d.mkdir(parents=True, exist_ok=True)
    return d


def uuid7() -> str:
    with _lock:
        ms = int(time.time() * 1000)
        rand = random.getrandbits(74)
        if ms < _last_ms[0] or (ms == _last_ms[0] and rand <= _last_rand[0]):
            ms = _last_ms[0]
            rand = _last_rand[0] + 1
            if rand >= 1 << 74:
                ms += 1
                rand = 0
        _last_ms[0], _last_rand[0] = ms, rand
    rand_a = rand >> 62
    rand_b = rand & ((1 << 62) - 1)
    value = (ms << 80) | (0x7 << 76) | (rand_a << 64) | (0x2 << 62) | rand_b
    h = "%032x" % value
    return "%s-%s-%s-%s-%s" % (h[:8], h[8:12], h[12:16], h[16:20], h[20:])


def _plugin_version() -> str:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                        ".claude-plugin", "plugin.json")
    try:
        with open(path) as f:
            return str(json.load(f).get("version", "unknown"))
    except (OSError, ValueError):
        return "unknown"


def write_record(rtype: str, body: Dict, *, cwd: str,
                 session_id: Optional[str] = None, links: Sequence[str] = (),
                 body_version: int = 1, producer: Optional[str] = None,
                 sensitivity: Optional[str] = None,
                 root: Optional[Path] = None) -> Dict:
    if rtype not in RECORD_TYPES:
        raise ValueError("unknown record type: %s" % rtype)
    if sensitivity is not None and sensitivity not in SENSITIVITIES:
        raise ValueError("unknown sensitivity: %s" % sensitivity)
    if sensitivity is not None:
        level = sensitivity
    elif root is not None:
        level = "normal"
    else:
        level = config.load(cwd).get("sensitivity", "normal")
    top = repo_root(cwd)
    base = top or cwd
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD") if top else None
    commit = _git(cwd, "rev-parse", "HEAD") if top else None
    rec = {
        "type": rtype,
        "header_version": 1,
        "body_version": body_version,
        "id": uuid7(),
        "time": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
        "producer": producer or ("orchestration/" + _plugin_version()),
        "host": socket.gethostname(),
        "repo": os.path.basename(os.path.realpath(base)),
        "branch": branch,
        "commit": commit,
        "session_id": session_id,
        "sensitivity": level,
        "links": list(links),
        "body": body,
    }
    rdir = Path(root) if root is not None else records_dir(cwd)
    rdir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(rec, indent=2, sort_keys=True) + "\n"
    tdir = rdir / rtype
    tdir.mkdir(parents=True, exist_ok=True)
    with open(str(tdir / (rec["id"] + ".json")), "x") as f:
        f.write(text)
    if rec["sensitivity"] != "restricted":
        odir = rdir / "outbox"
        odir.mkdir(parents=True, exist_ok=True)
        try:
            with open(str(odir / (rec["id"] + ".json")), "x") as f:
                f.write(text)
        except FileExistsError:
            pass
    return rec


def read_records(rtype: str, cwd: str, root: Optional[Path] = None) -> List[Dict]:
    d = (Path(root) if root is not None else records_dir(cwd)) / rtype
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            with open(str(p)) as f:
                out.append(json.load(f))
        except (OSError, ValueError):
            continue
    out.sort(key=lambda r: (r.get("time", ""), r.get("id", "")))
    return out


def flush(cwd: str, root: Optional[Path] = None) -> int:
    try:
        cfg = config.load(cwd)
        if cfg.get("sensitivity") == "restricted" or not cfg.get("sink"):
            return 0
        sinks = json.loads(os.environ.get("CLAUDE_PLUGIN_OPTION_SINKS") or "{}")
        argv = sinks.get(cfg["sink"])
        if not argv or not isinstance(argv, list):
            return 0
        odir = (Path(root) if root is not None else records_dir(cwd)) / "outbox"
        if not odir.is_dir():
            return 0
        sent_dir = odir / "sent"
        count = 0
        for p in sorted(odir.glob("*.json")):
            try:
                with open(str(p)) as f:
                    data = f.read()
                res = subprocess.run(argv, input=data, text=True,
                                     capture_output=True, timeout=30)
                if res.returncode != 0:
                    continue
                sent_dir.mkdir(exist_ok=True)
                os.rename(str(p), str(sent_dir / p.name))
                count += 1
            except Exception:
                continue
        return count
    except Exception:
        return 0
