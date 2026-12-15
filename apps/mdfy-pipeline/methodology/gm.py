#!/usr/bin/env python3
"""gm — the galaxica-m methodology tool.

  gm.py check [folder]   check a project against the methodology
  gm.py init  <folder>   create a project from the skeleton            (from the methodology repository)
  gm.py sync  <folder>   update the methodology/ copy in a project      (from the methodology repository)
  gm.py snapshot <folder> <record>
                         record every entry of a folder's tree (modes, hashes, link targets, git state)
                         in a new file outside the folder
  gm.py compare <before> <after> [permitted path ...]
                         list what changed between two records of one folder, marking each
                         line allowed or outside the permitted paths; exit 1 when one is outside

Needs only Python 3, no third-party libraries.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
import stat
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Callable
from urllib.parse import unquote

log = logging.getLogger("gm")

HERE = Path(__file__).resolve().parent  # the methodology/ folder that holds this file
HOME = HERE.parent
SKELETON = HOME / "skeleton"  # exists only in the methodology repository
VERSION = (HERE / "VERSION").read_text(encoding="utf-8").strip()

IGNORED = {"__pycache__", ".DS_Store"}
TASK_STATUSES = ("backlog", "active", "done")
TASK_KEYS = ("id", "title", "status", "roadmap", "created", "updated")
TASK_SECTIONS = ("Goal", "Acceptance criteria", "Work log", "Evidence")
SPEC_KEYS = ("id", "title", "roadmap", "status", "created", "updated")
SPEC_STATUSES = ("draft", "ready")
SPEC_SECTIONS = ("What we build", "Acceptance criteria", "Scope of change", "Open questions")
DECISION_KEYS = ("id", "title", "status", "date", "decided_by")
DECISION_STATUSES = ("accepted", "superseded")
DOC_STATUSES = ("draft", "approved")
VISION_SECTIONS = ("Problem", "Audience", "What the product does", "Non-goals", "Signs of success")
ROADMAP_SECTIONS = ("Now", "Next", "Later")
STATE_SECTIONS = ("What works", "What is broken or missing", "In progress", "Next step")
REQUIRED_FILES = (
    "AGENTS.md",
    "OWNER.md",
    "docs/VISION.md",
    "docs/ROADMAP.md",
    "docs/STATE.md",
    "docs/LESSONS.md",
)
REQUIRED_DIRS = ("docs/decisions", "tasks/backlog", "tasks/active", "tasks/done", "methodology")
STATE_MAX_LINES = 80
MAP_FILE = "docs/architecture/MAP.md"
MAP_SECTIONS = ("Parts", "Data", "Boundaries", "Flows")
MAP_MAX_LINES = 120
AGENTS_MAX_LINES = 150
AUDIT_EVERY = 5
SLUG_HINT = "lowercase Latin letters, digits, hyphen"
NEW_COPY = "methodology.sync-new"  # names that belong to sync in every project (DEC-013)
OLD_COPY = "methodology.sync-old"
RECOVERY = (
    "if methodology/ is missing, rename methodology.sync-old to methodology; "
    "then remove what is left of methodology.sync-new and methodology.sync-old and run sync again"
)

OWNER_RE = re.compile(
    r"^## (Q-\d{3}) · (decision|access|acceptance) · (open|answered|closed) · \S.*$", re.M
)
OWNER_ANY_RE = re.compile(r"^## (Q-\S*).*$", re.M)
ROADMAP_RE = re.compile(r"^#{2,4} (R-\d{2})\b", re.M)
ID_RE = re.compile(r"(?<![\w-])(T-\d{3}|DEC-\d{3}|SPEC-\d{3}|Q-\d{3}|R-\d{2})\b")
LINK_RE = re.compile(r"\[[^\]]*\]\(((?:[^()\s]|\([^()\s]*\))+)\)")
FRONT_RE = re.compile(r"\A---[ \t]*\n(.*?\n)?---[ \t]*(?:\n|\Z)", re.S)
FENCE_RE = re.compile(r"^[ \t]*(```|~~~).*?^[ \t]*\1[^\n]*$", re.S | re.M)
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
CHECKBOX_RE = re.compile(r"^\s*[-*] \[( |x|X)\] ", re.M)
VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
CRITERION_RE = re.compile(r"^### (AC-[1-9][0-9]*) · \S.*$")
MALFORMED_CRITERION_RE = re.compile(r"^### AC")
CRITERION_REF_RE = re.compile(r"^\s*[-*] \[[ xX]\] (AC-[1-9][0-9]*)\b", re.M)
BLOCKING_RE = re.compile(r"^\s*(?:[-*]\s+)?\[blocking\]", re.M)
MAP_CODE_RE = re.compile(r"`([^`\n]+)`")
MAP_SEPARATOR_RE = re.compile(r"^:?-+:?$")


# ---------------------------------------------------------------- parsing documents


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def front_matter(text: str) -> tuple[dict[str, str], str]:
    """The `key: value` header between two `---` lines, and the rest of the text."""
    text = text.lstrip("\ufeff")
    match = FRONT_RE.match(text)
    if not match:
        return {}, text
    fields: dict[str, str] = {}
    for line in (match.group(1) or "").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            fields[key.strip()] = value.strip().strip("\"'")
    return fields, text[match.end() :]


def _blank(match: re.Match) -> str:
    return re.sub(r"[^\n]", " ", match.group(0))


def masked(text: str) -> str:
    """The same text at the same length, with code blocks and hint comments blanked out with spaces."""
    return COMMENT_RE.sub(_blank, FENCE_RE.sub(_blank, text))


def prose(text: str) -> str:
    """Text without code blocks, comments and inline code."""
    return INLINE_CODE_RE.sub("", masked(text))


def section(body: str, title: str, hide_code: bool = False) -> str | None:
    """The `## title` section up to the next second-level heading; headings inside code do not count."""
    shadow = masked(body)
    match = re.search(rf"^## {re.escape(title)}[ \t]*$", shadow, re.M)
    if not match:
        return None
    nxt = re.search(r"^## ", shadow[match.end() :], re.M)
    end = match.end() + nxt.start() if nxt else len(body)
    return (shadow if hide_code else body)[match.end() : end]


def parse_date(value: str | None) -> dt.date | None:
    try:
        return dt.date.fromisoformat(value or "")
    except ValueError:
        return None


def version_tuple(value: str) -> tuple[int, ...] | None:
    match = VERSION_RE.fullmatch(value)
    return tuple(int(part) for part in match.groups()) if match else None


def md_files(folder: Path, recursive: bool = True) -> list[Path]:
    if not folder.is_dir():
        return []
    found = folder.rglob("*.md") if recursive else folder.glob("*.md")
    return sorted(p for p in found if p.is_file() and not IGNORED & set(p.parts))


# ---------------------------------------------------------------- report


class Report:
    def __init__(self, root: Path, run: str = ""):
        self.root = root
        self.run = run
        self.errors: list[str] = []
        self.notes: list[str] = []

    def _where(self, path: Path | str | None) -> str:
        if path is None:
            return ""
        if isinstance(path, Path):
            try:
                path = path.relative_to(self.root)
            except ValueError:
                pass
        return f"{path}: "

    def error(self, path: Path | str | None, message: str) -> None:
        self.errors.append(self._where(path) + message)

    def note(self, path: Path | str | None, message: str) -> None:
        self.notes.append(self._where(path) + message)


# ---------------------------------------------------------------- checks


def check_structure(root: Path, rep: Report) -> bool:
    ok = True
    for rel in REQUIRED_FILES:
        if not (root / rel).is_file():
            rep.error(rel, "required file is missing")
            ok = False
    for rel in REQUIRED_DIRS:
        if not (root / rel).is_dir():
            rep.error(rel, "required folder is missing")
            ok = False
    return ok


def tree(folder: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(folder)): p.read_bytes()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and not IGNORED & set(p.parts)
    }


def check_methodology_copy(root: Path, rep: Report) -> None:
    copy = root / "methodology"
    if copy.resolve() == HERE:
        return  # this is the source itself, or the check runs from a project copy: nothing to compare with
    version_file = copy / "VERSION"
    version = read(version_file).strip() if version_file.is_file() else ""
    mine, theirs = version_tuple(VERSION), version_tuple(version)
    if theirs is None:
        rep.error("methodology", f'the copy has no readable version number (VERSION: "{version}")')
    elif mine is not None and theirs > mine:
        rep.error("methodology", f"copy version {version} is newer than the source {VERSION}: the copy was edited by hand")
    elif theirs != mine:
        rep.note("methodology", f"copy is version {version}, current is {VERSION}: run gm.py sync")
    elif tree(copy) != tree(HERE):
        rep.error("methodology", "the copy was changed in the project; edits belong in the methodology repository")


def check_sections(path: Path, body: str, titles: tuple[str, ...], rep: Report) -> None:
    for title in titles:
        if section(body, title) is None:
            rep.error(path, f'section "{title}" is missing')


def check_agents(root: Path, rep: Report) -> None:
    path = root / "AGENTS.md"
    text = read(path)
    if "methodology/README.md" not in text:
        rep.error(path, "no reference to methodology/README.md")
    lines = len(text.splitlines())
    if lines > AGENTS_MAX_LINES:
        rep.note(path, f"{lines} lines, limit {AGENTS_MAX_LINES}")


def parse_owner(root: Path, rep: Report) -> dict[str, str]:
    """Owner requests: id -> status."""
    path = root / "OWNER.md"
    text = masked(read(path))
    good = {m.group(0): m for m in OWNER_RE.finditer(text)}
    entries: dict[str, str] = {}
    for heading in OWNER_ANY_RE.finditer(text):
        match = good.get(heading.group(0))
        if not match:
            rep.error(path, f'request heading is not in the required format: "{heading.group(0).strip()}"')
            continue
        qid, status = match.group(1), match.group(3)
        if qid in entries:
            rep.error(path, f"{qid} appears twice")
        entries[qid] = status
    for qid, status in entries.items():
        if status == "answered":
            rep.note(path, f"{qid}: the owner has answered, the answer is not yet acted on")
    return entries


def parse_roadmap(root: Path, rep: Report) -> set[str]:
    path = root / "docs/ROADMAP.md"
    _, body = front_matter(read(path))
    check_sections(path, body, ROADMAP_SECTIONS, rep)
    items = ROADMAP_RE.findall(masked(body))
    for rid in sorted({r for r in items if items.count(r) > 1}):
        rep.error(path, f"{rid} appears twice")
    return set(items)


def check_approval(root: Path, rel: str, owner: dict[str, str], rep: Report) -> None:
    path = root / rel
    fields, _ = front_matter(read(path))
    status = fields.get("status")
    if status not in DOC_STATUSES:
        rep.error(path, f"status in the header must be one of: {', '.join(DOC_STATUSES)}")
    elif status == "draft":
        rep.note(path, "draft, not approved by the owner")
    elif owner.get(fields.get("approved_in", "")) != "closed":
        rep.error(path, "status: approved requires approved_in pointing to a closed request in OWNER.md")


def named_files(root: Path, folder: str, prefix: str, rep: Report) -> dict[str, Path]:
    """Files named PREFIX-NNN-slug.md in the folder: id -> path."""
    found: dict[str, Path] = {}
    for path in md_files(root / folder, recursive=False):
        name = re.fullmatch(rf"({prefix}-\d{{3}})-[a-z0-9-]+\.md", path.name)
        if not name:
            rep.error(path, f"file name must look like {prefix}-NNN-slug.md ({SLUG_HINT})")
            continue
        if name.group(1) in found:
            rep.error(path, f"{name.group(1)} is already taken by file {found[name.group(1)].relative_to(root)}")
            continue
        found[name.group(1)] = path
    return found


def check_header(path: Path, fields: dict[str, str], keys: tuple[str, ...], fid: str, rep: Report) -> None:
    for key in keys:
        if not fields.get(key):
            rep.error(path, f"header has no field {key}")
    if fields.get("id") and fields["id"] != fid:
        rep.error(path, f"id in the header ({fields['id']}) does not match the file name")


def check_specs(root: Path, roadmap: set[str], rep: Report) -> dict[str, dict]:
    """Specifications: id -> {path, status, criteria}. Adds every finding about their form."""
    files = named_files(root, "docs/specs", "SPEC", rep)
    log.info("[IMP:7][check_specs][READ] run=%s specs=%d", rep.run, len(files))
    specs: dict[str, dict] = {}
    for sid, path in files.items():
        before = len(rep.errors)
        fields, body = front_matter(read(path))
        check_header(path, fields, SPEC_KEYS, sid, rep)
        status = fields.get("status", "")
        if status and status not in SPEC_STATUSES:
            rep.error(path, f"status must be one of: {', '.join(SPEC_STATUSES)}")
        if fields.get("roadmap") and fields["roadmap"] not in roadmap:
            rep.error(path, f"item {fields['roadmap']} is not in docs/ROADMAP.md")
        # criterion headings and the text of each criterion, in the body with code and comments blanked
        lines = masked(body).splitlines()
        order: list[str] = []
        counts: dict[str, int] = {}
        texts: dict[str, list[str]] = {}
        current: str | None = None
        for line in lines:
            line = line.rstrip(" ")
            match = CRITERION_RE.match(line)
            if match:
                number = match.group(1)
                counts[number] = counts.get(number, 0) + 1
                if number not in texts:
                    order.append(number)
                    texts[number] = []
                    current = number
                else:
                    current = None
            elif line.startswith("#"):
                current = None
            elif current is not None:
                texts[current].append(line)
            if not match and MALFORMED_CRITERION_RE.match(line):
                rep.error(path, f'criterion heading is not in the required format: "{line}"')
        for number in order:
            if counts[number] > 1:
                rep.error(path, f"{number} appears twice")
        if status == "ready":
            check_sections(path, body, SPEC_SECTIONS, rep)
            if not order:
                rep.error(path, "a ready specification has no acceptance criteria")
            for number in order:
                text = "\n".join(texts[number])
                if "**Verified by:**" not in text:
                    rep.error(path, f'{number} has no "Verified by"')
                if "**Passes when:**" not in text:
                    rep.error(path, f'{number} has no "Passes when"')
            if BLOCKING_RE.search(section(body, "Open questions", hide_code=True) or ""):
                rep.error(path, "a ready specification has a blocking open question")
        specs[sid] = {"path": path, "status": status, "criteria": order}
        label = status if status in SPEC_STATUSES + DOC_STATUSES else ("invalid" if status else "none")
        log.info(
            "[IMP:9][check_specs][SPEC_CHECKED] run=%s spec=%s status=%s criteria=%d findings=%d",
            rep.run, sid, label, len(order), len(rep.errors) - before,
        )
    return specs


def check_decisions(root: Path, rep: Report) -> set[str]:
    decisions = named_files(root, "docs/decisions", "DEC", rep)
    for did, path in decisions.items():
        fields, _ = front_matter(read(path))
        check_header(path, fields, DECISION_KEYS, did, rep)
        status = fields.get("status")
        if status and status not in DECISION_STATUSES:
            rep.error(path, f"status must be one of: {', '.join(DECISION_STATUSES)}")
        if fields.get("date") and not parse_date(fields["date"]):
            rep.error(path, "date is not a date of the form YYYY-MM-DD")
        if status == "superseded" and fields.get("superseded_by") not in decisions:
            rep.error(path, "status: superseded requires superseded_by pointing to an existing decision")
    return set(decisions)


def check_tasks(
    root: Path, owner: dict[str, str], roadmap: set[str], specs: dict[str, dict], rep: Report
) -> list[dict]:
    tasks: list[dict] = []
    seen: dict[str, Path] = {}
    allowed = {root / "tasks" / status for status in TASK_STATUSES}
    for path in md_files(root / "tasks"):
        if path.parent not in allowed:
            rep.error(path, "task file lies outside tasks/backlog, tasks/active, tasks/done")
    for status in TASK_STATUSES:
        for tid, path in named_files(root, f"tasks/{status}", "T", rep).items():
            if tid in seen:
                rep.error(path, f"{tid} is already taken by file {seen[tid].relative_to(root)}")
            seen[tid] = path
            fields, body = front_matter(read(path))
            check_header(path, fields, TASK_KEYS, tid, rep)
            if fields.get("status") and fields["status"] != status:
                rep.error(path, f"status in the header ({fields['status']}) does not match the folder {status}")
            if fields.get("roadmap") and fields["roadmap"] not in roadmap:
                rep.error(path, f"item {fields['roadmap']} is not in docs/ROADMAP.md")
            if fields.get("spec") and fields["spec"] not in specs:
                rep.error(path, f"spec: specification {fields['spec']} is not in docs/specs/")
            created, updated = parse_date(fields.get("created")), parse_date(fields.get("updated"))
            for key, value in (("created", created), ("updated", updated)):
                if fields.get(key) and not value:
                    rep.error(path, f"{key} is not a date of the form YYYY-MM-DD")
            if created and updated and updated < created:
                rep.error(path, f"updated ({updated}) is earlier than created ({created})")
            blocked = fields.get("blocked_by")
            if blocked:
                if blocked not in owner:
                    rep.error(path, f"blocked_by: request {blocked} is not in OWNER.md")
                elif owner[blocked] == "closed":
                    rep.note(path, f"blocked_by points to the closed request {blocked}")
                elif status == "done":
                    rep.note(path, f"task is done but still waits on request {blocked}")
            check_sections(path, body, TASK_SECTIONS, rep)
            boxes = CHECKBOX_RE.findall(section(body, "Acceptance criteria", hide_code=True) or "")
            if status in ("active", "done") and not boxes:
                rep.error(path, "no acceptance criterion with a checkbox")
            if status == "done":
                if any(box == " " for box in boxes):
                    rep.error(path, "task is done but not all criteria are ticked")
                if not COMMENT_RE.sub("", section(body, "Evidence") or "").strip():
                    rep.error(path, "task is done without evidence")
            spec = fields.get("spec", "")
            refs = list(dict.fromkeys(CRITERION_REF_RE.findall(section(body, "Acceptance criteria", hide_code=True) or "")))
            if spec in specs:
                before = len(rep.errors)
                if status != "done" and specs[spec]["status"] != "ready":
                    rep.error(path, f"specification {spec} is not ready")
                for ref in refs:
                    if ref not in specs[spec]["criteria"]:
                        rep.error(path, f"{ref} is not in {spec}")
                if status == "done" and "Deviations:" not in (section(body, "Work log", hide_code=True) or ""):
                    rep.error(path, 'a done task with a specification has no "Deviations:" line in the Work log')
                log.info(
                    "[IMP:9][check_tasks][TASK_SPEC_CHECKED] run=%s task=%s spec=%s refs=%d findings=%d",
                    rep.run, tid, spec, len(refs), len(rep.errors) - before,
                )
            elif not spec:
                for ref in refs:
                    rep.error(path, f"{ref} is referenced but the task names no specification")
            tasks.append({"id": tid, "status": status, "updated": updated, "spec": spec, "refs": refs})
    return tasks


def check_coverage(specs: dict[str, dict], tasks: list[dict], rep: Report) -> None:
    """Every criterion of a ready specification that some task names is referred to by a task."""
    for sid in sorted(specs):
        spec = specs[sid]
        naming = [t for t in tasks if t["spec"] == sid]
        if spec["status"] != "ready" or not naming:
            continue
        referred = {ref for t in naming for ref in t["refs"]}
        covered = 0
        for number in spec["criteria"]:
            if number in referred:
                covered += 1
            else:
                rep.error(spec["path"], f"{number} is not covered by any task")
        log.info(
            "[IMP:9][check_coverage][COVERAGE_CHECKED] run=%s spec=%s criteria=%d covered=%d tasks=%d",
            rep.run, sid, len(spec["criteria"]), covered, len(naming),
        )


def inside(item: str) -> str | None:
    """The normalised path of an item already stripped, when it is a path inside the project."""
    rest = item.rstrip("/")
    if item.startswith("/") or not rest:
        return None
    if any(piece in ("", ".", "..") for piece in rest.split("/")):
        return None
    return rest


def check_map(root: Path, rep: Report, guard: Callable[[Path], Path] = Path) -> None:
    """The map of the code: its reference, sections, roots, parts and the coverage of the roots."""
    before = len(rep.errors)
    if MAP_FILE not in read(root / "AGENTS.md"):
        rep.error("AGENTS.md", f"no reference to {MAP_FILE}")
    path = root / MAP_FILE
    if not path.is_file():
        rep.error(MAP_FILE, "the map is missing")
        log.info(
            "[IMP:9][check_map][MAP_CHECKED] run=%s parts=0 children=0 covered=0 findings=%d",
            rep.run, len(rep.errors) - before,
        )
        return
    text = read(path)
    fields, body = front_matter(text)
    check_sections(path, body, MAP_SECTIONS, rep)

    items = list(dict.fromkeys(i for i in (x.strip() for x in fields.get("roots", "").split(",")) if i))
    roots: list[str] = []
    for item in items:
        normal = "." if item == "." else inside(item)
        if normal is None or (normal != "." and not guard(root / normal).is_dir()):
            rep.error(path, f"root {item} is not a folder inside the project")
        elif normal not in roots:
            roots.append(normal)

    parts: list[str] = []
    named = 0
    shadow = section(body, "Parts", hide_code=True)
    if shadow is not None:
        table = [line.strip() for line in shadow.splitlines() if line.strip().startswith("|")]
        for line in table[1:]:
            cells = line.split("|")[1:]
            if line.endswith("|"):
                cells = cells[:-1]
            if cells and all(MAP_SEPARATOR_RE.match(cell.strip()) for cell in cells):
                continue
            code = MAP_CODE_RE.search(cells[0]) if cells else None
            if not code:
                rep.error(path, f'a row of "Parts" names no path: "{line}"')
                continue
            named += 1
            written = code.group(1).strip()
            normal = inside(written)
            if normal is None:
                rep.error(path, f"part {written} is not a path inside the project")
            elif not guard(root / normal).exists():
                rep.error(path, f"part {written} does not exist")
            else:
                parts.append(normal)
    log.info("[IMP:7][check_map][MAP_READ] run=%s roots=%d parts=%d", rep.run, len(items), named)

    children = covered = 0
    if shadow is not None:
        for normal in roots:
            folder = root if normal == "." else root / normal
            names = sorted(p.name for p in folder.iterdir() if not p.name.startswith((".", "__")))
            for name in names:
                child = name if normal == "." else f"{normal}/{name}"
                children += 1
                if any(p == child or p.startswith(child + "/") or child.startswith(p + "/") for p in parts):
                    covered += 1
                else:
                    rep.error(path, f'{child} is not named in "Parts"')
    lines = len(text.splitlines())
    if lines > MAP_MAX_LINES:
        rep.note(path, f"{lines} lines, limit {MAP_MAX_LINES}: the map must fit on one screen")
    if not items:
        rep.note(path, "no code roots are named: the map covers no code")
    log.info(
        "[IMP:9][check_map][MAP_CHECKED] run=%s parts=%d children=%d covered=%d findings=%d",
        rep.run, named, children, covered, len(rep.errors) - before,
    )


def check_state(root: Path, tasks: list[dict], rep: Report) -> None:
    path = root / "docs/STATE.md"
    text = read(path)
    fields, body = front_matter(text)
    check_sections(path, body, STATE_SECTIONS, rep)
    next_step = section(body, "Next step")
    if next_step is not None and not prose(next_step).strip():
        rep.error(path, 'section "Next step" is empty')
    in_work = section(body, "In progress") or ""
    for task in tasks:
        if task["status"] == "active" and not re.search(rf"(?<![\w-]){task['id']}\b", in_work):
            rep.error(path, f'active task {task["id"]} is not in the section "In progress"')
    updated = parse_date(fields.get("updated"))
    if not updated:
        rep.error(path, "header has no updated date of the form YYYY-MM-DD")
        return
    lines = len(text.splitlines())
    if lines > STATE_MAX_LINES:
        rep.note(path, f"{lines} lines, limit {STATE_MAX_LINES}: the document must fit on one screen")
    newest = max((t["updated"] for t in tasks if t["updated"]), default=None)
    if newest and newest > updated:
        rep.error(path, f"updated ({updated}) is older than the latest task edit ({newest})")
    audited = fields.get("audited")
    audit_date = parse_date(audited)
    if audited and not audit_date:
        rep.error(path, "audited is not a date of the form YYYY-MM-DD")
    closed = [
        t for t in tasks
        if t["status"] == "done" and (not audit_date or (t["updated"] and t["updated"] > audit_date))
    ]
    if len(closed) >= AUDIT_EVERY:
        rep.note(path, f"tasks done since the last drift audit: {len(closed)}; time for an audit")


def state_files(root: Path) -> list[Path]:
    """Project state documents: ids and links are checked in them."""
    files = [root / "AGENTS.md", root / "OWNER.md"]
    return [p for p in files if p.is_file()] + md_files(root / "docs") + md_files(root / "tasks")


def check_references(root: Path, known: set[str], rep: Report) -> None:
    for path in state_files(root):
        text = read(path)
        if "\ufffd" in text:
            rep.error(path, "file is not UTF-8 encoded")
        if "{{" in text:
            rep.error(path, "an unfilled placeholder {{…}} is left")
        body = front_matter(text)[1]  # header fields are checked separately, with an exact message
        for ref in sorted(set(ID_RE.findall(prose(body))) - known):
            rep.error(path, f"{ref} is mentioned but does not exist in the project")


def check_links(root: Path, rep: Report, guard: Callable[[Path], Path] = Path) -> None:
    files = state_files(root) + md_files(root / "methodology")
    if (root / "README.md").is_file():
        files.append(root / "README.md")
    for path in files:
        for target in LINK_RE.findall(prose(read(path))):
            target = target.strip("<>")
            if "://" in target or target.startswith(("#", "mailto:")):
                continue
            clean = unquote(target.split("#", 1)[0])
            if clean and not guard(path.parent / clean).exists():
                rep.error(path, f"link leads nowhere: {target}")


def run_check(root: Path, run: str = "", guard: Callable[[Path], Path] = Path) -> Report:
    rep = Report(root, run)
    if not check_structure(root, rep):
        return rep
    check_methodology_copy(root, rep)
    check_agents(root, rep)
    owner = parse_owner(root, rep)
    roadmap = parse_roadmap(root, rep)
    for rel in ("docs/VISION.md", "docs/ROADMAP.md"):
        check_approval(root, rel, owner, rep)
    vision = root / "docs/VISION.md"
    check_sections(vision, front_matter(read(vision))[1], VISION_SECTIONS, rep)
    specs = check_specs(root, roadmap, rep)
    decisions = check_decisions(root, rep)
    tasks = check_tasks(root, owner, roadmap, specs, rep)
    check_coverage(specs, tasks, rep)
    check_map(root, rep, guard)
    check_state(root, tasks, rep)
    known = set(owner) | roadmap | set(specs) | decisions | {t["id"] for t in tasks}
    check_references(root, known, rep)
    check_links(root, rep, guard)
    waiting = sorted(q for q, status in owner.items() if status == "open")
    if waiting:
        rep.note("OWNER.md", "waiting for the owner: " + ", ".join(waiting))
    return rep


# ---------------------------------------------------------------- commands


class Failure(SystemExit):
    """A refusal that ends the program with a code other than 1 and keeps its text."""

    def __init__(self, message: str, code: int):
        super().__init__(code)
        self.message = message


class WriteFailure(SystemExit):
    """Native failure after starting a write. Preserve the CLI's string exit."""


