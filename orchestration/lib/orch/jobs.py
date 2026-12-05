"""Job folders: create, find, read sections, hash the covered parts.

A job is a folder docs/jobs/<YYYY-MM-DD>-<slug>/ in the repo, holding one markdown file
per phase: intake.md, design.md, plan.md, verify.md, closeout.md (plus briefs/ written
by the brief command). Every file is split into sections by lines that start with
"## " (level 2). The heading text is the section name and must match exactly.

Sections per file
  intake.md   Size, His words, Intent, Approaches, His answers
  design.md   Why, Goals, Non-goals, Anti-goals, Constraints, Approach, Decisions,
              Research, Left to the builder
  plan.md     Goal and done, Decisions, Tasks, Checkpoints, Proof, Run rules,
              Open questions, Approval, Progress, Deferred
  verify.md   Results, Rounds, Not checked, Verified-by
  closeout.md Built, Left, Not checked, Corrections

Line formats the checks read (one per line, markdown bullets "- " are optional)
  intake Size       one word: small, medium or large (extra words after it are fine).
  intake Approaches a line "Pick: <approach>" records his pick.
  design Research   every bullet starts with a tag and carries a source:
                    "- FOUND: claim (source: path:line, 2026-01-01)". Tags are FOUND,
                    INFERRED (source names what it rests on) and SELF.
  plan Goal and done  criteria "AC-1: <testable sentence>", one per line.
  plan Tasks        one "### T-1: title" heading per task, then bullets:
                      - Create: `path` [`path` ...]      (path need not exist)
                      - Modify: `path:10-20`             (path must exist; line range optional)
                      - Test: `path`                     (counts as owned, need not exist)
                      - Read first: `path`               (path must exist)
                      - Proof: `command that proves the task`
                      - Waits on: T-n because ...        (or "- Parallel: yes")
                    The files a task owns are its Create, Modify and Test paths.
  plan Checkpoints  one "### C-1: title" heading per checkpoint, then bullets:
                      - Tasks: T-1, T-2                  (no two share an owned file)
                      - Check: `command run after the checkpoint`
  plan Proof        one line per criterion, linking it by id:
                      - AC-1: `command` ; mutation: the one-line change that should make it fail
                    The mutation part is required when intake Size is medium or large.
  plan Run rules    a numeric budget line "- Budget: 40 tool calls in total" and at least
                    one stop line "- Stop: two red checks in a row".
  plan Open questions  "Q-1: question | blocks-build: yes|no | status: open|answered",
                    or the word none.
  plan Approval     empty until his yes is recorded by the approval hook.
  plan Progress     line 1 "plan: <id>", then one line per checkpoint.
  verify Results    one line per criterion: "- AC-1: pass|fail|inconclusive | proof".
  closeout          each section holds text or the word none.

Covered parts (what his yes covers): intake "His words", plan "Goal and done",
"Decisions", "Run rules". Editing Tasks, Progress or Deferred never changes the hash.
"""
import hashlib
import json
import re
from datetime import date
from pathlib import Path
from typing import Dict, List, Optional

from orch import config

INTAKE_SECTIONS = ["Size", "His words", "Intent", "Approaches", "His answers"]
COVERED = [("His words", "intake.md"), ("Goal and done", "plan.md"),
           ("Decisions", "plan.md"), ("Run rules", "plan.md")]
_WORDS_START = "## His words\n\n"
_WORDS_END = "\n\n## Intent\n"


def _jobs_dir(cwd: str) -> Path:
    return Path(cwd) / "docs" / "jobs"


