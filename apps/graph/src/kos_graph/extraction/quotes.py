"""The quote finder (SPEC-069, step 10): code finds every item's quote in the eligible text.

Exact first, then with whitespace collapsed, then (amendment 39) without markdown marks on both sides: the quote and each eligible run
are read in their *plain view* (`plain`), which drops inline marks, line-start markers and table pipes, keeps hard boundaries between
marked lines, and maps each kept character back to the run; the found range is widened over the marks that touch it. A found quote gets its `unit`, the reader's fragment whose range holds
the quote's start (the fragment's own `unit` when it has one, a speech note's `segment:<n>`, amendment 34), and its byte range
in the unmarked body (in the transcript, for a `segment:` unit). A quote lies inside one eligible run; the front matter is never
searched.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from string import punctuation

_WS = re.compile(r"\s+")

# SPEC-104 A6: the speech note's contract (SPEC-010): every ASCII punctuation mark and "·" is written as a decimal character reference.
# A copy of `speech.timeline.ENTITIES` (this module reads no pipeline code); a test pins it to the pipeline's file character for character.
ENTITIES = {f"&#{ord(char)};": char for char in punctuation + "\u00b7"}
ENTITY = re.compile(r"&#[0-9]{1,4};")


@dataclass
class Found:
    found: bool
    unit: str | None = None
    byte_range: tuple | None = None
    text: str | None = None   # the note's own text at the range (differs from the quote in whitespace only)
    anchor: str | None = None  # the reader's anchor of the unit's fragment (a staged run keeps it, SPEC-074)
    match: str | None = None   # amendment 39: `exact`, `whitespace` or `marks`; SPEC-104 A6: `decoded`
    matches: int = 1           # amendment 39: how often the plain quote occurs in the eligible text (marks only)
    complete_clause: bool = True


# ---- amendment 39: the plain view

_HEADING = re.compile(r"#{1,6}(?:[ \t]+|$)")
_BULLET = re.compile(r"[-*+][ \t]+")
_NUMBER = re.compile(r"\d{1,3}[.)][ \t]+")
_TASK_BOX = re.compile(r"\[[ xX]\][ \t]+")
_INLINE_MARKS = "*~`_"
START, INLINE, PIPE, CELL = "start", "inline", "pipe", "cell"


def _line_kinds(line: str) -> tuple:
    """(kind of each character: None or the mark it belongs to, the line had a line-start marker, the line is a table row)."""
    kinds = [None] * len(line)
    i = len(line) - len(line.lstrip(" \t"))
    marked = False
    rest = line[i:]
    m = _HEADING.match(rest)
    if m is None:
        m = _BULLET.match(rest)
        if m is not None:
            box = _TASK_BOX.match(rest, m.end())
            if box is not None:
                m = box
        else:
            m = _NUMBER.match(rest)
    if m is not None:
        for k in range(i, i + m.end()):
            kinds[k] = START
        marked = True
        i += m.end()
    stripped = line.strip()
    table = stripped.startswith("|") or stripped.endswith("|")
    j = i
    while j < len(line):
        ch = line[j]
        if ch == "\\" and j + 1 < len(line) and line[j + 1] in _INLINE_MARKS + "|#":
            j += 2                               # an escaped mark stays as written
            continue
        if ch == "|" and table:
            before, after = line[:j].strip(), line[j + 1:].strip()
            kinds[j] = PIPE if (not before or not after) else CELL
            j += 1
            continue
        if ch in "*`":
            k = j
            while k < len(line) and line[k] == ch:
                k += 1
            for x in range(j, k):
                kinds[x] = INLINE
            j = k
            continue
        if ch == "~":
            k = j
            while k < len(line) and line[k] == "~":
                k += 1
            if k - j >= 2:
                for x in range(j, k):
                    kinds[x] = INLINE
            j = k
            continue
        if ch == "_":
            k = j
            while k < len(line) and line[k] == "_":
                k += 1
            left = line[j - 1] if j > 0 else " "
            right = line[k] if k < len(line) else " "
            if not (left.isalnum() and right.isalnum()):      # it touches a word edge: `snake_case` keeps its `_`
                for x in range(j, k):
                    kinds[x] = INLINE
            j = k
            continue
        j += 1
    return kinds, marked, table


def _view(text: str):
    """Kinds of every character of `text`, and the pieces of its plain view: `[(plain, index, cells)]`, split at hard boundaries.
    `index[n]` is the character of `text` that plain character n stands for; `cells[n]` is True for a space that stands for a cell pipe."""
    kinds = [None] * len(text)
    lines, at = [], 0
    for line in text.split("\n"):
        k, marked, table = _line_kinds(line)
        kinds[at:at + len(line)] = k
        lines.append((at, line, marked or table))
        at += len(line) + 1
    pieces, out, index, cells = [], [], [], []
    previous_space = True

    def close():
        nonlocal out, index, cells, previous_space
        if out:
            pieces.append(("".join(out), index, cells))
        out, index, cells, previous_space = [], [], [], True

    for n, (start, line, hard) in enumerate(lines):
        if n and (hard or lines[n - 1][2]):
            close()                              # a hard boundary: a marked line or a table row on either side
        elif n and not previous_space:
            out.append(" ")
            index.append(start - 1)
            cells.append(False)
            previous_space = True
        for j, ch in enumerate(line):
            kind = kinds[start + j]
            if kind == CELL or (ch.isspace() and kind is None):
                if not previous_space:
                    out.append(" ")
                    index.append(start + j)
                    cells.append(kind == CELL)
                    previous_space = True
                elif kind == CELL and cells:
                    cells[-1] = True
                continue
            if kind is not None:
                continue
            out.append(ch)
            index.append(start + j)
            cells.append(False)
            previous_space = False
    close()
    return kinds, pieces


def plain(text: str) -> str:
    """The plain view of a text as one string: marks removed, every run of whitespace and every hard boundary one space, trimmed."""
    return " ".join(p[0].strip() for p in _view(text or "")[1] if p[0].strip())


def plain_pieces(text: str, cells: bool = True) -> list:
    """The plain view's pieces between hard boundaries, each trimmed; with `cells`, a table's cell pipe is a boundary too (the name and
    date checks, amendment 39 R5-B1)."""
    out = []
    for piece, _index, cell in _view(text or "")[1]:
        if not cells:
            out.append(piece.strip())
            continue
        start = 0
        for n, is_cell in enumerate(cell):
            if is_cell:
                out.append(piece[start:n].strip())
                start = n + 1
        out.append(piece[start:].strip())
    return [p for p in out if p]


def decode(text: str) -> tuple:
    """SPEC-104 A6: the one decoding of the speech note's references. Returns `(decoded, starts, ends)`: the text with each reference of the
    table read as its character, and for each decoded character the start and the end index in `text` (a decoded character spans its whole
    reference; any other reference stays as written, one entry per character). A closing `&#46;` therefore ends after its `;`."""
    out, starts, ends, at = [], [], [], 0
    for match in ENTITY.finditer(text):
        char = ENTITIES.get(match[0])
        if char is None:
            continue
        for i in range(at, match.start()):
            out.append(text[i])
            starts.append(i)
            ends.append(i + 1)
        out.append(char)
        starts.append(match.start())
        ends.append(match.end())
        at = match.end()
    for i in range(at, len(text)):
        out.append(text[i])
        starts.append(i)
        ends.append(i + 1)
    return "".join(out), starts, ends


def decoded_text(text: str) -> str:
    return decode(text)[0] if "&#" in (text or "") else (text or "")


def check_texts(item: dict) -> list:
    """The texts a check for a name or a date reads in an item's quote: the quote as the note has it (with its marks), first, then its plain
    view's pieces with cell pipes as boundaries, for every found item whatever its `quote_match` (amendment 39; the limit to `marks` was
    lifted after the build, R6-N1). The plain view can only add a pass."""
    quote = item.get("quote_at_range") or item.get("quote") or ""
    texts = [quote, *plain_pieces(quote)]
    decoded = decoded_text(quote)                  # SPEC-104 A6: the quote read once through the references, beside it, so no check that passes fails
    if decoded != quote:
        texts += [decoded, *plain_pieces(decoded)]
    return texts


def mention_in(mention: str, quote: str) -> bool:
    """SPEC-070's `as_written` check (amendment 39, R5-S1): the mention in the quote as written, else in one piece of its plain view."""
    if not mention:
        return False
    if mention in (quote or "") or any(mention in piece for piece in plain_pieces(quote or "")):
        return True
    decoded = decoded_text(quote or "")            # SPEC-104 A6: a date written with references in the note is as written once read
    return decoded != (quote or "") and (mention in decoded or any(mention in piece for piece in plain_pieces(decoded)))