def fail(message: str, code: int = 1) -> None:
    if code == 1:
        sys.exit(f"gm: {message}")
    raise Failure(f"gm: {message}", code)


def quoted(text: str) -> str:
    """The text between double quotes; backslash, quote and unprintable characters escaped."""
    out = []
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif char.isprintable():
            out.append(char)
        else:
            out.append(f"\\u{ord(char):04x}")
    return '"' + "".join(out) + '"'


def shown(text: str) -> str:
    """The text as it is when that is unambiguous on one line, else quoted."""
    plain = bool(text) and text.isprintable() and text == text.strip(" ") and not text.startswith('"')
    return text if plain else quoted(text)


def cmd_check(target: str, run: str = "", guard: Callable[[Path], Path] = Path) -> int:
    root = Path(target).expanduser().resolve()
    if not root.is_dir():
        fail(f"no folder {root}")
    rep = run_check(root, run, guard)
    print(f"gm check {root} — methodology {VERSION}")
    for line in rep.errors:
        print(f"ERROR      {line}")
    for line in rep.notes:
        print(f"NOTE       {line}")
    print(f"Result: errors — {len(rep.errors)}, notes — {len(rep.notes)}")
    log.info("[IMP:9][cmd_check][CHECKED] run=%s errors=%d notes=%d", run, len(rep.errors), len(rep.notes))
    return 1 if rep.errors else 0