def new_job(cwd: str, slug: str, words: str) -> Path:
    """Create docs/jobs/<date>-<slug>/intake.md with his words byte for byte."""
    job = _jobs_dir(cwd) / ("%s-%s" % (date.today().isoformat(), slug))
    job.mkdir(parents=True, exist_ok=False)
    config.load(cwd, write=True)
    text = ("# Intake\n\n## Size\n\nTBD\n\n" + _WORDS_START + words + _WORDS_END
            + "\nTBD\n\n## Approaches\n\nTBD\n\n## His answers\n\nTBD\n")
    with open(str(job / "intake.md"), "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    return job


def words(job: Path) -> str:
    """His words exactly as saved (no strip)."""
    text = (Path(job) / "intake.md").read_bytes().decode("utf-8")
    start = text.index(_WORDS_START) + len(_WORDS_START)
    end = text.rindex(_WORDS_END)
    return text[start:end]


def list_jobs(cwd: str) -> List[Path]:
    d = _jobs_dir(cwd)
    if not d.is_dir():
        return []
    return sorted(p for p in d.iterdir() if p.is_dir())


def find_job(cwd: str, job_id: str) -> Path:
    """Exact folder name, else the one job whose name ends with -<job_id> or starts with it."""
    all_jobs = list_jobs(cwd)
    for p in all_jobs:
        if p.name == job_id:
            return p
    hits = [p for p in all_jobs if p.name.endswith("-" + job_id) or p.name.startswith(job_id)]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise FileNotFoundError("job id %r is ambiguous: %s" % (job_id, [h.name for h in hits]))
    raise FileNotFoundError("no job %r under %s" % (job_id, _jobs_dir(cwd)))


def sections(md: Path) -> Dict[str, str]:
    """Section name -> body text (stripped), in file order."""
    out = {}  # type: Dict[str, str]
    name = None  # type: Optional[str]
    buf = []  # type: List[str]
    for line in Path(md).read_text(encoding="utf-8").split("\n"):
        if line.startswith("## "):
            if name is not None:
                out[name] = "\n".join(buf).strip()
            name = line[3:].strip()
            buf = []
        elif name is not None:
            buf.append(line)
    if name is not None:
        out[name] = "\n".join(buf).strip()
    return out


def latest_phase(job: Path) -> str:
    job = Path(job)
    if (job / "closeout.md").exists():
        return "closeout"
    if (job / "verify.md").exists():
        return "build"
    plan = job / "plan.md"
    if plan.exists():
        return "build" if sections(plan).get("Approval", "") else "plan"
    if (job / "design.md").exists():
        return "design"
    return "intake"


def append_progress(job: Path, line: str) -> None:
    """Add one line at the end of the Progress section; no other byte changes."""
    plan = Path(job) / "plan.md"
    lines = plan.read_text(encoding="utf-8").split("\n")
    start = None  # type: Optional[int]
    for i, ln in enumerate(lines):
        if ln.startswith("## "):
            if start is not None:
                end = i
                break
            if ln[3:].strip() == "Progress":
                start = i
    else:
        end = len(lines)
    if start is None:
        raise ValueError("plan.md has no Progress section")
    last = end
    while last > start + 1 and lines[last - 1].strip() == "":
        last -= 1
    lines[last:last] = [line] if last > start + 1 else ["", line]
    plan.write_text("\n".join(lines), encoding="utf-8")


def _norm(text: str) -> str:
    return " ".join(text.split())


def covered_parts(job: Path) -> Dict[str, str]:
    """sha256 of each covered section, whitespace-normalised (missing section = empty)."""
    job = Path(job)
    cache = {}  # type: Dict[str, Dict[str, str]]
    out = {}  # type: Dict[str, str]
    for name, fname in COVERED:
        if fname not in cache:
            f = job / fname
            cache[fname] = sections(f) if f.exists() else {}
        body = cache[fname].get(name, "")
        out[name] = hashlib.sha256(_norm(body).encode("utf-8")).hexdigest()
    return out


def covered_hash(job: Path) -> str:
    parts = covered_parts(job)
    blob = json.dumps(parts, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def changed_covered_sections(job: Path, approved_hash_parts: dict) -> List[str]:
    """Names of covered sections whose hash differs from the approved parts."""
    now = covered_parts(job)
    return [name for name, _ in COVERED if now[name] != approved_hash_parts.get(name)]