def _widen(text: str, kinds: list, start: int, end: int) -> tuple:
    """Widens a range over the marks that touch it on its line, and over the one space between it and a line-start marker or a table
    pipe; never over a line's indent or a space followed by text (R5-S2)."""
    while True:
        if start > 0 and kinds[start - 1] is not None and text[start - 1] != "\n":
            start -= 1
        elif start > 1 and text[start - 1] in " \t" and kinds[start - 2] in (START, PIPE, CELL):
            start -= 1
        else:
            break
    while True:
        if end < len(text) and kinds[end] is not None and text[end] != "\n":
            end += 1
        elif end + 1 < len(text) and text[end] in " \t" and kinds[end + 1] in (PIPE, CELL):
            end += 1
        else:
            break
    return start, end


def _collapse(text: str) -> tuple[str, list]:
    """The text with each run of whitespace as one space, and for each kept character its index in the original."""
    out, index = [], []
    previous_space = False
    for i, ch in enumerate(text):
        if ch.isspace():
            if previous_space:
                continue
            out.append(" ")
            previous_space = True
        else:
            out.append(ch)
            previous_space = False
        index.append(i)
    return "".join(out), index


def _locate(eligible, quote: str):
    """(segment, start char, end char, match, matches) of the first occurrence: exact, then with whitespace collapsed, then by marks."""
    for segment in eligible.segments:
        at = segment.text.find(quote)
        if at >= 0:
            return segment, at, at + len(quote), "exact", 1
    wanted = _WS.sub(" ", quote.strip())
    if not wanted:
        return None
    for segment in eligible.segments:
        collapsed, index = _collapse(segment.text)
        at = collapsed.find(wanted)
        if at >= 0:
            start = index[at]
            end = index[at + len(wanted) - 1] + 1
            return segment, start, end, "whitespace", 1
    for segment in eligible.segments:                      # SPEC-104 A6: the segment read through the speech note's references
        if "&#" not in segment.text:
            continue
        decoded, starts, ends = decode(segment.text)
        if decoded == segment.text:
            continue
        collapsed, index = _collapse(decoded)
        at = collapsed.find(wanted)
        if at >= 0:
            return segment, starts[index[at]], ends[index[at + len(wanted) - 1]], "decoded", 1
    return _by_marks(eligible, quote)


