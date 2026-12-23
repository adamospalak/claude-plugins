"""The weekly run: check, save, records, /doctor if on, send, notify. Runs from the copy in health's home."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from typing import Callable, Optional

from . import lifecycle, report, settings, store

FAIL_LINE = "health: the weekly check failed."
DOCTOR_TIMEOUT_S = 300
OSASCRIPT = "/usr/bin/osascript"
# The text is never put inside the script: AppleScript reads it from argv.
_SCRIPT = ("on run argv", 'display notification (item 1 of argv) with title "health"', "end run")


def _default_runner(argv: list, timeout: Optional[int] = None, cwd: Optional[str] = None):
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                       timeout=timeout, cwd=cwd)
    return r.returncode, r.stdout, r.stderr


def _runner(runner):
    return runner if runner is not None else _default_runner


def notify(text: str, cfg: dict, runner: Optional[Callable] = None) -> None:
    """Show the line on this Mac and hand it to notify_command as one argument. Failures are quiet here:
    the saved report and the log still carry the result."""
    run = _runner(runner)
    argv = [OSASCRIPT]
    for part in _SCRIPT:
        argv += ["-e", part]
    argv.append(text)
    try:
        run(argv, 30, None)
    except (OSError, subprocess.SubprocessError):
        pass
    extra = cfg.get("notify_command")
    if isinstance(extra, list) and extra and all(isinstance(a, str) and a for a in extra):
        try:
            run(list(extra) + [text], 60, None)
        except (OSError, subprocess.SubprocessError):
            pass


def _claude(cfg: dict) -> Optional[str]:
    """The stored absolute path if it is still there, else claude on PATH. None: could not check."""
    stored = (cfg.get("paths") or {}).get("claude")
    if stored:
        return stored if os.path.isfile(stored) and os.access(stored, os.X_OK) else None
    return shutil.which("claude")


def doctor(cfg: dict, runner: Optional[Callable] = None) -> str:
    """Advice text for the report. Never turned into findings."""
    exe = _claude(cfg)
    if exe is None:
        return "/doctor: could not check (claude was not found where setup stored it, or on PATH)"
    watch = cfg.get("watch") or []
    cwd = watch[0] if watch and os.path.isdir(watch[0]) else None
    argv = [exe, "-p", "/doctor", "--permission-mode", "plan", "--model", "haiku",
            "--max-budget-usd", "1", "--output-format", "json"]
    try:
        rc, out, _err = _runner(runner)(argv, DOCTOR_TIMEOUT_S, cwd)
    except subprocess.TimeoutExpired:
        return "/doctor: could not run (it passed %d s)" % DOCTOR_TIMEOUT_S
    except (OSError, subprocess.SubprocessError) as e:
        return "/doctor: could not run (%s)" % type(e).__name__
    if rc != 0:
        return "/doctor: could not run (exit %d)" % rc
    try:
        data = json.loads(out)
    except ValueError:
        return "/doctor: could not run (unreadable output)"
    if not isinstance(data, dict) or data.get("is_error"):
        return "/doctor: could not run (it reported an error)"
    return "/doctor (advice only, not findings):\n" + str(data.get("result", "")).strip()


def _write_text(rid: str, body: str) -> str:
    d = settings.home() / "weekly"
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=".weekly-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(body)
    path = str(d / (rid + ".txt"))
    os.replace(tmp, path)
    latest = d / ".latest.new"
    latest.write_text(body, encoding="utf-8")
    os.replace(str(latest), str(d / "latest.txt"))  # a fixed place to open the newest report
    return path


def weeks_waiting(r) -> int:
    """How many weekly runs in a row, this one included, have offered something with no cleanup since.
    Kept in <home>/weekly/history.jsonl, one line per weekly run; the notification says "(waiting N weeks)" from 2."""
    d = settings.home() / "weekly"
    d.mkdir(parents=True, exist_ok=True)
    hist = d / "history.jsonl"
    rows = []
    if hist.exists():
        for ln in hist.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(ln))
            except ValueError:
                continue
    cleaned = [x.get("time", "") for x in store.records_all() if (x.get("body") or {}).get("state") == "cleaned"]
    last_clean = max(cleaned) if cleaned else ""
    offers = len(report._offers(r))
    n = 0
    if offers:
        n = 1
        for row in reversed(rows):
            if row.get("offers", 0) > 0 and row.get("at", "") > last_clean:
                n += 1
            else:
                break
    with open(str(hist), "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": r.id, "at": r.at, "offers": offers}) + "\n")
    return n


BUSY_LINE = "health: a cleanup was running, so this week's check stopped. It runs again next week."


def run(sys, cfg: dict, runner: Optional[Callable] = None) -> int:
    """One weekly run, under the same lock as a cleanup: it waits up to 60 s for one to finish, then says so
    and stops. Returns the check's exit code; 3 when the run itself failed or could not start."""
    try:
        with settings.lock(cfg.get("lock_wait_s", 60)):
            return _run(sys, cfg, runner)
    except settings.Busy:
        print("health weekly: %s" % BUSY_LINE)
        notify(BUSY_LINE, cfg, runner)
        return 3


def _run(sys, cfg: dict, runner: Optional[Callable] = None) -> int:
    from . import setup  # setup imports this module
    try:
        r = report.run_all(sys, cfg)
        report.save(r)
        store.sync(r, cfg)
        body = report.text(r, title="weekly check")
        have = setup.plugin_version()
        plugin = lifecycle.state(sys, cfg, have)
        if lifecycle.lines(plugin, have):
            body += "\n" + lifecycle.lines(plugin, have) + "\n"
        if cfg.get("doctor"):
            body += "\n" + doctor(cfg, runner) + "\n"
        _write_text(r.id, body)
        print(body, end="")
        store.send(cfg)
        msg = " ".join(x for x in (report.line(r, weeks_waiting(r)), lifecycle.note(plugin)) if x)
    except Exception as e:  # any crash still sends a notification
        print("health weekly: failed: %s: %s" % (type(e).__name__, e))
        notify(FAIL_LINE, cfg, runner)
        return 3
    notify(msg, cfg, runner)
    return report.exit_code(r)
