"""SPEC-093's units and its code fallback (SPEC-099, A6): the spans between a base's allowed starts (on a Docling base, its
receipt items), and the headings map. The model call that placed the sections was removed by SPEC-099. Nothing here reads a
model, a file or the log."""

from dataclasses import dataclass
import re

from . import harness_validation


STRUCTURE_DEPTH = 2              # the owner's answer (decision 369): anchors on levels 1 and 2
MAX_SECTIONS = 64
COPY_MAX = 120
LEAD_MAX = 60

BLOCK_MARKS = {"table_open": "table", "bullet_list_open": "list", "ordered_list_open": "list", "fence": "code",
               "code_block": "code"}





@dataclass(frozen=True)
class Unit:
    index: int
    start: int
    end: int
    text: str            # the unit's eligible text (masked bytes removed), line breaks kept
    chars: int           # the unit's characters in the body
    mark: str
    line: tuple          # (start byte, end byte) of the first non-blank eligible line, or None
    line_chars: int = 0  # that line's length in characters

    @property
    def shown(self):
        return self.line is not None


def marks_of(source, bound=None):
    """{start byte: mark} of every top-level heading line (h1..h6) and table, list and code block of a source. The tokens are
    `harness_validation._block_tokens`' and the line positions `_line_offsets`', so a body is parsed once whatever asks (SPEC-095
    part I-1a); `bound` is the passes route's (a body past it raises `harness_validation.ParseSkipped`)."""
    if harness_validation._standalone_cr(source):
        return {}
    positions = harness_validation._line_offsets(source)
    found = {}
    for kind, token_map, level, tag in harness_validation._block_tokens(source, bound):
        if token_map[0] >= len(positions):
            continue
        if kind == "heading_open":
            found[positions[token_map[0]]] = tag
        elif kind in BLOCK_MARKS and level == 0:
            found.setdefault(positions[token_map[0]], BLOCK_MARKS[kind])
    return found


def units_of(source, eligible, allowed, item_starts=None, bound=None):
    """The units of a body: one for each allowed start, or, on a Docling base (`item_starts`), one for each receipt item
    (an allowed start inside an item is not a unit start). Byte 0 always starts a unit."""
    starts = sorted(s for s in allowed if s == 0 or item_starts is None or s in item_starts)
    if not starts or starts[0] != 0:
        starts = [0, *starts]
    ends = [*starts[1:], len(source)]
    marks = marks_of(source, bound)
    units = []
    for index, (a, b) in enumerate(zip(starts, ends)):
        pieces, line = [], None
        for left, right in eligible:
            lo, hi = max(a, left), min(b, right)
            if lo >= hi:
                continue
            piece = source[lo:hi]
            pieces.append(piece.decode("utf-8"))
            if line is None:
                cursor = lo
                for raw in piece.split(b"\n"):
                    if raw.strip():
                        line = (cursor, cursor + len(raw.rstrip(b"\r")))
                        break
                    cursor += len(raw) + 1
        text = "".join(pieces)
        line = line if text.strip() else None
        units.append(Unit(index, a, b, text, len(source[a:b].decode("utf-8")), marks.get(a, "-"), line,
                          len(source[line[0]:line[1]].decode("utf-8")) if line else 0))
    return units




















# ---------------------------------------------------------------------------------------------------- the reply (part 3)







# --------------------------------------------------------------------------------------------------- titles (part 4)

























def copy_title(source, unit, limit=COPY_MAX):
    """(title, (start byte, end byte)) copied from the unit's first eligible line by the rules of part 4, or None."""
    if unit.line is None:
        return None
    base, stop = unit.line
    line = source[base:stop].decode("utf-8")
    s, e = 0, len(line)
    found = re.match(r"#{1,6}(?:[ \t]+|$)", line)
    if found:
        s = found.end()
    tail = re.search(r"[ \t]+#+[ \t]*$", line[s:])
    if tail:
        e = s + tail.start()
    while s < e and line[s].isspace():
        s += 1
    while e > s and line[e - 1].isspace():
        e -= 1
    cut = min((i for i in (line.find("<!--", s, e), line.find("-->", s, e)) if i >= 0), default=-1)
    if cut >= 0:
        e = cut
        while e > s and line[e - 1].isspace():
            e -= 1
    e = min(e, s + limit)
    if e <= s:
        return None
    left = base + len(line[:s].encode("utf-8"))
    return line[s:e], (left, left + len(line[s:e].encode("utf-8")))


def headings_map(units, source):
    """The headings map: every heading line that starts a unit with eligible text is a section (part 3); None without one."""
    heads = [u for u in units if u.shown and re.fullmatch(r"h[1-6]", u.mark)]
    if not heads:
        return None
    low = min(int(u.mark[1]) for u in heads)
    first = next(u for u in units if u.shown)
    chosen = [(first, "lead")] if heads[0].index != first.index else []
    chosen += [(u, "line") for u in heads]
    sections, previous = [], 0
    for number, (u, how) in enumerate(chosen):
        level = 1 if number == 0 else min(min(int(u.mark[1]) - low + 1, STRUCTURE_DEPTH), previous + 1)
        if how == "lead":
            level = 1
        previous = level
        copied = copy_title(source, u, LEAD_MAX if how == "lead" else COPY_MAX)
        title, span = copied if copied else (None, None)
        sections.append({"unit": u.index, "level": level, "start_byte": 0 if number == 0 else u.start, "title": title,
                         "title_from": how if copied else "none", "title_range": span, "refused": None,
                         "hint": how == "line"})
    return sections