def copy_methodology(destination: Path, dirs_exist_ok: bool = False) -> None:
    shutil.copytree(HERE, destination, dirs_exist_ok=dirs_exist_ok, ignore=shutil.ignore_patterns(*IGNORED))


def cmd_init(target: str, run: str = "") -> int:
    if not SKELETON.is_dir():
        fail("init runs from the methodology repository: there is no skeleton/ next to methodology/")
    root = Path(target).expanduser().resolve()
    if root.exists() and not root.is_dir():
        fail(f"{root} is a file, not a folder")
    if root.exists() and any(p.name != ".git" for p in root.iterdir()):
        fail(f"folder {root} is not empty")
    shutil.copytree(SKELETON, root, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*IGNORED))
    copy_methodology(root / "methodology")
    today = dt.date.today().isoformat()
    # Only fill templates we just installed. Existing .git contents belong to Git.
    for template in SKELETON.rglob("*.md"):
        path = root / template.relative_to(SKELETON)
        text = read(path)
        filled = text.replace("{{PROJECT}}", root.name).replace("{{DATE}}", today)
        if filled != text:
            path.write_text(filled, encoding="utf-8")
    log.info("[IMP:9][cmd_init][CREATED] run=%s version=%s", run, VERSION)
    print(f"Project created: {root} (methodology {VERSION})")
    print("Next: the vision in the owner's words -> docs/VISION.md, an approval request -> OWNER.md")
    return 0


