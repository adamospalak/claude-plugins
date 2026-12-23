"""No pick, no cleanup.

`ask` builds the AskUserQuestion input for a saved report and keeps it as `<home>/asks/<session id>.json`.
The PostToolUse hook calls `record` with the answer. The ask file is not trusted: only its report id is read. `record`
rebuilds the questions from that saved report with the same code `ask` uses and writes
`<home>/picks/<session id>.json` (report id, the report file's sha256, groups, time) only when the tool input holds
exactly those questions. Answers come only from the tool response, never from the tool input the agent wrote.
`validate` is what `health clean` checks: a pick from this session, for this report, whose file still has the hash
it had when the answer came, no older than MINUTES (a constant, not a setting), holding every group asked for.
The PreToolUse hook calls `names_picks` and refuses any Bash, Write or Edit call that names the picks folder.

Labels never hold a comma: the answer joins several labels with comma space, so the answer is split on that.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from . import report as _report
from . import settings
from .model import GROUPS

QUESTIONS = (
    ("Which should I stop?", "Stop", ("sessions", "orphans")),
    ("Which should I archive?", "Archive", ("worktrees", "branches", "logs")),
)
NONE = "None"
MINUTES = 30  # a constant on purpose: a setting is a file the agent can write
GUARDED_TOOLS = ("Bash", "Write", "Edit", "MultiEdit", "NotebookEdit")
_ID = re.compile(r"^[A-Za-z0-9_.-]+$")
_VERB = {"sessions": "Stop", "orphans": "Stop", "worktrees": "Archive", "branches": "Archive", "logs": "Archive"}


class NoPick(Exception):
    """No valid pick for this cleanup."""


class NothingToAsk(Exception):
    """The report offers nothing to clean up."""


def _check_id(value) -> str:
    if not isinstance(value, str) or not _ID.match(value) or value in (".", ".."):
        raise ValueError("bad id %r" % (value,))
    return value


def asks_dir() -> Path:
    return settings.home() / "asks"


def picks_dir() -> Path:
    return settings.home() / "picks"


def _write_json(folder: Path, name: str, data: dict) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(folder), prefix=".tmp-")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    dest = folder / (name + ".json")
    os.replace(tmp, str(dest))
    return dest


def _read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def report_path(report_id: str) -> Path:
    return _report._dir() / (_check_id(report_id) + ".json")


def report_sha(report_id: str) -> Optional[str]:
    """The sha256 of the saved report file, or None when it cannot be read."""
    try:
        return hashlib.sha256(report_path(report_id).read_bytes()).hexdigest()
    except (OSError, ValueError):
        return None


def build(r):
    """(questions, labels) for report `r`: what `ask` shows and what `record` checks the answer against."""
    counts = {}
    for f in r.findings:
        if f.kind == "offer" and f.check in GROUPS:
            counts[f.check] = counts.get(f.check, 0) + 1
    questions, labels = [], {}
    for text, header, groups in QUESTIONS:
        opts, by_label = [], {}
        for g in groups:
            n = counts.get(g, 0)
            if not n:
                continue
            label = "%s (%d)" % (GROUPS[g], n)
            if "," in label:
                raise ValueError("a label may not hold a comma: %r" % label)
            by_label[label] = g
            opts.append({"label": label, "description": "%s %d: %s" % (_VERB[g], n, GROUPS[g].lower())})
        if not opts:
            continue
        opts.append({"label": NONE, "description": "%s nothing" % header})
        questions.append({"question": text, "header": header, "options": opts, "multiSelect": True})
        labels[text] = by_label
    if not questions:
        raise NothingToAsk("the report offers nothing to clean up")
    return questions, labels


def ask(r, session: str, now: datetime) -> dict:
    """The AskUserQuestion input for report `r`; saved for `session`. Raises NothingToAsk, ValueError."""
    _check_id(session)
    questions, labels = build(r)
    _write_json(asks_dir(), session, {"session": session, "report": r.id, "at": now.isoformat(),
                                      "questions": questions, "labels": labels})
    return {"questions": questions}


def record(event: dict, now: Optional[datetime] = None) -> Optional[Path]:
    """Write the pick for a PostToolUse event answering this session's ask. Returns the pick path, or None."""
    if not isinstance(event, dict) or event.get("tool_name") != "AskUserQuestion":
        return None
    if event.get("hook_event_name", "PostToolUse") != "PostToolUse":
        return None
    session = event.get("session_id")
    try:
        _check_id(session)
    except ValueError:
        return None
    asked = _read_json(asks_dir() / (session + ".json"))
    if not asked or asked.get("session") != session:
        return None
    report_id = asked.get("report")  # the only thing read from the ask file
    try:
        raw = report_path(report_id).read_bytes()
        r = _report._from_dict(json.loads(raw.decode("utf-8")))
        questions, labels = build(r)
    except (OSError, ValueError, KeyError, TypeError, NothingToAsk):
        return None
    if r.id != report_id:
        return None
    ti = event.get("tool_input") if isinstance(event.get("tool_input"), dict) else {}
    tr = event.get("tool_response") if isinstance(event.get("tool_response"), dict) else {}
    if ti.get("questions") != questions: return None  # guard: exactly the questions ask builds from the report
    answers = tr.get("answers")  # guard: only the tool response holds what the user chose
    if not isinstance(answers, dict):
        return None
    groups = []
    for text, by_label in labels.items():
        answer = answers.get(text)
        if not isinstance(answer, str):
            continue
        parts = [p.strip() for p in answer.split(", ")]
        if NONE in parts:
            continue  # None picks nothing in that question
        for p in parts:
            g = by_label.get(p)  # a typed answer that is not a label picks nothing
            if g and g not in groups:
                groups.append(g)
    return write_pick(session, report_id, groups, now or datetime.now(timezone.utc),
                      sha=hashlib.sha256(raw).hexdigest())


