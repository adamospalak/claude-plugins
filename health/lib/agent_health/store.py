"""Health finding records, mutes, privacy and sending (DESIGN section 9).

Records live in `<health home>/records`, never in a watched repo, and are written only through the vendored
`records.write_record` with that folder passed as `root` and the sensitivity passed every time. A record is
never rewritten: a new state (open, cleaned, gone, muted) is a new record linked to the first one for its key.

A finding is `restricted` (never sent) if its repo is marked restricted, its path, folder or command is inside a
keep-private folder, any text in it holds a keep-private word (whole word, any case, also as a path part), or its
folder cannot be read. Everything else is `private`. `write_record` keeps restricted records out of the outbox;
`send` checks each queued record again against the current lists, so a word added later still holds it back.
Sending stays off until both lists are answered, even if the answer is an empty list.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys as _pysys
from pathlib import Path
from typing import Iterable, Optional

from . import settings
from .model import Finding

_VENDOR = str(Path(__file__).resolve().parents[2] / "vendor")
if _VENDOR not in _pysys.path:
    _pysys.path.insert(0, _VENDOR)
from orch import config as _orch_config  # noqa: E402
from orch import records as _records  # noqa: E402

RTYPE = "health_finding"
STATES = ("open", "cleaned", "gone", "muted")
TRACKED = ("offer", "not_offered")
CHECKS = ("sessions", "orphans", "worktrees", "branches", "logs")
SEND_TIMEOUT_S = 60


def root() -> Path:
    return settings.home() / "records"


def _producer() -> str:
    path = Path(__file__).resolve().parents[2] / ".claude-plugin" / "plugin.json"
    try:
        return "health/" + str(json.loads(path.read_text(encoding="utf-8")).get("version", "unknown"))
    except (OSError, ValueError):
        return "health/unknown"


def records_all() -> list:
    r = root()
    return _records.read_records(RTYPE, str(r), root=r)


def history() -> list:
    """Past cleanups, newest first, each with the line that reverses it."""
    out = []
    for rec in records_all():
        b = rec.get("body") or {}
        if b.get("state") == "cleaned":
            out.append({"at": rec.get("time", ""), "check": b.get("check", ""), "key": b.get("key", ""),
                        "what": b.get("what") or b.get("key", ""), "path": b.get("path", ""),
                        "done": b.get("done", ""), "undo": b.get("undo", "")})
    return out[::-1]


def _by_key() -> dict:
    """key -> (first record, last record), in time order."""
    out = {}
    for rec in records_all():
        key = (rec.get("body") or {}).get("key")
        if not key:
            continue
        first = out[key][0] if key in out else rec
        out[key] = (first, rec)
    return out


def muted_keys() -> set:
    return {k for k, (_, last) in _by_key().items() if last["body"].get("state") == "muted"}


# privacy

def _strings(v) -> Iterable[str]:
    if isinstance(v, str):
        yield v
    elif isinstance(v, dict):
        for x in v.values():
            yield from _strings(x)
    elif isinstance(v, (list, tuple)):
        for x in v:
            yield from _strings(x)


def _norm(p: str) -> str:
    p = os.path.expanduser(p)
    return os.path.realpath(p).rstrip("/") or "/"


def _under(path: str, folder: str) -> bool:
    for a, b in ((_norm(path), _norm(folder)), (os.path.expanduser(path).rstrip("/"), os.path.expanduser(folder).rstrip("/"))):
        if b and (a == b or a.startswith(b + "/")):
            return True
    return False


def _word_re(w: str):
    return re.compile(r"(?<![A-Za-z0-9])" + re.escape(w) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def _folder_in_text_re(folder: str):
    return re.compile(re.escape(folder.rstrip("/")) + r"(?![^/\s'\"])")


def _marked(folder: str) -> bool:
    d = folder if os.path.isdir(folder) else os.path.dirname(folder)
    if not d or not os.path.isdir(d):
        return False
    try:
        return _orch_config.load(d).get("sensitivity") == "restricted"
    except Exception:
        return True


def _readable(folder: str) -> bool:
    d = folder if os.path.isdir(folder) or not os.path.isfile(folder) else os.path.dirname(folder)
    try:
        os.listdir(d)
        return True
    except OSError:
        return False


def _hit(texts: list, folders: list, cfg: dict, check_read: bool) -> bool:
    for folder in folders:
        if _marked(folder):
            return True
        if check_read and not _readable(folder):
            return True
    for pf in cfg.get("private_folders") or []:
        if not isinstance(pf, str) or not pf.strip():
            continue
        if any(_under(folder, pf) for folder in folders):
            return True
        pats = [_folder_in_text_re(os.path.expanduser(pf)), _folder_in_text_re(_norm(pf))]
        if any(p.search(t) for p in pats for t in texts):
            return True
    for w in cfg.get("private_words") or []:
        if not isinstance(w, str) or not w.strip():
            continue
        pat = _word_re(w.strip())
        if any(pat.search(t) for t in texts):
            return True
    return False


def _folders(path: str, item: dict) -> list:
    out = [path] + [item.get(k) for k in ("cwd", "path", "repo")]
    return [p for p in out if isinstance(p, str) and p]


def sensitivity(f: Finding, cfg: dict, check_read: bool = True) -> str:
    item = f.item if isinstance(f.item, dict) else {}
    texts = [f.key, f.title, f.why, f.path, f.label] + list(_strings(item))
    if _hit(texts, _folders(f.path, item), cfg, check_read):
        return "restricted"
    return "private"


def _restricted_now(rec: dict, cfg: dict) -> bool:
    """Checks a stored record again against the current lists (folders may have moved, so no read check)."""
    if rec.get("sensitivity") == "restricted":
        return True
    body = rec.get("body") if isinstance(rec.get("body"), dict) else {}
    item = body.get("item") if isinstance(body.get("item"), dict) else {}
    return _hit(list(_strings(body)), _folders(body.get("path") or "", item), cfg, False)


# writing

def _body(f: Finding, state: str) -> dict:
    return {"check": f.check, "key": f.key, "state": state, "what": f.title, "why": f.why, "path": f.path,
            "label": f.label, "size_bytes": f.size_bytes, "age_days": f.age_days,
            "item": dict(f.item) if isinstance(f.item, dict) else {}}


def _write(body: dict, level: str, first: Optional[dict]) -> dict:
    r = root()
    r.mkdir(parents=True, exist_ok=True)
    links = [first["id"]] if first else []
    return _records.write_record(RTYPE, body, cwd=str(r), links=links, producer=_producer(),
                                 sensitivity=level, root=r)


def _next_level(prior: Optional[dict], body: dict, cfg: dict) -> str:
    probe = {"sensitivity": (prior or {}).get("sensitivity"), "body": body}
    return "restricted" if _restricted_now(probe, cfg) else "private"


def sync(report, cfg: Optional[dict] = None) -> int:
    """Write a record only where a key's state changed. Returns how many were written."""
    cfg = settings.load() if cfg is None else cfg
    known = _by_key()
    present = {f.key: f for f in report.findings if f.kind in TRACKED}
    ran = set(CHECKS) - {f.check for f in report.findings if f.kind == "unchecked"}
    n = 0
    for key, f in present.items():
        first, last = known.get(key, (None, None))
        if last is not None and last["body"].get("state") in ("open", "muted"):
            continue
        _write(_body(f, "open"), sensitivity(f, cfg), first)
        n += 1
    for key, (first, last) in known.items():
        b = last.get("body") or {}
        if b.get("state") != "open" or key in present or b.get("check") not in ran:
            continue
        body = dict(b, state="gone")
        body.pop("undo", None)
        body.pop("mute_why", None)
        _write(body, _next_level(last, body, cfg), first)
        n += 1
    return n


