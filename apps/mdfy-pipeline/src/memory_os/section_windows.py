"""Find source-backed section candidates against the physical Markdown blocks."""

import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass

from markdown_it import MarkdownIt
from markdown_it.rules_inline import StateInline, escape, newline


WINDOW_CHARACTERS = 60_000
TEXT_DENSE_WINDOW_CHARACTERS = 16_000
TEXT_DENSE_WINDOW_CANDIDATES = 48
_INDENTATION = re.compile(r"[ \t]+")
_FIRST_SPACES = re.compile(r" {0,3}")


class SectionMapError(ValueError):
    def __init__(self, reason: str = "section_map_invalid"):
        super().__init__(reason)
        self.reason = reason


class Rejection(SectionMapError):
    """A discovery answer failed a check: the codes say which check, record, field and rule."""

    def __init__(self, check: str, record: int, field: str, rule: str):
        super().__init__("section_map_invalid")
        self.check, self.record, self.field, self.rule = check, record, field, rule


_BLOCKS = MarkdownIt("commonmark", {"inline_definitions": True}).enable("table")


def _parse_blocks(body: str):
    """Block tokens of a Markdown body and the environment holding its link reference definitions."""
    tokens, env = [], {}
    _BLOCKS.block.parse(body.replace("\x00", "\ufffd"), _BLOCKS, env, tokens)
    return tokens, env


def markdown_blocks(body: str):
    # GFM's table rule changes block boundaries. Its other extensions are inline,
    # except task-list markers, which are already contained in CommonMark lists.
    tokens, _ = _parse_blocks(body)
    return (token for token in tokens if token.level == 0 and token.map)


def _recording(kind, rule):
    """Wrap an inline rule so that a line break it emits at the top level of a parse is recorded."""
    def wrapped(state, silent):
        events = getattr(state, "break_events", None)
        position = state.pos
        matched = rule(state, silent)
        if matched and not silent and events is not None and (kind == "newline" or state.src[position + 1:position + 2] == "\n"):
            events.append((kind, position))
        return matched
    return wrapped


_INLINE = MarkdownIt("commonmark")
_INLINE.inline.ruler.at("newline", _recording("newline", newline))
_INLINE.inline.ruler.at("escape", _recording("escape", escape))


def _inline_neutral_breaks(content: str, env: dict) -> set[int] | None:
    """Offsets in `content` of the LFs that are a top-level soft or hard break made by the line-break rule.

    One inline parse of the whole paragraph. None when the recorded breaks do not match the break tokens.
    """
    state = StateInline(content, _INLINE, env, [])
    state.break_events = events = []
    _INLINE.inline.tokenize(state)
    for rule in _INLINE.inline.ruler2.getRules(""):
        rule(state)
    depth = 0
    neutral = set()
    seen = 0
    for token in state.tokens:
        if token.type in ("softbreak", "hardbreak"):
            if seen >= len(events):
                return None
            kind, position = events[seen]
            seen += 1
            if kind == "newline" and depth == 0:
                neutral.add(position)
        depth += token.nesting
    return neutral if seen == len(events) else None


def _line_is_a_paragraph(line: str) -> bool:
    """The line with its LF, parsed alone, is exactly one paragraph and cannot open a link definition."""
    tokens, _ = _parse_blocks(line)
    top = [token for token in tokens if token.level == 0 and token.map]
    if len(top) != 1 or top[0].type != "paragraph_open":
        return False
    text = line[_FIRST_SPACES.match(line).end():]
    if text.startswith("["):
        end = 1
        while True:
            end = text.find("]", end)
            if end < 0 or text[end - 1] != "\\":
                break
            end += 1
        if end < 0 or text[end + 1:end + 2] == ":":
            return False
    return True


@dataclass(frozen=True)
class EligibleSlice:
    start: int
    end: int
    body_character: int
    body_byte: int
    page: int | None
    text: str


@dataclass(frozen=True)
class Window:
    start: int
    end: int
    positions: tuple[int, ...]


