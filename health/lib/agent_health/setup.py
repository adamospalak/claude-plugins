"""Setup of the weekly run: plan it, install it, update it, remove it. Nothing is deleted."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional
from xml.parsers.expat import ExpatError

from . import lifecycle, settings, weekly
from .system import Sys, SysError

LABEL = "local.agent-health.weekly"
PYTHON = "/usr/bin/python3"
LAUNCHCTL = "/bin/launchctl"
PLUGIN = Path(__file__).resolve().parents[2]
COPY = (".claude-plugin", "lib", "scripts", "vendor", "schemas")
DAYS = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
TRIES, RETRY_S = 3, 1.0  # launchd can refuse a job for a moment after the old one is unloaded
MISSED_DAYS = 8  # one weekly run plus a day
_WHEN = re.compile(r"^\s*([A-Za-z]{3})[A-Za-z]*\s+(\d{1,2}):(\d\d)\s*$")
_ANSWERS = ("watch", "ignore", "archive", "when", "doctor", "notify_command", "send_command", "private_folders",
            "private_words", "hours_session", "hours_orphan", "days_old", "keep_branches")


class SetupError(Exception):
    """Setup could not do what it showed. Nothing after the failed step was done."""


def _default_runner(argv: list, timeout: Optional[int] = None, cwd: Optional[str] = None):
    r = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
                       timeout=timeout, cwd=cwd)
    return r.returncode, r.stdout, r.stderr


def _runner(runner):
    return runner if runner is not None else _default_runner


def plugin_version(folder: Optional[Path] = None) -> str:
    path = (folder or PLUGIN) / ".claude-plugin" / "plugin.json"
    return str(json.loads(path.read_text(encoding="utf-8")).get("version", "0"))


def version_key(v) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", str(v)))


def installed(agents_dir: Optional[str] = None) -> Optional[Path]:
    """The LaunchAgent file when the weekly job is set up for this health folder, else None."""
    path = _agents_dir(agents_dir) / (LABEL + ".plist")
    try:
        job = plistlib.loads(path.read_bytes())
        home = (job.get("EnvironmentVariables") or {}).get("AGENT_HEALTH_HOME")
    except (OSError, ValueError, AttributeError, plistlib.InvalidFileException, ExpatError):
        return None
    return path if home == str(settings.home()) else None


def stale(cfg: dict, agents_dir: Optional[str] = None) -> Optional[str]:
    """A line for `check` when the weekly job's copy is older than this plugin, else None."""
    have = cfg.get("app_version")
    now = plugin_version()
    if not have or version_key(have) >= version_key(now) or installed(agents_dir) is None:
        return None
    return ("The weekly job runs health %s; this plugin is %s. To update it:\n  python3 %s setup --update"
            % (have, now, shlex.quote(str(PLUGIN / "scripts" / "health"))))