def write_pick(session: str, report_id: str, groups: list, at: datetime, sha: Optional[str] = None) -> Path:
    """`sha` is the report file's sha256 when the answer came; by default the file's hash now."""
    _check_id(session)
    _check_id(report_id)
    sha = sha or report_sha(report_id)
    if not sha:
        raise ValueError("no saved report %s to bind the pick to" % report_id)
    return _write_json(picks_dir(), session, {"session": session, "report": report_id, "groups": list(groups),
                                              "report_sha256": sha, "at": at.isoformat()})


def load(session: str) -> Optional[dict]:
    try:
        _check_id(session)
    except ValueError:
        return None
    return _read_json(picks_dir() / (session + ".json"))


def validate(session: Optional[str], report_id: str, groups: list, now: datetime, minutes: int = MINUTES) -> dict:
    """The pick that allows cleaning `groups` of `report_id` in `session`, or NoPick saying why not."""
    if not session:
        raise NoPick("no session id (CLAUDE_CODE_SESSION_ID is unset); a headless run cannot clean")
    p = load(session)
    if not p:
        raise NoPick("no pick recorded in this session; ask first")
    if p.get("session") != session:
        raise NoPick("the pick belongs to another session")
    if p.get("report") != report_id:
        raise NoPick("the pick is for report %s, not %s" % (p.get("report"), report_id))
    sha = report_sha(report_id)
    if not sha or p.get("report_sha256") != sha: raise NoPick("the saved report changed since the pick; ask again")  # guard: report hash
    try:
        at = datetime.fromisoformat(p.get("at"))
        if at.tzinfo is None:
            raise ValueError("no time zone")
    except (TypeError, ValueError):
        raise NoPick("the pick has no readable time")
    age = now - at
    if age > timedelta(minutes=minutes):
        raise NoPick("the pick is older than %d minutes; ask again" % minutes)
    if age < timedelta(seconds=-60):
        raise NoPick("the pick is dated in the future")
    picked = p.get("groups") if isinstance(p.get("groups"), list) else []
    missing = [g for g in groups if g not in picked]
    if missing:
        raise NoPick("not picked: %s" % ", ".join(missing))
    return p


def unknown_except(r, groups: list, except_keys: list) -> list:
    """The --except keys that match no offer in the picked groups of the shown report."""
    offered = {f.key for f in r.findings if f.kind == "offer" and f.check in groups}
    return [k for k in except_keys if k not in offered]


def select(r, groups: list, except_keys: list) -> list:
    """The findings to clean: offers in the shown report, in the picked groups, minus `except_keys`."""
    return [f for f in r.findings if f.kind == "offer" and f.check in groups and f.key not in except_keys]


def _strings(value) -> list:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


def names_picks(tool_name, tool_input, folder: Optional[Path] = None) -> bool:
    """True when a Bash, Write or Edit call names the picks folder."""
    if tool_name not in GUARDED_TOOLS:
        return False
    folder = Path(folder) if folder else picks_dir()
    forms = {str(folder), os.path.realpath(str(folder))}
    try:
        rel = Path(os.path.realpath(str(folder))).relative_to(os.path.realpath(str(Path.home())))
        forms.update("%s/%s" % (h, rel.as_posix()) for h in ("~", "$HOME", "${HOME}"))
    except ValueError:
        pass
    texts = _strings(tool_input)
    for t in texts:
        if any(form in t for form in forms):
            return True
        if re.search(r"agent-health[\\/]+picks|AGENT_HEALTH_HOME\}?[\"']?[\\/]+picks", t):
            return True
    if isinstance(tool_input, dict):
        for key in ("file_path", "notebook_path"):
            p = tool_input.get(key)
            if isinstance(p, str) and p:
                real = os.path.realpath(os.path.expanduser(p))
                if real.startswith(os.path.realpath(str(folder)) + os.sep):
                    return True
    return False
