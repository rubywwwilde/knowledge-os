"""Escape source text so it cannot add Markdown, HTML or Obsidian structure to a note.

Self-contained (standard library only) and shared by the converters that write native text into a note.
`escape_inline` is for text inside a line; `escape_block` is for text that can start a line.

Both can return a map (`with_map=True`): `map[i]` is the offset in the escaped text where source character
`i` begins, including the backslash placed before it; a removed character (leading whitespace) has zero width
and maps to the offset of what follows; `map[len(text)]` is the length of the escaped text. So the escaped text of
the source range `[a, b)` is `escaped[map[a]:map[b]]`. The map is a compact sequence: it holds only the escape
points and the removed runs, not one number per character.

Decoding (remove each backslash that precedes an ASCII punctuation character, left to right) recovers the source,
except for leading whitespace removed by `escape_block`.

The work is done by compiled regular expressions: no per-character Python objects are built, so memory stays a
small multiple of the text's size.
"""

import re
from array import array
from bisect import bisect_left, bisect_right
from collections.abc import Sequence

_INLINE = (
    r"[\\`*_\[\]<$~|&]"                  # emphasis, code, links and wikilinks, HTML, math, strike, cells, entities
    r"|%(?=%)|(?<=%)%"                    # Obsidian comment `%%`: every `%` of a run of two or more
    r"|=(?==)|(?<==)="                    # Obsidian highlight `==`: every `=` of a run of two or more
    r"|(?<![^\s])#(?=[^\s#]|#*[ \t]*(?:$|\r))"  # Obsidian tag, and a heading's closing `#` run (ends at LF, CR or the end)
    r"|(?<![^\s])\^(?=[^\W_]|-)"          # Obsidian block id: `^` at a start or after whitespace, then a letter, digit or `-`
    "|[!^](?=\ufffc)|(?<=\ufffc)[(:]"       # the neighbours of a converter's stand-in U+FFFC: they could join a generated `[...]`
)
# A line starts at the text's start, after an LF and after a CR (CommonMark ends a line at either; CR LF is one end).
_LINE_START = r"(?:^|(?<=\r))"
_BLOCK = (
    rf"|{_LINE_START}[#>\-+=]"             # a heading, quote, list, setext or rule marker at a line start
    + "".join(rf"|(?<=^\d{{{width}}})[.)]|(?<=\r\d{{{width}}})[.)]" for width in range(1, 10))  # the `.` or `)` of a leading number
)
_ESCAPE_INLINE = re.compile(_INLINE, re.MULTILINE)
_ESCAPE_BLOCK = re.compile(_INLINE + _BLOCK, re.MULTILINE)
_LEADING = re.compile(_LINE_START + r"[ \t]+", re.MULTILINE)
_BACKSLASH_BEFORE = "\\\\\\g<0>"
# Two neighbours that neither depend on the character before nor on the one after them (always-escaped
# characters and letters): a text can be cut between them and the halves escaped separately.
_SAFE_CUT = re.compile(r"[\\`*_\[\]<$~|&A-Za-z]{2}")
CHUNK = 1 << 16


class OffsetMap(Sequence):
    """The offsets of `escape_*(..., with_map=True)`, derived on demand from the escape points and removed runs."""

    def __init__(self, length: int, escapes: array, starts: array, ends: array):
        self._length = length          # the source text's length
        self._escapes = escapes        # offsets, in the text without its leading whitespace, of each escaped character
        self._starts = starts          # source offsets where a removed run starts
        self._ends = ends              # and where it ends (exclusive)
        self._removed = array("I")     # characters removed before each run
        total = 0
        for start, end in zip(starts, ends):
            self._removed.append(total)
            total += end - start
        self._total = total

    def __len__(self) -> int:
        return self._length + 1

    def __getitem__(self, index):
        if isinstance(index, slice):
            return [self[position] for position in range(*index.indices(len(self)))]
        if index < 0:
            index += len(self)
        if not 0 <= index <= self._length:
            raise IndexError(index)
        run = bisect_right(self._starts, index) - 1          # the last removed run starting at or before `index`
        removed = 0
        if run >= 0:
            removed = self._removed[run] + min(index, self._ends[run]) - self._starts[run]
        kept = index - removed                               # the character's offset once whitespace is removed
        return kept + bisect_left(self._escapes, kept)       # plus the backslashes placed before it

    def __eq__(self, other):
        return isinstance(other, Sequence) and len(self) == len(other) and all(a == b for a, b in zip(self, other))

    __hash__ = None


def _substitute(pattern, text: str) -> str:
    """`pattern.sub`, done in chunks cut at safe places, so that its list of pieces stays small."""
    if len(text) <= 2 * CHUNK:
        return pattern.sub(_BACKSLASH_BEFORE, text)
    chunks, start = [], 0
    while len(text) - start > 2 * CHUNK:
        cut = _SAFE_CUT.search(text, start + CHUNK, start + 2 * CHUNK)
        if cut is None:
            break
        chunks.append(pattern.sub(_BACKSLASH_BEFORE, text[start:cut.start() + 1]))
        start = cut.start() + 1
    chunks.append(pattern.sub(_BACKSLASH_BEFORE, text[start:] if start else text))
    return "".join(chunks)


def _escape(text: str, block: bool, with_map: bool):
    pattern = _ESCAPE_BLOCK if block else _ESCAPE_INLINE
    starts, ends = array("I"), array("I")
    if block and ("\t" in text or " " in text):
        for found in _LEADING.finditer(text) if with_map else ():
            starts.append(found.start())
            ends.append(found.end())
        text_kept = _LEADING.sub("", text)  # no native line may start indented: that would be a code block
    else:
        text_kept = text
    escaped = _substitute(pattern, text_kept)
    if not with_map:
        return escaped
    escapes = array("I", (found.start() for found in pattern.finditer(text_kept)))
    return escaped, OffsetMap(len(text), escapes, starts, ends)


def escape_inline(text: str, *, with_map: bool = False):
    """Backslash-escape what could open emphasis, links, wikilinks, math, code, HTML, a table cell, an Obsidian
    comment (`%%`), highlight (`==`), tag (`#word`) or block id (`^id`)."""
    return _escape(text, False, with_map)


def escape_block(text: str, *, with_map: bool = False):
    """As `escape_inline`, and also whatever would start a heading, quote, list, rule or fence at a line start.

    Leading spaces and tabs of every line are removed, so no indented code block can arise. A line ends at LF,
    at CR and at CR LF; line ends are kept as they are.
    """
    return _escape(text, True, with_map)