def missed(now: datetime, agents_dir: Optional[str] = None) -> Optional[str]:
    """A line for `check` when the weekly job is set up but has not finished a run for over 8 days, else None."""
    plist = installed(agents_dir)
    if plist is None:
        return None
    last = None
    try:
        rows = (settings.home() / "weekly" / "history.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        rows = []
    for ln in rows:
        try:
            at = datetime.fromisoformat(json.loads(ln)["at"])
            if at.tzinfo is not None:
                last = at if last is None or at > last else last
        except (ValueError, KeyError, TypeError):
            continue
    since = datetime.fromtimestamp(plist.stat().st_mtime, timezone.utc)  # the last install or update
    newest = since if last is None or since > last else last
    if (now - newest).total_seconds() <= MISSED_DAYS * 86400:
        return None
    what = ("has never finished a run" if last is None
            else "last finished a run %d days ago" % int((now - last).total_seconds() // 86400))
    return "The weekly job %s. Its log is %s" % (what, settings.home() / "weekly.log")


def calendar(when: str) -> dict:
    m = _WHEN.match(when or "")
    if not m or m.group(1).lower() not in DAYS:
        raise SetupError("when must look like 'Mon 09:00', got %r" % when)
    h, mi = int(m.group(2)), int(m.group(3))
    if h > 23 or mi > 59:
        raise SetupError("when has no such time: %r" % when)
    return {"Weekday": DAYS[m.group(1).lower()], "Hour": h, "Minute": mi}


def _agents_dir(agents_dir: Optional[str]) -> Path:
    return Path(agents_dir) if agents_dir else Path.home() / "Library" / "LaunchAgents"


def _disk(path) -> Optional[int]:
    """The disk that holds `path`, or would hold it once created."""
    p = Path(path)
    while not p.exists() and p != p.parent:
        p = p.parent
    try:
        return os.stat(str(p)).st_dev
    except OSError:
        return None


def _check_answers(s: dict) -> None:
    for k in ("watch", "ignore", "private_folders", "private_words", "keep_branches", "notify_command", "send_command"):
        v = s.get(k)
        if v is not None and not (isinstance(v, list) and all(isinstance(x, str) for x in v)):
            raise SetupError("%s must be a list of texts, got %r" % (k, v))
    for k in ("watch", "ignore", "private_folders"):
        for x in s.get(k) or []:
            if not os.path.isabs(x):
                raise SetupError("%s needs full paths, got %r" % (k, x))


def _expand(v):
    if isinstance(v, str):
        return os.path.expanduser(v)
    return [os.path.expanduser(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v


def _own_copy() -> bool:
    """True when this code is the weekly job's own copy, not the plugin."""
    return os.path.realpath(str(PLUGIN)).startswith(os.path.realpath(str(settings.home() / "app")) + os.sep)


def _plugin_id(machine, saved: Optional[str]) -> Optional[str]:
    try:
        rows = machine.plugins()
    except SysError:
        return saved  # unreadable now; what an earlier setup found still stands
    return lifecycle.find_id(rows, PLUGIN) or (saved if saved in [r["id"] for r in rows] else None)


def plan(answers: dict, machine=None) -> dict:
    """Everything install would do, done by nobody. Writes nothing. Settings that `answers` leaves out keep
    their saved value; null puts one back to its default."""
    s = settings.load()
    fresh = settings.defaults()
    for k in _ANSWERS:
        if k in answers:
            s[k] = fresh[k] if answers[k] is None else answers[k]
    for k in ("watch", "ignore", "archive", "private_folders"):
        s[k] = _expand(s[k])
    _check_answers(s)
    s["claude_dir"] = os.environ.get("CLAUDE_CONFIG_DIR") or None  # launchd would not pass it on
    s["doctor"] = bool(s.get("doctor"))
    paths = {k: v for k, v in (s.get("paths") or {}).items() if os.path.isfile(v)}  # a program that moved is found again
    paths.update(answers.get("paths") or {})
    # launchd gives PATH=/usr/bin:/bin:/usr/sbin:/sbin, so claude and git are stored by absolute path now
    for name in ("claude", "git"):
        if not paths.get(name):
            found = shutil.which(name)
            if found:
                paths[name] = os.path.abspath(found)
    s["paths"] = paths
    s["plugin_id"] = _plugin_id(machine or Sys(paths=paths), s.get("plugin_id"))
    notes = []
    archive = s["archive"]
    if not archive:
        notes.append("no archive folder is set, so worktrees and test logs cannot be cleaned up")
    else:
        if not os.path.isabs(archive):
            raise SetupError("the archive folder must be a full path, got %r" % archive)
        for w in s["watch"] or []:
            if os.path.isdir(w) and _disk(w) != _disk(archive):
                raise SetupError("the archive folder %s is on another disk than %s, so a move would be a copy"
                                 % (archive, w))
    notes += ["the folder to skip %s does not exist" % p for p in s["ignore"] or [] if not os.path.isdir(p)]
    version = plugin_version()
    s["app_version"] = version
    home = settings.home()
    app = home / "app" / version
    job = {
        "Label": LABEL,
        "ProgramArguments": [PYTHON, str(app / "scripts" / "health"), "weekly"],
        "EnvironmentVariables": {"AGENT_HEALTH_HOME": str(home)},
        "StartCalendarInterval": calendar(s["when"]),
        "StandardOutPath": str(home / "weekly.log"),
        "StandardErrorPath": str(home / "weekly.log"),
        "ProcessType": "Background",
    }
    if s["claude_dir"]:
        job["EnvironmentVariables"]["CLAUDE_CONFIG_DIR"] = s["claude_dir"]
    for name in ("claude", "git"):
        if not paths.get(name):
            notes.append("%s was not found; the weekly report will say could not check for what needs it" % name)
    return {"settings": s, "app": str(app), "launcher": str(home / "health"), "label": LABEL, "plist": job, "notes": notes,
            "doctor_cost": "one /doctor run took about 35 s and about $0.23 on Haiku; capped at $1 and 300 s"
            if s["doctor"] else None}


def show(p: dict, agents_dir: Optional[str] = None) -> str:
    dest = _agents_dir(agents_dir) / (p["label"] + ".plist")
    out = ["Settings to write in %s:" % (settings.home() / "settings.json"),
           json.dumps(p["settings"], indent=2, sort_keys=True),
           "", "Copy of the app to: %s" % p["app"],
           "", "Launcher (runs that copy): %s" % p["launcher"]]
    if p["settings"].get("archive"):
        out.append("Create the archive folder: %s%s" % (
            p["settings"]["archive"], " (already there)" if os.path.isdir(p["settings"]["archive"]) else ""))
    out += ["", "LaunchAgent %s:" % dest, plistlib.dumps(p["plist"]).decode("utf-8"),
           "Then: %s bootstrap gui/%d %s" % (LAUNCHCTL, os.getuid(), dest),
           "Then: a test notification; say whether it arrived."]
    if p.get("doctor_cost"):
        out.append("/doctor: " + p["doctor_cost"])
    out += ["Note: " + n for n in p.get("notes") or []]
    return "\n".join(out) + "\n"


def _copy_app(dest: Path) -> None:
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", "tests")
    dest.mkdir(parents=True, exist_ok=True)
    for name in COPY:
        src = PLUGIN / name
        if src.is_dir():
            shutil.copytree(str(src), str(dest / name), ignore=ignore, dirs_exist_ok=True)


def _write_launcher(dest: Path, app: Path, claude_dir: Optional[str]) -> None:
    """A fixed command for the job's own copy: it works from any folder, and after the plugin is gone."""
    text = "#!/bin/sh\nexport AGENT_HEALTH_HOME=%s\n%sexec %s %s \"$@\"\n" % (
        shlex.quote(str(settings.home())),
        "export CLAUDE_CONFIG_DIR=%s\n" % shlex.quote(claude_dir) if claude_dir else "", PYTHON, shlex.quote(str(app / "scripts" / "health")))
    tmp = dest.with_name(".health.new")
    tmp.write_text(text, encoding="utf-8")
    tmp.chmod(0o755)
    os.replace(str(tmp), str(dest))


def _uid() -> int:
    return os.getuid()


def _put(dest: Path, data: bytes) -> None:
    tmp = dest.with_name(".%s.new" % dest.name)
    tmp.write_bytes(data)
    os.replace(str(tmp), str(dest))


def _launchctl(run: Callable, *args: str):
    try:
        return run([LAUNCHCTL] + list(args), 30, None)
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", type(e).__name__


def _load(run: Callable, dest: Path) -> Optional[str]:
    """Swap the loaded job for the one in `dest`. Returns why it failed, or None."""
    _launchctl(run, "bootout", "gui/%d/%s" % (_uid(), LABEL))  # not loaded is fine
    for n in range(TRIES):
        rc, _out, err = _launchctl(run, "bootstrap", "gui/%d" % _uid(), str(dest))
        if rc == 0:
            return None
        if n + 1 < TRIES:
            time.sleep(RETRY_S)
    return "launchctl bootstrap failed: exit %d %s" % (rc, (err or "").strip()[:200])


def install(p: Optional[dict] = None, *, runner: Optional[Callable] = None, agents_dir: Optional[str] = None,
            test_notify: bool = True) -> str:
    """Write the settings, copy the app, write and load the LaunchAgent. Returns the plist path."""
    if _own_copy():
        raise SetupError("this is the weekly job's own copy, so there is nothing newer here to install; run setup "
                         "from the plugin: open Claude and say \"update health\"")
    saved, now = settings.load().get("app_version"), plugin_version()
    if installed(agents_dir) and version_key(saved or "0") > version_key(now):
        raise SetupError("the weekly job runs health %s, newer than this plugin (%s). Restart Claude Code to use the "
                         "newer plugin, then try again" % (saved, now))
    if p is None:
        p = plan({})
    run = _runner(runner)
    if p["settings"].get("archive"):
        Path(p["settings"]["archive"]).mkdir(parents=True, exist_ok=True)
    _copy_app(Path(p["app"]))
    folder = _agents_dir(agents_dir)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / (p["label"] + ".plist")
    before = dest.read_bytes() if dest.exists() else None
    _put(dest, plistlib.dumps(p["plist"]))
    why = _load(run, dest)
    if why:  # settings and launcher are not written yet, so the old job and its settings still match
        if before is None:
            os.replace(str(dest), str(folder / (".%s.failed" % p["label"])))
            raise SetupError("%s; the weekly job is off" % why)
        _put(dest, before)
        if _load(run, dest):
            raise SetupError("%s; the weekly job is off. Try again, or log out and in to load the job you had" % why)
        raise SetupError("%s; the job you had is back on" % why)
    _write_launcher(Path(p["launcher"]), Path(p["app"]), p["settings"].get("claude_dir"))
    settings.save(p["settings"])
    if test_notify:
        weekly.notify("health: test notification from setup.", p["settings"], runner)
    return str(dest)


def update(*, runner: Optional[Callable] = None, agents_dir: Optional[str] = None) -> str:
    """Copy this plugin's version into home and point the job at it. The old copy stays."""
    return install(plan({}), runner=runner, agents_dir=agents_dir, test_notify=False)


def remove(*, runner: Optional[Callable] = None, agents_dir: Optional[str] = None) -> Optional[str]:
    """Unload the job and move its plist into the archive folder. Returns where it went, or None if none."""
    run = _runner(runner)
    cfg = settings.load()
    src = _agents_dir(agents_dir) / (LABEL + ".plist")
    _launchctl(run, "bootout", "gui/%d/%s" % (_uid(), LABEL))
    if not src.exists():
        return None
    own = settings.home() / "archive"  # on the same disk as the job file, unlike an archive on an outside disk
    name = "%s-%s.plist" % (LABEL, datetime.now().strftime("%Y%m%dT%H%M%S"))
    for archive in [Path(cfg["archive"])] * bool(cfg.get("archive")) + [own]:
        try:
            archive.mkdir(parents=True, exist_ok=True)
            os.rename(str(src), str(archive / name))  # same disk only; never copied then removed
            return str(archive / name)
        except OSError as e:
            why = e
    raise SetupError("could not move %s: %s; the job is off now but loads again at the next login" % (src, why))
