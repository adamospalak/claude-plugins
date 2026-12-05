"""Phase checks. check(phase, job) returns a list of problems; an empty list is a pass.

The file formats these read are written down in the jobs.py module docstring.
"""
import re
from pathlib import Path
from typing import Dict, List, Optional

from orch import jobs

PHASES = ["intake", "design", "plan", "verify", "closeout"]
SIZES = ["small", "medium", "large"]
SECTIONS = {
    "intake": ["Size", "His words", "Intent", "Approaches", "His answers"],
    "design": ["Why", "Goals", "Non-goals", "Anti-goals", "Constraints", "Approach",
               "Decisions", "Research", "Left to the builder"],
    "plan": ["Goal and done", "Decisions", "Tasks", "Checkpoints", "Proof", "Run rules",
             "Open questions", "Approval", "Progress", "Deferred"],
    "verify": ["Results", "Rounds", "Not checked", "Verified-by"],
    "closeout": ["Built", "Left", "Not checked", "Corrections"],
}
# Sections that may be empty: Approval is empty until his yes (item 10 of the old list is dropped).
MAY_BE_EMPTY = {"plan": ["Approval", "Deferred", "Open questions"], "intake": []}
_PLACEHOLDER = re.compile(r"\b(TBD|TODO)\b|\[NEEDS CLARIFICATION")
_BRACKETS = re.compile(r"<[A-Za-z.][^<>\n]*>")
_CODE = re.compile(r"`[^`\n]*`")
_PATH = re.compile(r"`([^`\n]+)`")
_BULLET = r"^\s*(?:[-*]\s+)?"


def _load(job: Path, phase: str, problems: List[str]) -> Optional[Dict[str, str]]:
    f = job / (phase + ".md")
    if not f.exists():
        problems.append("%s.md is missing" % phase)
        return None
    secs = jobs.sections(f)
    for name in SECTIONS[phase]:
        if name not in secs:
            problems.append("%s.md: section '%s' is missing" % (phase, name))
        elif not secs[name] and name not in MAY_BE_EMPTY.get(phase, []):
            problems.append("%s.md: section '%s' is empty" % (phase, name))
    return secs


def _placeholders(phase: str, secs: Dict[str, str], skip: List[str], problems: List[str]) -> None:
    for name, body in secs.items():
        if name in skip:
            continue
        for ln in body.split("\n"):
            m = _PLACEHOLDER.search(ln)
            if m:
                problems.append("%s.md: placeholder '%s' in '%s'" % (phase, m.group(0), name))
                break
            m = _BRACKETS.search(_CODE.sub("", ln))
            if m:
                problems.append("%s.md: placeholder '%s' in '%s'" % (phase, m.group(0), name))
                break


def _size(job: Path) -> Optional[str]:
    f = job / "intake.md"
    if not f.exists():
        return None
    words_ = jobs.sections(f).get("Size", "").split()
    return words_[0].lower().strip(".,") if words_ else None


def _criteria(secs: Dict[str, str]) -> List[str]:
    return re.findall(r"(?m)" + _BULLET + r"(AC-\d+)\b", secs.get("Goal and done", ""))


def check_intake(job: Path) -> List[str]:
    problems = []  # type: List[str]
    secs = _load(job, "intake", problems)
    if secs is None:
        return problems
    size = (secs.get("Size", "").split() or [""])[0].lower().strip(".,")
    if size not in SIZES:
        problems.append("intake.md: Size must start with one of small, medium, large")
    if not re.search(r"(?m)" + _BULLET + r"Pick:\s*\S", secs.get("Approaches", "")):
        problems.append("intake.md: Approaches has no 'Pick:' line")
    _placeholders("intake", secs, ["His words"], problems)
    return problems


def check_design(job: Path) -> List[str]:
    problems = []  # type: List[str]
    secs = _load(job, "design", problems)
    if secs is None:
        return problems
    _placeholders("design", secs, [], problems)
    claims = [ln for ln in secs.get("Research", "").split("\n") if re.match(r"\s*[-*]\s", ln)]
    if not claims and "Research" in secs and secs["Research"].strip().lower() != "none":
        problems.append("design.md: Research has no tagged claims (or the word none)")
    for ln in claims:
        if not re.match(r"\s*[-*]\s+(FOUND|INFERRED|SELF):\s*\S", ln):
            problems.append("design.md: research claim has no FOUND, INFERRED or SELF tag: %s"
                            % ln.strip()[:60])
        elif not re.search(r"source:\s*\S", ln):
            problems.append("design.md: research claim has no source: %s" % ln.strip()[:60])
    return problems


def _paths(line: str) -> List[str]:
    out = []
    for p in _PATH.findall(line):
        out.append(re.sub(r":\d+(?:-\d+)?$", "", p.strip()))
    return out


def _blocks(text: str, prefix: str) -> Dict[str, List[str]]:
    """'### T-1: title' blocks -> id -> lines."""
    out = {}  # type: Dict[str, List[str]]
    cur = None  # type: Optional[str]
    for ln in text.split("\n"):
        m = re.match(r"###\s+(%s-\d+)\b" % prefix, ln)
        if m:
            cur = m.group(1)
            out[cur] = []
        elif cur is not None:
            out[cur].append(ln)
    return out


def _field(lines: List[str], key: str) -> List[str]:
    return [ln for ln in lines
            if re.match(r"\s*[-*]\s+%s:" % re.escape(key), ln, re.IGNORECASE)]