def sync_leftovers(root: Path) -> list[str]:
    """The names of the two folders of sync that exist in the project (in any form), new first."""
    return [name for name in (NEW_COPY, OLD_COPY) if os.path.lexists(root / name)]


def cmd_sync(target: str, run: str = "") -> int:
    if not SKELETON.is_dir():
        fail("sync runs from the methodology repository")
    root = Path(target).expanduser().resolve()
    copy = root / "methodology"
    not_a_project = f"{root} does not look like a project under the methodology: no AGENTS.md or methodology/"
    if not (root / "AGENTS.md").is_file():
        fail(not_a_project)
    left = sync_leftovers(root)  # called exactly once here (the test of AC-11 relies on it)
    log.info("[IMP:9][cmd_sync][LEFTOVERS_CHECKED] run=%s found=%d", run, len(left))
    if left:
        fail(f"an earlier sync of {root} did not finish: left {', '.join(left)}; {RECOVERY}")
    if copy.is_symlink():
        fail(f"methodology/ in {root} is a symbolic link; sync replaces only a real folder")
    if not copy.is_dir():
        fail(not_a_project)
    if copy.resolve() == HERE:
        fail("this is the methodology source itself, nothing to update")
    old = read(copy / "VERSION").strip() if (copy / "VERSION").is_file() else "?"
    # The fresh copy is written beside the old one as methodology.sync-new, the old one is kept as
    # methodology.sync-old until the fresh one is in place; nothing else in the project is touched.
    step = "copy"
    made = False
    try:
        (root / NEW_COPY).mkdir()
        made = True  # only a folder this run created is this run's to remove
        copy_methodology(root / NEW_COPY, dirs_exist_ok=True)
        files = sum(1 for p in (root / NEW_COPY).rglob("*") if p.is_file())
        log.info("[IMP:7][cmd_sync][COPY_WRITTEN] run=%s folder=%s files=%d", run, NEW_COPY, files)
        step = "keep-old"
        copy.rename(root / OLD_COPY)
        log.info("[IMP:7][cmd_sync][OLD_KEPT] run=%s folder=%s", run, OLD_COPY)
        step = "place-new"
        (root / NEW_COPY).rename(copy)
        log.info("[IMP:7][cmd_sync][COPY_PLACED] run=%s folder=methodology", run)
        step = "remove-old"
        shutil.rmtree(root / OLD_COPY)
        log.info("[IMP:7][cmd_sync][OLD_REMOVED] run=%s folder=%s", run, OLD_COPY)
    except OSError as exc:
        kind = type(exc).__name__
        if step == "place-new":
            try:
                (root / OLD_COPY).rename(copy)
                log.warning("[IMP:7][cmd_sync][OLD_RESTORED] run=%s folder=methodology", run)
            except OSError as again:
                log.warning(
                    "[IMP:7][cmd_sync][RESTORE_FAILED] run=%s folder=%s kind=%s", run, OLD_COPY, type(again).__name__
                )
        if made and step != "remove-old" and os.path.lexists(root / NEW_COPY):
            try:
                shutil.rmtree(root / NEW_COPY)
                log.info("[IMP:7][cmd_sync][NEW_REMOVED] run=%s folder=%s", run, NEW_COPY)
            except OSError as again:
                log.warning(
                    "[IMP:7][cmd_sync][REMOVE_FAILED] run=%s folder=%s kind=%s", run, NEW_COPY, type(again).__name__
                )
        left = sync_leftovers(root)
        tail = f"left {', '.join(left)}; {RECOVERY}" if left else "nothing was changed"
        stopped = f"sync of {root} stopped at step {step} ({kind})"
        raise WriteFailure(f"gm: {stopped}: {tail}" if left else f"gm: {stopped}; {tail}")
    log.info("[IMP:9][cmd_sync][SYNCED] run=%s old=%s new=%s", run, old if VERSION_RE.fullmatch(old) else "?", VERSION)
    change = f"{old} -> {VERSION}" if old != VERSION else f"{VERSION}, copy restored from the source"
    print(f"methodology/ in {root}: {change}")
    print("Next: python3 methodology/gm.py check . and a separate commit")
    return 0


