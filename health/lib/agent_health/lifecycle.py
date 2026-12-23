"""What happened to the plugin since the weekly copy was made: the same, a newer version, or gone.

Claude Code has no event for a plugin update or removal, so the weekly job asks `claude plugin list --json`.
A list that cannot be read is "unknown", never "gone". `enabled` is not used: it depends on the folder the
command runs from.
"""
from __future__ import annotations

import os
import shlex
from collections import namedtuple
from typing import Optional

from . import settings
from .system import SysError

State = namedtuple("State", "name version path why")  # name: same, newer, gone, unknown


def find_id(rows: list, folder) -> Optional[str]:
    """The id of the plugin installed at `folder`, or None when it runs from anywhere else (a checkout)."""
    want = os.path.realpath(str(folder))
    for r in rows:
        if r.get("installPath") and os.path.realpath(str(r["installPath"])) == want:
            return r["id"]
    return None


def state(machine, cfg: dict, have: str) -> State:
    from .setup import version_key
    pid = cfg.get("plugin_id")
    if not pid:
        return State("unknown", None, None, "setup was not run from an installed plugin")
    try:
        every = machine.plugins()
    except SysError as e:
        return State("unknown", None, None, str(e))
    rows = [r for r in every if r["id"] == pid]
    if not rows:
        moved = [r["id"] for r in every if r["id"].split("@")[0] == pid.split("@")[0]]
        if moved:
            return State("unknown", None, None, "it is now installed as %s; say \"update health\"" % moved[0])
        return State("gone", None, None, "")
    new = max(rows, key=lambda r: version_key(r.get("version")))
    if version_key(new.get("version")) > version_key(have):
        return State("newer", str(new.get("version")), str(new.get("installPath") or ""), "")
    return State("same", None, None, "")


def note(s: State) -> str:
    """The addition to the notification. No path or name goes in."""
    return {"newer": 'Update ready: say "update health".',
            "gone": "Plugin removed, weekly job still on."}.get(s.name, "")


def lines(s: State, have: str) -> str:
    """The addition to the report, or an empty string."""
    if s.name == "newer":
        cmd = "python3 %s setup --update" % shlex.quote(os.path.join(s.path, "scripts", "health"))
        return "Update  this weekly job runs health %s; %s is installed. Say \"update health\", or run:\n  %s" % (
            have, s.version, cmd)
    if s.name == "gone":
        return "Plugin removed  the weekly job still runs from its own copy. To stop it:\n  %s setup --remove" % (
            shlex.quote(str(settings.home() / "health")))
    if s.name == "unknown":
        return "Could not check the plugin's version: %s" % s.why
    return ""
