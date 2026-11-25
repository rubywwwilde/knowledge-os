"""Escape source text so it cannot add Markdown, HTML or Obsidian structure to a note.

Self-contained (standard library only) and shared by the converters that write native text into a note.
`escape_inline` is for text inside a line; `escape_block` is for text that can start a line.

Both can return a map (`with_map=True`): `map[i]` is the offset in the escaped text where source character
`i` begins, including the backslash placed before it; a removed character (leading whitespace) has zero width
and maps to the offset of what follows; `map[len(text)]` is the length of the escaped text. So the escaped text of
the source range `[a, b)` is `escaped[map[a]:map[b]]`.

Decoding (remove each backslash that precedes an ASCII punctuation character, left to right) recovers the source,
except for leading whitespace removed by `escape_block`.
"""

import re

_INLINE_MARKUP = re.compile(r"[\\`*_\[\]<$~|&]")
_DOUBLED = re.compile(r"%{2,}|={2,}")  # Obsidian comments `%%` and highlights `==`
_BLOCK_START = re.compile(r"(#|>|[-+=]|(\d{1,9})(?=[.)]))")


def _positions(text: str, block: bool) -> set[int]:
    """The offsets of the characters that get a backslash."""
    marked = {found.start() for found in _INLINE_MARKUP.finditer(text)}
    for found in _DOUBLED.finditer(text):
        marked.update(range(found.start(), found.end()))
    for index, character in enumerate(text):
        # An Obsidian tag: `#` at a start or after whitespace, then something that is neither a space nor `#`.
        # Also the first `#` of a run that ends its line (only spaces or tabs after it): a heading's closing run.
        if character == "#" and (index == 0 or text[index - 1].isspace()):
            following = text[index + 1] if index + 1 < len(text) else ""
            stop = index + 1
            while stop < len(text) and text[stop] not in "\r\n":   # the rest of the line: it ends at LF or CR
                stop += 1
            rest = text[index + 1:stop].lstrip("#").strip(" \t")
            if (following and not following.isspace() and following != "#") or not rest:
                marked.add(index)
        # The neighbours of a converter's stand-in U+FFFC: they could join a generated `[...]`.
        if character in "!^" and text[index + 1:index + 2] == "\ufffc":
            marked.add(index)
        if character in "(:" and index > 0 and text[index - 1] == "\ufffc":
            marked.add(index)
        # An Obsidian block id: `^id` at a start or after whitespace (`2^3` and `x^2` stay).
        if (character == "^" and (index == 0 or text[index - 1].isspace()) and index + 1 < len(text)
                and (text[index + 1].isalnum() or text[index + 1] == "-")):
            marked.add(index)
    if block:
        # A line starts at the text's start and after every LF and every CR (a CR LF pair then holds one more,
        # empty, line between its two characters, which never starts with a marker).
        starts = [0] + [index + 1 for index, character in enumerate(text) if character in "\r\n"]
        for start in starts:
            offset = start
            while offset < len(text) and text[offset] in " \t":
                offset += 1
            found = _BLOCK_START.match(text, offset)
            if found:
                marked.add(found.end() if found.group(2) else offset)  # a number stays, its `.` or `)` is escaped
    return marked


def _escape(text: str, block: bool, with_map: bool):
    marked = _positions(text, block)
    out: list[str] = []
    offsets: list[int] = []
    length = 0
    at_line_start = True
    for index, character in enumerate(text):
        if block and at_line_start and character in " \t":
            offsets.append(length)  # removed: no native line may start indented (that would be a code block)
            continue
        at_line_start = character in "\r\n"
        offsets.append(length)
        if index in marked:
            out.append("\\")
            length += 1
        out.append(character)
        length += 1
    offsets.append(length)
    escaped = "".join(out)
    return (escaped, offsets) if with_map else escaped


def escape_inline(text: str, *, with_map: bool = False):
    """Backslash-escape what could open emphasis, links, wikilinks, math, code, HTML, a table cell, an Obsidian
    comment (`%%`), highlight (`==`), tag (`#word`) or block id (`^id`)."""
    return _escape(text, False, with_map)


def escape_block(text: str, *, with_map: bool = False):
    """As `escape_inline`, and also whatever would start a heading, quote, list, rule or fence at a line start.

    Leading spaces and tabs of every line are removed, so no indented code block can arise.
    """
    return _escape(text, True, with_map)