# ---------------------------------------------------------------- snapshot and compare

RECORD_FORMAT = "gm-snapshot"
RECORD_VERSION = 1
HEX_RE = re.compile(r"[0-9a-f]+")
MODE_RE = re.compile(r"[0-7]{4}")
CHUNK = 1024 * 1024


def kind_of(exc: BaseException) -> str:
    return type(exc).__name__


def mode_text(st: os.stat_result) -> str:
    return format(stat.S_IMODE(st.st_mode), "04o")


def read_tree(root: Path) -> tuple[dict[str, dict], dict[str, str]]:
    """Every entry under root but the top-level .git: path -> entry, and path -> class of what could not be read."""
    entries: dict[str, dict] = {}
    unread: dict[str, str] = {}
    pending: list[tuple[str, str]] = [(str(root), "")]
    while pending:
        folder, prefix = pending.pop()
        try:
            with os.scandir(folder) as scan:
                found = sorted(scan, key=lambda e: e.name)
        except OSError as exc:
            if not prefix:
                fail(f"cannot list {root} ({kind_of(exc)})")
            if isinstance(exc, FileNotFoundError):
                entries.pop(prefix.rstrip("/"), None)
                continue
            entries[prefix.rstrip("/")]["listed"] = False
            unread[prefix.rstrip("/")] = kind_of(exc)
            continue
        for item in found:
            if not prefix and item.name == ".git":
                continue
            rel = prefix + item.name
            try:
                st = item.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(st.st_mode):
                try:
                    entries[rel] = {"kind": "link", "target": os.readlink(item.path)}
                except FileNotFoundError:
                    pass
            elif stat.S_ISDIR(st.st_mode):
                entries[rel] = {"kind": "folder", "mode": mode_text(st), "listed": True}
                pending.append((item.path, rel + "/"))
            elif stat.S_ISREG(st.st_mode):
                digest: str | None = None
                try:
                    hasher = hashlib.sha256()
                    with open(item.path, "rb") as handle:
                        while chunk := handle.read(CHUNK):
                            hasher.update(chunk)
                    digest = hasher.hexdigest()
                except FileNotFoundError:
                    continue
                except OSError as exc:
                    unread[rel] = kind_of(exc)
                entries[rel] = {"kind": "file", "mode": mode_text(st), "size": st.st_size, "sha256": digest}
            else:
                entries[rel] = {"kind": "other", "mode": mode_text(st)}
    return {path: entries[path] for path in sorted(entries)}, {path: unread[path] for path in sorted(unread) if path in entries}