def _thin(cuts, begin, limit, cap, gap):
    """Line candidates among the neutral cuts of a paragraph that starts at `begin` and ends at `limit`.

    The next one is the first cut at least `gap` and at most `cap` characters after the previous
    candidate; failing that, when the rest of the block is longer than `cap`, the last cut within `cap`.
    """
    chosen = []
    previous = begin
    while True:
        index = bisect_left(cuts, previous + gap)
        if index < len(cuts) and cuts[index] <= previous + cap:
            found = cuts[index]
        elif limit - previous > cap:
            index = bisect_right(cuts, previous + cap) - 1
            if index < 0 or cuts[index] <= previous:
                return chosen
            found = cuts[index]
        else:
            return chosen
        chosen.append(found)
        previous = found


def split_window(window: Window, after: int) -> tuple[Window, Window]:
    """Cut a window after its first `after` candidates; every character falls in exactly one part."""
    cut = window.positions[after]
    return (Window(window.start, cut, window.positions[:after]),
            Window(cut, window.end, window.positions[after:]))


class SectionSource:
    def __init__(self, body: str, spans: list[dict], *, paginated: bool = True,
                 heading_starts: dict[int, tuple[int, int]] | None = None):
        self.body = body
        self.raw = body.encode("utf-8")
        self.spans = spans
        self.paginated = paginated
        self.slices = []
        self._block_bytes = {}
        # Physical heading character -> (physical byte, first native character), for an authenticated prefix.
        self._heading_starts = heading_starts or {}
        # Set by `windows()` for native text: long paragraphs, their line candidates, and the block layout
        # that names the cause when a window has no cut.
        self.paragraph_lines = []
        self.line_candidates = frozenset()
        self._layout = ([], [])
        byte = character = stream_end = 0
        previous_page = 0
        last_eligible_end = 0
        gap_is_inline = True
        parts = []
        for span in spans:
            try:
                start, end, eligible = span["start_byte"], span["end_byte"], span["eligible"]
                page = span.get("page")
                gap_before = span.get("gap_before", False)
                excluded_inline = span.get("inline_exclusion", False)
            except (KeyError, TypeError) as error:
                raise SectionMapError() from error
            if (type(start) is not int or type(end) is not int or start != byte
                    or not start < end <= len(self.raw) or type(eligible) is not bool
                    or (paginated and (type(page) is not int or page < max(1, previous_page)))
                    or (not paginated and ("page" in span or gap_before))
                    or type(gap_before) is not bool):
                raise SectionMapError()
            try:
                value = self.raw[start:end].decode("utf-8")
            except UnicodeDecodeError as error:
                raise SectionMapError() from error
            if "inline_exclusion" in span and (excluded_inline is not True or eligible or paginated or
                                               "\n" in value or "\r" in value):
                raise SectionMapError()
            if eligible:
                if self.slices and (gap_before or last_eligible_end != start and not gap_is_inline):
                    parts.append("\n\n")
                    stream_end += 2
                self.slices.append(
                    EligibleSlice(stream_end, stream_end + len(value), character, start, page, value)
                )
                stream_end += len(value)
                parts.append(value)
                last_eligible_end = end
                gap_is_inline = True
            else:
                gap_is_inline = gap_is_inline and excluded_inline
            byte = end
            character += len(value)
            if page is not None:
                previous_page = page
        if byte != len(self.raw):
            raise SectionMapError()
        self.stream = "".join(parts)
        self.starts = tuple(part.start for part in self.slices)
        self.body_starts = tuple(part.body_character for part in self.slices)
        self.byte_starts = tuple(part.body_byte for part in self.slices)
        self.span_ends = tuple(span["end_byte"] for span in spans)

    def _slice_at(self, position: int) -> EligibleSlice | None:
        index = bisect_right(self.starts, position) - 1
        if index >= 0 and position < self.slices[index].end:
            return self.slices[index]
        return None

    def byte_at(self, position: int) -> int:
        if position in self._block_bytes:
            return self._block_bytes[position]
        part = self._slice_at(position)
        if part is None:
            raise SectionMapError()
        return part.body_byte + len(part.text[:position - part.start].encode("utf-8"))

    def position_at_byte(self, offset: int) -> int:
        """Locate a grounded body offset in this projection of the source."""
        index = bisect_right(self.byte_starts, offset) - 1
        if index < 0:
            raise SectionMapError()
        part = self.slices[index]
        position = part.start + len(self.raw[part.body_byte:offset].decode("utf-8"))
        if position >= part.end:
            raise SectionMapError()
        return position

    def source_parts(self, start: int, end: int) -> Iterator[str]:
        first = max(0, bisect_right(self.starts, start) - 1)
        for index in range(first, len(self.slices)):
            part = self.slices[index]
            if part.start >= end:
                break
            if part.end > start:
                yield part.text[max(0, start - part.start):end - part.start]

    def evidence_runs(self, start: int, end: int) -> Iterator[tuple[int, int, int | None, str]]:
        """Yield clipped eligible spans with stream offset, body byte offset and page."""
        first = max(0, bisect_right(self.starts, start) - 1)
        for index in range(first, len(self.slices)):
            part = self.slices[index]
            if part.start >= end:
                break
            left, right = max(start, part.start) - part.start, min(end, part.end) - part.start
            if left < right:
                byte = part.body_byte + len(part.text[:left].encode("utf-8"))
                yield part.start + left, byte, part.page, part.text[left:right]

    def coverage(self, start: int, end: int) -> dict:
        first = bisect_right(self.span_ends, start)
        last = bisect_right(self.span_ends, end - 1)
        eligible_bytes = sum(
            min(end, span["end_byte"]) - max(start, span["start_byte"])
            for span in self.spans[first:last + 1] if span["eligible"]
        )
        pages = {"first_page": self.spans[first]["page"], "last_page": self.spans[last]["page"]} if self.paginated else {}
        return {**pages, "eligible_bytes": eligible_bytes, "local_bytes": end - start - eligible_bytes}

    def _stream_position(self, physical: int) -> int | None:
        index = bisect_right(self.body_starts, physical) - 1
        if index >= 0:
            part = self.slices[index]
            offset = physical - part.body_character
            if offset < len(part.text):
                return part.start + offset
        return None

    def _block_start(self, physical: int) -> int | None:
        if heading := self._heading_starts.get(physical):
            start, native = heading
            position = self._stream_position(native)
            if position is not None:
                self._block_bytes[position] = start
            return position
        position = self._stream_position(physical)
        if position is None:
            index = bisect_right(self.body_starts, physical)
            if index < len(self.slices):
                part = self.slices[index]
                indentation = _INDENTATION.fullmatch(self.body, physical, part.body_character)
                if indentation is not None:
                    position = part.start
                    self._block_bytes[position] = part.body_byte - (part.body_character - physical)
        return position

    def _neutral_cuts(self, physical, lines, tokens, index, env):
        """Stream positions of the line starts of a paragraph that are neutral cuts."""
        first, last = tokens[index].map
        content = tokens[index + 1].content
        feeds = [match.start() for match in re.finditer("\n", content)]
        if len(feeds) != last - first - 1:
            return []
        neutral = _inline_neutral_breaks(content, env)
        cuts = []
        for number, feed in enumerate(feeds):
            if neutral and feed in neutral:
                line = first + 1 + number
                position = self._stream_position(lines[line])
                if position is not None and _line_is_a_paragraph(physical[lines[line]:lines[line + 1]]):
                    cuts.append(position)
        return cuts

    def _block_positions(self, cap):
        # Parse the closing marker as a probe with the same blank-line separation
        # as publication. An unterminated top-level fence or HTML block absorbs it.
        probe = "\n\n<!--/mdfy:probe-->\n\n"
        physical = self.body + probe
        lines = [0]
        for line in physical.split("\n")[:-1]:
            lines.append(lines[-1] + len(line) + 1)
        tokens, env = _parse_blocks(physical)
        top = [number for number, token in enumerate(tokens) if token.level == 0 and token.map]
        last = tokens[top.pop()]
        if (last.type != "html_block" or last.content != "<!--/mdfy:probe-->\n"
                or lines[last.map[0]] != len(self.body) + 2):
            raise SectionMapError()
        candidates = []
        boundaries = set()
        prose = []
        layout = []
        for number in top:
            block = tokens[number]
            start, end = (lines[line] for line in block.map)
            stream_start = self._block_start(start)
            stream_end = self._stream_position(end)
            if stream_start is not None:
                candidates.append(stream_start)
                boundaries.add(stream_start)
                layout.append((stream_start, number))
            if stream_end is not None:
                boundaries.add(stream_end)
            if block.type == "paragraph_open":
                prose.append((start, end))
        if not self.paginated:
            self._layout = (lines, [(start, tokens[number].type, tuple(tokens[number].map)) for start, number in layout])
            self.paragraph_lines = []
            extra = []
            gap = max(1, cap // TEXT_DENSE_WINDOW_CANDIDATES)
            for position, (start, number) in enumerate(layout):
                following = layout[position + 1][0] if position + 1 < len(layout) else len(self.stream)
                # A long block is one at which a window can fail: the next block starts more than a window away.
                if tokens[number].type != "paragraph_open" or following - start <= cap:
                    continue
                cuts = self._neutral_cuts(physical, lines, tokens, number, env)
                chosen = _thin(cuts, start, following, cap, gap)
                extra.extend(chosen)
                first, stop = tokens[number].map
                self.paragraph_lines.append({
                    "stream_start": start, "characters": following - start, "lines": stop - first,
                    "line_cuts": len(cuts), "line_candidates": len(chosen),
                })
            self.line_candidates = frozenset(extra)
            if extra:
                candidates = sorted([*candidates, *extra])
            # A new text section can open only at a physical block start or a line candidate.
            # Ending earlier in trailing whitespace can create a blank final window.
            boundaries = set(candidates)
        return tuple(candidates), tuple(sorted(boundaries)), tuple(prose)

    def _uncut(self, start, cap):
        """The error for a window starting at `start` that has no candidate within `cap` characters."""
        error = SectionMapError("section_map_limit")
        lines, blocks = self._layout
        cause, block, longest = "no_neutral_cut", "paragraph", None
        if blocks:
            index = max(0, bisect_right([row[0] for row in blocks], start) - 1)
            _, kind, (first, stop) = blocks[index]
            block = kind.removesuffix("_open")
            if kind != "paragraph_open":
                cause = "protected_block"
            else:
                row = []
                for line in range(first, stop):
                    position = self._stream_position(lines[line])
                    if position is not None:
                        row.append((position, lines[line + 1] - lines[line] - 1))
                if not any(start < position <= start + cap for position, _ in row):
                    cause = "long_line"
                    longest = max((size for position, size in row if position < start + cap and position + size > start),
                                  default=0)
        error.uncut = {"stream_start": start, "cap": cap, "cause": cause, "block_type": block,
                       **({"longest_line": longest} if cause == "long_line" else {})}
        return error

    def windows(self, cap: int = WINDOW_CHARACTERS) -> Iterator[Window]:
        candidates, boundaries, prose = self._block_positions(cap)
        prose_starts = tuple(start for start, _ in prose)
        start = 0
        while start < len(self.stream):
            end = min(start + cap, len(self.stream))
            if end < len(self.stream):
                boundary = bisect_right(boundaries, end) - 1
                if boundary >= 0 and boundaries[boundary] > start:
                    end = boundaries[boundary]
                elif not self.paginated:
                    raise self._uncut(start, cap)
                else:
                    part = self._slice_at(end)
                    if part is None:
                        raise SectionMapError("section_map_limit")
                    physical = part.body_character + end - part.start
                    index = bisect_right(prose_starts, physical) - 1
                    if index < 0 or not prose[index][0] < physical < prose[index][1]:
                        raise SectionMapError("section_map_limit")
            first = bisect_right(candidates, start)
            last = bisect_right(candidates, end - 1)
            while first < last and not self.stream[start:candidates[first]].strip():
                first += 1
            # Count the window's own starting row along with the internal candidates.
            next_start = first + TEXT_DENSE_WINDOW_CANDIDATES - 1
            if not self.paginated and end - start > TEXT_DENSE_WINDOW_CHARACTERS and next_start < last:
                end = candidates[next_start]
                last = next_start
            yield Window(start, end, (start, *candidates[first:last]))
            start = end
