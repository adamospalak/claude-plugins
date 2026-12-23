from __future__ import annotations

import fcntl
import json
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


class Busy(Exception):
    """Another health run holds the lock."""


class SettingsError(Exception):
    """The settings file exists but cannot be read."""


def defaults() -> dict:
    return {
        "watch": [], "ignore": [], "archive": None, "hours_session": 72, "hours_orphan": 24, "days_old": 14,
        "keep_branches": ["main", "master", "develop", "release/*"],
        "private_folders": None, "private_words": None, "send_command": None, "notify_command": None,
        "doctor": False, "when": "Mon 09:00", "paths": {}, "plugin_id": None,
    }


def home() -> Path:
    env = os.environ.get("AGENT_HEALTH_HOME")
    if env:
        return Path(env)
    return Path.home() / ".local" / "share" / "agent-health"


def skip_list(cfg: dict) -> list:
    """The folders the user skips. One folder written as plain text counts as one folder."""
    v = cfg.get("ignore") or []
    return [os.path.expanduser(r) for r in ([v] if isinstance(v, str) else v) if isinstance(r, str) and r.strip()]


def folder_id(path):
    """(disk, file number) of a folder, or None. The same folder has one id however its name is typed."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def ignored(cfg: dict, path) -> bool:
    """True when `path` is a folder the user skips, or inside one."""
    roots = skip_list(cfg)
    if not roots or not isinstance(path, str) or not path:
        return False
    real = os.path.realpath(path)
    for r in roots:
        r = os.path.realpath(r)
        if real == r or real.startswith(r.rstrip(os.sep) + os.sep):
            return True
    ids = {folder_id(r) for r in roots} - {None}
    while ids:
        if folder_id(real) in ids:
            return True
        if real == os.path.dirname(real):
            break
        real = os.path.dirname(real)
    return False


def _file() -> Path:
    return home() / "settings.json"


def load() -> dict:
    out = defaults()
    path = _file()
    if not path.exists():
        return out
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SettingsError("settings file %s is unreadable: %s" % (path, e))
    if not isinstance(data, dict):
        raise SettingsError("settings file %s is not an object" % path)
    out.update(data)
    return out


def save(d: dict) -> None:
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(h), prefix=".settings-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, sort_keys=True)
        f.write("\n")
    os.replace(tmp, str(_file()))


_HELD = {}  # lock file path -> depth, for this process: a clean run holds it once, its items nest inside


@contextmanager
def lock(wait_s: int = 60):
    """One health run at a time on this Mac. A second run waits up to wait_s, then raises Busy.
    Re-entrant within one process, so `clean` holds it for the whole run and each item's own guard nests."""
    path = str(home() / "lock")
    if _HELD.get(path):
        _HELD[path] += 1
        try:
            yield
        finally:
            _HELD[path] -= 1
        return
    h = home()
    h.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(h / "lock"), os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + wait_s
    try:
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise Busy("another health run holds the lock")
                time.sleep(0.2)
        _HELD[path] = 1
        try:
            yield
        finally:
            _HELD[path] = 0
            fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)
