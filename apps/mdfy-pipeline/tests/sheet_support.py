"""Shared helpers for the sheet tests: run the reader on bytes, capture its trace and read the tables of a note."""

import hashlib
import logging
import re
from dataclasses import dataclass
from pathlib import Path

from memory_os.sheet_reader import convert as run_convert

EVENT = re.compile(r"\[IMP:(\d+)\]\[(\w+)\]\[(\w+)\] (.*)")
SAMPLES = Path(__file__).parent / "fixtures" / "trace_samples"
UNESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])|<br>")


@dataclass
class Event:
    importance: int
    function: str
    block: str
    facts: dict
    text: str


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.events = []

    def emit(self, record):
        message = record.getMessage()
        found = EVENT.match(message)
        if found:
            facts = dict(item.split("=", 1) for item in found.group(4).split() if "=" in item)
            self.events.append(Event(int(found.group(1)), found.group(2), found.group(3), facts, message))


def convert(tmp_path, data, kind="xlsx", *, name=None, **options):
    """Write bytes under a name, run the reader and return (result, events, digest)."""
    path = Path(tmp_path) / (name or f"file.{kind}")
    path.write_bytes(data)
    digest = options.pop("digest", None) or hashlib.sha256(data).hexdigest()
    handler = Capture()
    logger = logging.getLogger("memory_os.sheet_reader")
    previous = logger.level
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)
    try:
        result = run_convert(kind, str(path), digest, **options)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous)
    return result, handler.events, digest


def failure(events):
    return next((e for e in events if e.block == "FAILED"), None)


functions: dict = {}


def sample(kind):
    """Parse a trace sample into {(importance, block): (required, optional)}; `functions` names each one's function."""
    table = {}
    functions.clear()
    for line in (SAMPLES / f"{kind}.txt").read_text().splitlines():
        if not line.startswith("[IMP:"):
            continue
        found = re.match(r"\[IMP:(\d+)\]\[(\w+)\]\[(\w+)\]\s*(.*)", line)
        required, optional = set(), set()
        for token in found.group(4).split():
            (optional if token.startswith("?") else required).add(token.lstrip("?").rstrip("="))
        functions[(int(found.group(1)), found.group(3))] = found.group(2)
        table[(int(found.group(1)), found.group(3))] = (required, optional)
    return table


def unescape(text):
    """Recover source text: each backslash before ASCII punctuation goes; a generated `<br>` is a line break."""
    return UNESCAPE.sub(lambda found: found.group(1) if found.group(1) else "\n", text)


def split_row(line):
    """Split a table row at its unescaped pipes."""
    cells, current, index = [], [], 1
    while index < len(line):
        char = line[index]
        if char == "\\" and index + 1 < len(line):
            current.append(line[index:index + 2])
            index += 2
            continue
        if char == "|":
            cells.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    return [cell[1:-1] if cell.startswith(" ") and cell.endswith(" ") and len(cell) > 1 else cell.strip()
            for cell in cells]


def cells_by_sheet(markdown):
    """{sheet ordinal: {address: escaped table text}} from every `| # | A | B |` table; a CSV is sheet 1."""
    body = markdown.split("\n---\n\n", 1)[1]
    sheet = 1
    result = {}
    letters = None
    for line in body.split("\n"):
        heading = re.match(r"## Sheet (\d+)", line)
        if heading:
            sheet = int(heading.group(1))
            letters = None
            continue
        if not line.startswith("|"):
            letters = None
            continue
        cells = split_row(line)
        if letters is None:
            letters = cells[1:] if cells and cells[0] == "#" else False
            continue
        if letters is False or set(cells) <= {"---"}:
            continue
        for letter, text in zip(letters, cells[1:]):
            if text:
                result.setdefault(sheet, {})[f"{letter}{cells[0]}"] = text
    return result