def check_plan(job: Path, root: Optional[Path] = None) -> List[str]:
    problems = []  # type: List[str]
    secs = _load(job, "plan", problems)
    if secs is None:
        return problems
    root = Path(root) if root else job.parent.parent.parent
    _placeholders("plan", secs, ["Approval", "Progress"], problems)

    # 3: criteria and proof lines
    acs = _criteria(secs)
    if not acs:
        problems.append("plan.md: Goal and done names no criteria (AC-1: ...)")
    size = _size(job)
    need_mutation = size in ("medium", "large")
    proof = secs.get("Proof", "")
    for ac in acs:
        lines = [ln for ln in proof.split("\n") if re.search(r"\b%s\b" % ac, ln)]
        if not any(_PATH.search(ln) for ln in lines):
            problems.append("plan.md: %s has no Proof line with a runnable command" % ac)
        elif need_mutation and not any(re.search(r"mutation:\s*\S", ln) for ln in lines):
            problems.append("plan.md: %s has no mutation line in Proof (size %s)" % (ac, size))

    # 4, 6: tasks own files and a proving command; Modify and Read first paths exist
    tasks = _blocks(secs.get("Tasks", ""), "T")
    if not tasks:
        problems.append("plan.md: Tasks has no '### T-n' headings")
    owned = {}  # type: Dict[str, List[str]]
    for tid, lines in tasks.items():
        own = []  # type: List[str]
        for key in ("Create", "Modify", "Test"):
            for ln in _field(lines, key):
                own.extend(_paths(ln))
                if key == "Modify":
                    for p in _paths(ln):
                        if not (root / p).exists():
                            problems.append("plan.md: %s Modify path does not exist: %s" % (tid, p))
        for ln in _field(lines, "Read first"):
            for p in _paths(ln):
                if not (root / p).exists():
                    problems.append("plan.md: %s Read first path does not exist: %s" % (tid, p))
        if not own:
            problems.append("plan.md: %s owns no file" % tid)
        if not any(_PATH.search(ln) for ln in _field(lines, "Proof")):
            problems.append("plan.md: %s has no proving command" % tid)
        owned[tid] = own

    # 5: no two tasks of one checkpoint own the same file
    cps = _blocks(secs.get("Checkpoints", ""), "C")
    if not cps:
        problems.append("plan.md: Checkpoints has no '### C-n' headings")
    for cid, lines in cps.items():
        tl = _field(lines, "Tasks")
        ids = re.findall(r"T-\d+", " ".join(tl))
        if not ids:
            problems.append("plan.md: %s names no tasks" % cid)
        if not any(_PATH.search(ln) for ln in _field(lines, "Check")):
            problems.append("plan.md: %s has no check command" % cid)
        seen = {}  # type: Dict[str, str]
        for t in ids:
            if t not in tasks:
                problems.append("plan.md: %s names unknown task %s" % (cid, t))
            for p in owned.get(t, []):
                if p in seen and seen[p] != t:
                    problems.append("plan.md: %s and %s in %s both own %s" % (seen[p], t, cid, p))
                seen[p] = t

    # 8: open questions
    oq = secs.get("Open questions", "")
    defined = set()  # type: set
    for ln in oq.split("\n"):
        m = re.match(r"\s*[-*]?\s*(Q-\d+):", ln)
        if m:
            defined.add(m.group(1))
            if re.search(r"blocks-build:\s*yes", ln) and not re.search(r"status:\s*answered", ln):
                problems.append("plan.md: %s blocks the build and is still open" % m.group(1))
    full = "\n".join(secs.values())
    for q in re.findall(r"\[OPEN (Q-\d+)", full):
        if q not in defined:
            problems.append("plan.md: placeholder '[OPEN %s' has no matching question" % q)

    # 9: budget and stop condition
    rr = secs.get("Run rules", "")
    if not re.search(r"(?im)" + _BULLET + r"budget\b[^\n]*\d", rr):
        problems.append("plan.md: Run rules has no numeric budget line (Budget: 40 tool calls)")
    if not re.search(r"(?im)" + _BULLET + r"stop\b[^:\n]*:\s*\S", rr):
        problems.append("plan.md: Run rules has no stop condition line (Stop: ...)")
    return problems


def check_verify(job: Path) -> List[str]:
    problems = []  # type: List[str]
    secs = _load(job, "verify", problems)
    if secs is None:
        return problems
    _placeholders("verify", secs, [], problems)
    plan = job / "plan.md"
    if plan.exists():
        res = secs.get("Results", "")
        for ac in _criteria(jobs.sections(plan)):
            m = re.search(r"(?m)" + _BULLET + re.escape(ac) + r":\s*(pass|fail|inconclusive)\b", res)
            if not m:
                problems.append("verify.md: Results has no pass/fail/inconclusive row for %s" % ac)
    return problems


def check_closeout(job: Path) -> List[str]:
    problems = []  # type: List[str]
    secs = _load(job, "closeout", problems)
    if secs is not None:
        _placeholders("closeout", secs, [], problems)
    return problems


def check(phase: str, job: Path, root: Optional[Path] = None) -> List[str]:
    """Problems for one phase of a job; an empty list means it passes."""
    job = Path(job)
    if phase == "intake":
        return check_intake(job)
    if phase == "design":
        return check_design(job)
    if phase == "plan":
        return check_plan(job, root)
    if phase == "verify":
        return check_verify(job)
    if phase == "closeout":
        return check_closeout(job)
    raise ValueError("unknown phase %r (one of %s)" % (phase, ", ".join(PHASES)))