def git_state(root: Path, environment: dict | None = None) -> dict:
    """The state of git for a folder, by running git (DEC-019); never raises for what git does."""
    if environment == {}:
        return {"state": "unknown", "reason": "git-scope"}
    env = dict(os.environ if environment is None else environment, GIT_OPTIONAL_LOCKS="0", LC_ALL="C")

    def git(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True, encoding="utf-8", errors="surrogateescape", stdin=subprocess.DEVNULL, env=env,
        )

    try:
        inside_tree = git("rev-parse", "--is-inside-work-tree")
        if inside_tree.returncode != 0:
            if "not a git repository" in inside_tree.stderr:
                return {"state": "none"}
            return {"state": "unknown", "reason": "git-failed"}
        if inside_tree.stdout.strip() != "true":
            return {"state": "none"}
        head = git("rev-parse", "--verify", "-q", "HEAD^{commit}")
        branch = git("symbolic-ref", "-q", "--short", "HEAD")
    except OSError as exc:
        return {"state": "unknown", "reason": kind_of(exc)}
    return {
        "state": "repository",
        "commit": head.stdout.strip() if head.returncode == 0 else None,
        "branch": branch.stdout.rstrip("\n") if branch.returncode == 0 else None,
    }


def git_line(git: dict) -> str:
    if git["state"] == "none":
        return "not a repository"
    if git["state"] == "unknown":
        return f"unknown ({git['reason']})"
    commit = f"commit {git['commit']}" if git["commit"] else "no commit yet"
    branch = f"branch {shown(git['branch'])}" if git["branch"] is not None else "no branch (detached)"
    return f"{commit}, {branch}"


