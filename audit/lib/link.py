"""Link usage rows to receipts and verdicts. Numbers and ids only, never log text."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .rows import UsageRow

KINDS = ("build", "review", "research", "verify", "design", "plan")
OUTCOMES = ("accept", "fix", "reject")

_FORMS = {
    "build": r"build(?:s|er|ers|ing)?",
    "review": r"review(?:s|ed|er|ers|ing)?",
    "research": r"(?:research(?:es|ed|er|ers|ing)?|scout(?:s|ed|ing)?|explore(?:s|d|r|rs)?|exploring)",
    "verify": r"verif(?:y|ies|ied|ier|iers|ying)",
    "design": r"(?:design(?:s|ed|er|ers|ing)?|brainstorm(?:s|ed|ing)?)",
    "plan": r"plan(?:s|ned|ner|ners|ning)?",
}
_PATTERNS = {k: re.compile(r"\b" + v + r"\b", re.IGNORECASE) for k, v in _FORMS.items()}
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _load(folder: Path) -> list:
    """Every readable record dict in folder; missing folder or bad file is skipped."""
    out = []
    try:
        files = sorted(folder.glob("*.json"))
    except OSError:
        return out
    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and isinstance(rec.get("body"), dict):
            out.append(rec)
    return out


def _time(rec: dict) -> datetime:
    try:
        t = datetime.fromisoformat(str(rec.get("time", "")).replace("Z", "+00:00"))
    except ValueError:
        return _EPOCH
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _kind_from_text(text: str | None) -> str | None:
    if not text:
        return None
    best = None
    for kind, pat in _PATTERNS.items():
        m = pat.search(text)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), kind)
    return best[1] if best else None


def _fallback_kind(r: UsageRow) -> str:
    """Kind stays inside KINDS plus chat and other; raw skill and agent names belong to --by skill and --by agent.

    Order: a task word in the description, then in the agent type, then in a skill name (in order invoked);
    else chat for a main session and other for a subagent.
    """
    for text in [r.description, r.agent_type] + list(r.skills or []):
        kind = _kind_from_text(text)
        if kind:
            return kind
    return "chat" if r.agent_id is None else "other"


def _outcome(body: dict) -> str | None:
    """Orchestration writes the outcome as body.verdict; body.outcome is accepted too."""
    for key in ("verdict", "outcome"):
        val = body.get(key)
        if isinstance(val, str) and val.lower() in OUTCOMES:
            return val.lower()
    return None


def _latest_verdicts(verdicts: list) -> dict:
    """receipt id -> latest verdict record (by header time) carrying a valid outcome."""
    latest: dict = {}
    for v in verdicts:
        if _outcome(v["body"]) is None:
            continue
        targets = {v["body"].get("receipt_id")}
        if isinstance(v.get("links"), list):
            targets.update(v["links"])
        for rid in targets:
            if isinstance(rid, str) and (rid not in latest or _time(v) >= _time(latest[rid])):
                latest[rid] = v
    return latest


def link_rows(rows: list[UsageRow], records_root: Path) -> list[UsageRow]:
    root = Path(records_root)
    receipts = {}  # (session_id, agent_id) -> receipt record, latest by time
    for rec in _load(root / "receipt"):
        key = (rec.get("session_id"), rec["body"].get("agent_id"))
        if key not in receipts or _time(rec) >= _time(receipts[key]):
            receipts[key] = rec
    verdicts = _latest_verdicts(_load(root / "verdict"))
    for r in rows:
        rec = receipts.get((r.session_id, r.agent_id))
        kind = None
        if rec is not None:
            r.receipt_id = rec.get("id")
            kind = rec["body"].get("kind")
            v = verdicts.get(r.receipt_id)
            if v is not None:
                r.outcome = _outcome(v["body"])
                r.verdict_id = v.get("id")
        r.kind = kind if kind in KINDS else _fallback_kind(r)
    return rows