def cleaned(result, f: Optional[Finding] = None, cfg: Optional[dict] = None) -> None:
    """Record a finished cleanup with its undo line. Items not done write nothing."""
    if not result.done:
        return
    cfg = settings.load() if cfg is None else cfg
    first, last = _by_key().get(result.key, (None, None))
    if f is not None:
        body = _body(f, "cleaned")
    elif last is not None:
        body = dict(last["body"], state="cleaned")
    else:
        body = {"check": result.key.split(":", 1)[0], "key": result.key, "state": "cleaned"}
    body.pop("mute_why", None)
    body["done"] = result.why
    body["undo"] = result.undo
    _write(body, _next_level(last, body, cfg), first)


def mute(key: str, why: str, cfg: Optional[dict] = None) -> bool:
    """Mute a key with a reason. False if no record or latest report holds that key."""
    if not isinstance(why, str) or not why.strip():
        raise ValueError("a mute needs a reason (--why)")
    cfg = settings.load() if cfg is None else cfg
    first, last = _by_key().get(key, (None, None))
    if last is not None:
        if last["body"].get("state") == "muted":
            return True
        body = dict(last["body"], state="muted", mute_why=why.strip())
        body.pop("undo", None)
        _write(body, _next_level(last, body, cfg), first)
        return True
    from . import report
    try:
        latest = report.latest()
    except (OSError, ValueError, KeyError, TypeError):
        latest = None
    for f in (latest.findings if latest else []):
        if f.key == key:
            body = dict(_body(f, "muted"), mute_why=why.strip())
            level = "restricted" if sensitivity(f, cfg) == "restricted" else _next_level(None, body, cfg)
            _write(body, level, None)
            return True
    return False


# sending

def send_blocked(cfg: dict) -> Optional[str]:
    if cfg.get("private_folders") is None or cfg.get("private_words") is None:
        return ("sending stays off until the keep-private folders and words are answered in setup "
                "(an empty answer counts)")
    argv = cfg.get("send_command")
    if not argv:
        return "no send command is set; nothing leaves this machine"
    if not isinstance(argv, list) or not all(isinstance(a, str) and a for a in argv):
        return "send_command must be a list of arguments; nothing was sent"
    return None


def queued() -> int:
    d = root() / "outbox"
    return len(list(d.glob("*.json"))) if d.is_dir() else 0


def send(cfg: Optional[dict] = None) -> int:
    """Hand each queued record to send_command on stdin; move it to outbox/sent on exit 0. Returns how many."""
    cfg = settings.load() if cfg is None else cfg
    if send_blocked(cfg):
        return 0
    argv = list(cfg["send_command"])
    odir = root() / "outbox"
    if not odir.is_dir():
        return 0
    count = 0
    for p in sorted(odir.glob("*.json")):
        try:
            data = p.read_text(encoding="utf-8")
            rec = json.loads(data)
        except (OSError, ValueError):
            continue
        if _restricted_now(rec, cfg):
            held = odir / "held"
            held.mkdir(exist_ok=True)
            os.rename(str(p), str(held / p.name))
            continue
        try:
            res = subprocess.run(argv, input=data, text=True, capture_output=True, timeout=SEND_TIMEOUT_S)
        except (OSError, subprocess.SubprocessError):
            continue
        if res.returncode != 0:
            continue
        sent = odir / "sent"
        sent.mkdir(exist_ok=True)
        os.rename(str(p), str(sent / p.name))
        count += 1
    return count
