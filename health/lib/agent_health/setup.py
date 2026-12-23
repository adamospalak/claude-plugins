"""Setup of the weekly run: plan it, install it, update it, remove it. Nothing is deleted."""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from . import settings, weekly

LABEL = "local.agent-health.weekly"
PYTHON = "/usr/bin/python3"
LAUNCHCTL = "/bin/launchctl"
PLUGIN = Path(__file__).resolve().parents[2]
COPY = (".claude-plugin", "lib", "scripts", "vendor", "schemas")
DAYS = {"sun": 0, "mon": 1, "tue": 2, "wed": 3, "thu": 4, "fri": 5, "sat": 6}
_WHEN = re.compile(r"^\s*([A-Za-z]{3})[A-Za-z]*\s+(\d{1,2}):(\d\d)\s*$")
_ANSWERS = ("watch", "archive", "when", "doctor", "notify_command", "send_command", "private_folders",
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


def _vtuple(v: str) -> tuple:
    return tuple(int(x) if x.isdigit() else 0 for x in re.split(r"[.\-+]", str(v)))


def stale(cfg: dict) -> Optional[str]:
    """A line for `check` when the installed copy is older than this plugin, else None."""
    have = cfg.get("app_version")
    if not have:
        return None
    now = plugin_version()
    if _vtuple(have) >= _vtuple(now):
        return None
    return ("The weekly job runs health %s; this plugin is %s. Run `health setup --update` to update it."
            % (have, now))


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


def plan(answers: dict) -> dict:
    """Everything install would do, done by nobody. Writes nothing."""
    s = settings.defaults()
    for k in _ANSWERS:
        if k in answers:
            s[k] = answers[k]
    s["doctor"] = bool(s.get("doctor"))
    paths = dict(answers.get("paths") or {})
    # launchd gives PATH=/usr/bin:/bin:/usr/sbin:/sbin, so claude and git are stored by absolute path now
    for name in ("claude", "git"):
        if not paths.get(name):
            found = shutil.which(name)
            if found:
                paths[name] = os.path.abspath(found)
    s["paths"] = paths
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
    notes = []
    for name in ("claude", "git"):
        if not paths.get(name):
            notes.append("%s was not found; the weekly report will say could not check for what needs it" % name)
    return {"settings": s, "app": str(app), "label": LABEL, "plist": job, "notes": notes,
            "doctor_cost": "one /doctor run took about 35 s and about $0.23 on Haiku; capped at $1 and 300 s"
            if s["doctor"] else None}


def show(p: dict, agents_dir: Optional[str] = None) -> str:
    dest = _agents_dir(agents_dir) / (p["label"] + ".plist")
    out = ["Settings to write in %s:" % (settings.home() / "settings.json"),
           json.dumps(p["settings"], indent=2, sort_keys=True),
           "", "Copy of the app to: %s" % p["app"],
           "", "LaunchAgent %s:" % dest, plistlib.dumps(p["plist"]).decode("utf-8"),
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


def _uid() -> int:
    return os.getuid()


def install(p: Optional[dict] = None, *, runner: Optional[Callable] = None, agents_dir: Optional[str] = None,
            test_notify: bool = True) -> str:
    """Write the settings, copy the app, write and load the LaunchAgent. Returns the plist path."""
    if p is None:
        p = plan(settings.load())
    run = _runner(runner)
    settings.save(p["settings"])
    _copy_app(Path(p["app"]))
    folder = _agents_dir(agents_dir)
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / (p["label"] + ".plist")
    tmp = folder / (".%s.plist.new" % p["label"])
    tmp.write_bytes(plistlib.dumps(p["plist"]))
    os.replace(str(tmp), str(dest))
    run([LAUNCHCTL, "bootout", "gui/%d/%s" % (_uid(), p["label"])], 30, None)  # not loaded is fine
    rc, _out, err = run([LAUNCHCTL, "bootstrap", "gui/%d" % _uid(), str(dest)], 30, None)
    if rc != 0:
        raise SetupError("launchctl bootstrap failed: exit %d %s" % (rc, (err or "").strip()[:200]))
    if test_notify:
        weekly.notify("health: test notification from setup.", p["settings"], runner)
    return str(dest)


def update(*, runner: Optional[Callable] = None, agents_dir: Optional[str] = None) -> str:
    """Copy this plugin's version into home and point the job at it. The old copy stays."""
    return install(plan(settings.load()), runner=runner, agents_dir=agents_dir, test_notify=False)


def remove(*, runner: Optional[Callable] = None, agents_dir: Optional[str] = None) -> Optional[str]:
    """Unload the job and move its plist into the archive folder. Returns where it went, or None if none."""
    run = _runner(runner)
    cfg = settings.load()
    src = _agents_dir(agents_dir) / (LABEL + ".plist")
    run([LAUNCHCTL, "bootout", "gui/%d/%s" % (_uid(), LABEL)], 30, None)
    if not src.exists():
        return None
    archive = Path(cfg.get("archive") or str(settings.home() / "archive"))
    archive.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%dT%H%M%S")
    dest = archive / ("%s-%s.plist" % (LABEL, stamp))
    try:
        os.rename(str(src), str(dest))  # same disk only; never copied then removed
    except OSError as e:
        raise SetupError("could not move %s to %s: %s; it is still loaded off but in place" % (src, dest, e))
    return str(dest)