def cmd_snapshot(target: str, record: str, run: str = "", git_env: dict | None = None) -> int:
    root = Path(target).expanduser().resolve()
    if not root.is_dir():
        fail(f"no folder {root}")
    asked = Path(record).expanduser()
    folder = Path(os.path.realpath(asked.parent))
    where = folder / asked.name
    if where == root or root in where.parents:
        fail(f"the record {where} lies inside {root}; write it outside the folder it records")
    if os.path.lexists(where):
        fail(f"{where} already exists; snapshot does not overwrite a file")
    if not folder.is_dir():
        fail(f"no folder {folder} for the record")
    entries, unread = read_tree(root)
    for path, kind in unread.items():
        item = quoted(path) if git_env is None else "omitted"
        log.warning("[IMP:7][cmd_snapshot][ENTRY_UNREAD] run=%s path=%s kind=%s", run, item, kind)
    count = {k: sum(1 for e in entries.values() if e["kind"] == k) for k in ("file", "link", "folder", "other")}
    log.info(
        "[IMP:7][cmd_snapshot][TREE_READ] run=%s files=%d links=%d folders=%d other=%d unread=%d",
        run, count["file"], count["link"], count["folder"], count["other"], len(unread),
    )
    git = git_state(root, git_env)
    log.info("[IMP:7][cmd_snapshot][GIT_READ] run=%s state=%s commit=%s", run, git["state"], git.get("commit") or "none")
    data = {
        "format": RECORD_FORMAT,
        "version": RECORD_VERSION,
        "methodology": VERSION,
        "root": str(root),
        "taken": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "git": git,
        "entries": entries,
    }
    body = (json.dumps(data, ensure_ascii=True, indent=1) + "\n").encode("ascii")
    try:
        handle = open(where, "xb")
    except OSError as exc:
        raise WriteFailure(f"gm: cannot write the record {where} ({kind_of(exc)}); nothing was written")
    try:
        handle.write(body)
        handle.close()
    except OSError as exc:
        kind = kind_of(exc)
        try:
            handle.close()
        except OSError:
            pass
        try:
            Path(where).unlink()
        except OSError as again:
            log.warning("[IMP:7][cmd_snapshot][REMOVE_FAILED] run=%s kind=%s", run, kind_of(again))
            raise WriteFailure(f"gm: cannot write the record {where} ({kind}); a part of it is left")
        log.warning("[IMP:7][cmd_snapshot][RECORD_REMOVED] run=%s kind=%s", run, kind)
        raise WriteFailure(f"gm: cannot write the record {where} ({kind}); nothing was written")
    log.info("[IMP:7][cmd_snapshot][RECORD_WRITTEN] run=%s entries=%d bytes=%d", run, len(entries), len(body))
    log.info("[IMP:9][cmd_snapshot][SNAPSHOT_TAKEN] run=%s entries=%d unread=%d", run, len(entries), len(unread))
    print(
        f"Snapshot of {root}: files — {count['file']}, links — {count['link']}, "
        f"folders — {count['folder']}, other — {count['other']}, unread — {len(unread)}"
    )
    print(f"Git: {git_line(git)}")
    print(f"Written: {where}")
    return 0


def is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def is_hex(value: object, lengths: tuple[int, ...]) -> bool:
    return isinstance(value, str) and len(value) in lengths and HEX_RE.fullmatch(value) is not None


def shape_ok(data: dict) -> bool:
    """Whether root, git and entries of a record have the shapes DEC-018 gives."""
    if not isinstance(data.get("root"), str):
        return False
    git = data.get("git")
    if not isinstance(git, dict) or not isinstance(git.get("state"), str):
        return False
    if git["state"] == "none":
        good = set(git) == {"state"}
    elif git["state"] == "unknown":
        good = set(git) == {"state", "reason"} and isinstance(git["reason"], str)
    elif git["state"] == "repository":
        good = (
            set(git) == {"state", "commit", "branch"}
            and (git["commit"] is None or is_hex(git["commit"], (40, 64)))
            and (git["branch"] is None or isinstance(git["branch"], str))
        )
    else:
        good = False
    entries = data.get("entries")
    if not good or not isinstance(entries, dict):
        return False
    for path, entry in entries.items():
        if not path or not isinstance(entry, dict):
            return False
        kind, keys = entry.get("kind"), set(entry)
        if kind == "file":
            good = (
                keys == {"kind", "mode", "size", "sha256"}
                and isinstance(entry["mode"], str) and MODE_RE.fullmatch(entry["mode"]) is not None
                and is_count(entry["size"])
                and (entry["sha256"] is None or is_hex(entry["sha256"], (64,)))
            )
        elif kind == "link":
            good = keys == {"kind", "target"} and isinstance(entry["target"], str)
        elif kind == "folder":
            good = (
                keys == {"kind", "mode", "listed"}
                and isinstance(entry["mode"], str) and MODE_RE.fullmatch(entry["mode"]) is not None
                and isinstance(entry["listed"], bool)
            )
        elif kind == "other":
            good = keys == {"kind", "mode"} and isinstance(entry["mode"], str) and MODE_RE.fullmatch(entry["mode"]) is not None
        else:
            good = False
        if not good:
            return False
    return True


def load_record(name: str) -> dict:
    """A record of gm.py snapshot, version 1; any refusal exits 2."""
    path = Path(name).expanduser().absolute()
    try:
        raw = path.read_bytes()
    except OSError as exc:
        fail(f"cannot read the record {path} ({kind_of(exc)})", 2)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError):
        data = None
    if not isinstance(data, dict) or data.get("format") != RECORD_FORMAT:
        fail(f"{path} is not a record of gm.py snapshot", 2)
    version = data.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version != RECORD_VERSION:
        fail(f"{path} is a record of version {json.dumps(version)}; this gm.py reads version {RECORD_VERSION}", 2)
    if not shape_ok(data):
        fail(f"{path} is not a record of gm.py snapshot", 2)
    return data


def permitted_path(item: str, root: str) -> str | None:
    """The path relative to root that a permitted item names ('.' for the whole tree), or None."""
    text = item
    if item.startswith("/"):
        bare = item.rstrip("/")
        if not bare:
            return None
        folder = os.path.realpath(os.path.dirname(bare))
        text = os.path.join(folder, os.path.basename(bare))
        if text != root and not text.startswith(root.rstrip("/") + "/"):
            return None
        text = text[len(root.rstrip("/")) + 1 :]
    if text.startswith("./"):
        text = text[2:]
    if item and text in ("", "."):
        return "."
    return inside(text)


def compare_entries(old: dict, new: dict) -> tuple[str, str] | None:
    """The change of one path present in both records: (word, detail), or None when nothing changed."""
    if old["kind"] != new["kind"]:
        return "changed", f"kind {old['kind']}->{new['kind']}"
    aspects: list[str] = []
    if old["kind"] == "file":
        both = old["sha256"] is not None and new["sha256"] is not None
        if both:
            if old["sha256"] != new["sha256"]:
                aspects.append("content")
        else:  # a hash is missing: the size tells a change, and a same size proves nothing
            aspects.append("content" if old["size"] != new["size"] else "content unknown")
    elif old["kind"] == "folder" and not (old["listed"] and new["listed"]):
        aspects.append("content unknown")
    if old["kind"] != "link" and old["mode"] != new["mode"]:
        aspects.append(f"mode {old['mode']}->{new['mode']}")
    if old["kind"] == "link" and old["target"] != new["target"]:
        aspects.append(f"target {quoted(old['target'])}->{quoted(new['target'])}")
    if not aspects:
        return None
    if aspects == ["content unknown"]:
        return "unread", old["kind"]
    return "changed", ", ".join(aspects)