def _by_marks(eligible, quote: str):
    """Amendment 39's third try: the quote's plain view in a piece of a run's plain view; the first in reading order, with the count."""
    wanted = plain(quote)
    if not wanted:
        return None
    first, count = None, 0
    for segment in eligible.segments:
        kinds, pieces = _view(segment.text)
        for text, index, _cells in pieces:
            at = text.find(wanted)
            while at >= 0:
                count += 1
                if first is None:
                    start, end = _widen(segment.text, kinds, index[at], index[at + len(wanted) - 1] + 1)
                    first = (segment, start, end)
                at = text.find(wanted, at + 1)
    if first is None:
        return None
    return (*first, "marks", count)


def fragment_of(fragments: list, byte_offset: int):
    for fragment in fragments:
        if fragment["start"] <= byte_offset < fragment["end"]:
            return fragment
    return None


def find(eligible, fragments: list, quote: str) -> Found:
    if not isinstance(quote, str) or not quote.strip():
        return Found(False)
    hit = _locate(eligible, quote)
    if hit is None:
        return Found(False)
    segment, start, end, how, count = hit
    lo = segment.byte_lo + len(segment.text[:start].encode("utf-8"))
    hi = segment.byte_lo + len(segment.text[:end].encode("utf-8"))
    fragment = fragment_of(fragments, lo)
    label = (fragment.get("unit") or f"fragment:{fragment['id']}") if fragment else None
    # A sentence stop needs separation from the next token, whether
    # the quote includes it or leaves it just outside the matched range.
    # Otherwise either half of a decimal or dotted date can look complete.
    left = segment.text[:start].rstrip(" \t")
    right = segment.text[end:].lstrip(" \t")
    begins = not left or left[-1] == "\n" or (left[-1] in ".!?" and len(left) < start)
    ends = (not right or right[0] == "\n"
            or (right[0] == "." and (len(right) == 1 or right[1].isspace()))
            or (segment.text[end - 1] in ".!" and segment.text[end].isspace()))
    complete = begins and ends
    return Found(True, label, (lo, hi), segment.text[start:end],
                 fragment.get("anchor") if fragment else None, how, count, complete)


def record(item: dict, result: Found) -> None:
    """The draft fields of amendment 39 on a found item: `quote_match`, and `quote_matches` when the plain quote occurs more than once."""
    if result.found:
        item["quote_match"] = result.match
        if result.match == "marks" and result.matches > 1:
            item["quote_matches"] = result.matches


def counts(items: list) -> dict:
    """`QUOTES_FOUND`'s amendment-39 fields: quotes found by the marks try, and those of them with more than one match."""
    marks = [i for i in items if i.get("quote_found") and i.get("quote_match") == "marks"]
    return {"by_marks": len(marks), "marks_ambiguous": sum(1 for i in marks if i.get("quote_matches", 1) > 1),
            "by_entities": sum(1 for i in items if i.get("quote_found") and i.get("quote_match") == "decoded")}