def git_changes(old: dict, new: dict) -> list[str]:
    if "unknown" in (old["state"], new["state"]):
        return ["unknown"]
    if old["state"] != new["state"]:
        return [f"state {old['state']}->{new['state']}"]
    if old["state"] != "repository":
        return []
    details = []
    if old["commit"] != new["commit"]:
        details.append(f"commit {old['commit'] or 'none'}->{new['commit'] or 'none'}")
    if old["branch"] != new["branch"]:
        was = "detached" if old["branch"] is None else quoted(old["branch"])
        now = "detached" if new["branch"] is None else quoted(new["branch"])
        details.append(f"branch {was}->{now}")
    return details


def cmd_compare(before: str, after: str, permitted: list[str], run: str = "") -> int:
    old, new = load_record(before), load_record(after)
    if old["root"] != new["root"]:
        fail(f"the records are of different folders: {old['root']} and {new['root']}", 2)
    root = old["root"]
    covered: set[str] = set()
    whole = False
    for item in permitted:
        path = permitted_path(item, root)
        if path is None:
            fail(f"permitted path {shown(item)} is not a path inside {root}", 2)
        if path == ".":
            whole = True
        else:
            covered.add(path)
    above: set[str] = set()  # folders that lie above a permitted path
    for path in covered:
        pieces = path.split("/")
        above.update("/".join(pieces[:n]) for n in range(1, len(pieces)))
    log.info(
        "[IMP:7][cmd_compare][RECORDS_READ] run=%s before=%d after=%d permitted=%d",
        run, len(old["entries"]), len(new["entries"]), len(permitted),
    )

    def allowed(path: str, created_folder: bool) -> bool:
        if whole:
            return True
        pieces = path.split("/")
        if any("/".join(pieces[: n + 1]) in covered for n in range(len(pieces))):
            return True
        return created_folder and path in above

    lines: list[tuple[bool, str]] = []
    for detail in git_changes(old["git"], new["git"]):
        lines.append((False, f"outside git [{detail}]"))
    before_entries, after_entries = old["entries"], new["entries"]
    unlisted = {
        path
        for entries in (before_entries, after_entries)
        for path, entry in entries.items()
        if entry["kind"] == "folder" and not entry["listed"]
    }
    unread_lines = 0
    for path in sorted(set(before_entries) | set(after_entries)):
        pieces = path.split("/")
        if any("/".join(pieces[:n]) in unlisted for n in range(1, len(pieces))):
            continue
        was, now = before_entries.get(path), after_entries.get(path)
        if was is None:
            word, detail = "created", now["kind"]
        elif now is None:
            word, detail = "deleted", was["kind"]
        else:
            found = compare_entries(was, now)
            if found is None:
                continue
            word, detail = found
        if word == "unread":
            unread_lines += 1
        mark = allowed(path, word == "created" and detail == "folder")
        lines.append((mark, f"{'allowed' if mark else 'outside'} {word} [{detail}] {shown(path)}"))
    outside = sum(1 for mark, _ in lines if not mark)
    for _, text in lines:
        print(text)
    print(f"Result: changes — {len(lines)}, outside — {outside}")
    log.info(
        "[IMP:9][cmd_compare][COMPARED] run=%s changes=%d outside=%d unread=%d", run, len(lines), outside, unread_lines
    )
    return 1 if outside else 0


def main() -> int:
    log.setLevel(logging.INFO if os.environ.get("GM_LOG") else logging.ERROR)
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
    log.addHandler(handler)
    log.propagate = False
    run = uuid.uuid4().hex[:8]
    command = "none"
    try:
        if version_tuple(VERSION) is None:
            fail(f'{HERE / "VERSION"} must hold a number like 0.1.0, but it holds "{VERSION}"')
        parser = argparse.ArgumentParser(prog="gm.py", description="The galaxica-m methodology tool")
        sub = parser.add_subparsers(dest="command", required=True)
        sub.add_parser("check", help="check a project").add_argument("path", nargs="?", default=".")
        sub.add_parser("init", help="create a project from the skeleton").add_argument("path")
        sub.add_parser("sync", help="update the methodology copy in a project").add_argument("path")
        snap = sub.add_parser("snapshot", help="record every entry of a folder's tree in a new file outside it")
        snap.add_argument("path")
        snap.add_argument("record")
        comp = sub.add_parser(
            "compare",
            help="list what changed between two records; an item that begins with - is given after --",
        )
        comp.add_argument("before")
        comp.add_argument("after")
        comp.add_argument("permitted", nargs="*")
        args = parser.parse_args()
        command = args.command
        log.info("[IMP:8][main][STARTED] run=%s version=%s command=%s", run, VERSION, command)
        if command == "check":
            code = cmd_check(args.path, run)
        elif command == "snapshot":
            code = cmd_snapshot(args.path, args.record, run)
        elif command == "compare":
            code = cmd_compare(args.before, args.after, args.permitted, run)
        else:
            code = {"init": cmd_init, "sync": cmd_sync}[command](args.path, run)
    except SystemExit as exc:
        text = exc.code if isinstance(exc.code, str) else getattr(exc, "message", None)
        if text is not None:  # the program ended through fail()
            cause = text.removeprefix("gm: ")
            exit_code = 1 if isinstance(exc.code, str) else exc.code
            log.error("[IMP:10][main][COMMAND_FAILURE] run=%s command=%s cause=%s", run, command, quoted(cause))
            log.info("[IMP:8][main][FINISHED] run=%s outcome=failed exit=%d", run, exit_code)
            if not isinstance(exc.code, str):
                print(text, file=sys.stderr)  # Python prints a text exit code itself
        raise
    except Exception as exc:
        log.error("[IMP:10][main][UNEXPECTED_FAILURE] run=%s command=%s kind=%s", run, command, type(exc).__name__)
        log.info("[IMP:8][main][FINISHED] run=%s outcome=failed exit=1", run)
        raise
    log.info("[IMP:8][main][FINISHED] run=%s outcome=%s exit=%d", run, "clean" if code == 0 else "findings", code)
    return code


if __name__ == "__main__":
    sys.exit(main())
