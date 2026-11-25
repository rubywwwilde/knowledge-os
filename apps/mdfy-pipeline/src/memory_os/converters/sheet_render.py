"""Render spreadsheet cells as addressed Markdown tables, shared by the XLSX and CSV converters.

The renderer receives rows of already-decoded cells and knows nothing of either file format. It writes
tables headed by column letters, cuts them into row blocks and column groups, decides for each sheet whether it
is sent to the text model whole (full form), as a summary with its other rows kept (large form) or kept only,
applies the kept budget, and lays the note out as pieces that carry their eligibility.

A piece's text may hold two placeholders that are filled once the whole note is known: PH, the note prefix
(`mdfy-xlsx-N-`), and MORE, the number of a remainder.
"""

import re
from collections import Counter, deque
from dataclasses import dataclass
from decimal import Decimal
from typing import NamedTuple

import yaml

from ..markdown_escape import escape_block, escape_inline

PH = "\x00"
MORE = "\x02"

MAX_TEXT = 32_767
BLOCK_BYTES = 8192
FULL_FORM_BYTES = 250_000
CELLS_BUDGET = 1_500_000
DRAWING_BUDGET = 300_000
CANDIDATE_CAP = 11 * 1024 * 1024
KEPT_TOTAL = 11 * 1024 * 1024
PICTURE_COST = 160
GROUP_COLUMNS = 64
LONG_CELL = 300
LONG_SHOW = 100
PARAGRAPH = 2000
HEAD_ROWS = 50
TAIL_ROWS = 5
PROFILE_COLUMNS = 256
KEPT_LINE = "*Kept, not sent to the text model*"
LONGEST_OMISSION = "*Not in this note: 9999999 kept rows and 9999999 other kept items of this sheet*"

_LETTERS: dict[int, str] = {}


def letters(number: int) -> str:
    found = _LETTERS.get(number)
    if found is None:
        rest, found = number, ""
        while rest:
            rest, remainder = divmod(rest - 1, 26)
            found = chr(65 + remainder) + found
        _LETTERS[number] = found
    return found


class Cell(NamedTuple):
    """One shown, non-empty cell: its text, class (n number, d date or time, t text, b boolean, e error),
    the comparable key and printed label used by the profile, and its hyperlink target."""

    col: int
    text: str
    cls: str
    key: object
    label: str
    link: str | None


# -- text ----------------------------------------------------------------------------------

_TOKEN = re.compile(r"\\[!-/:-@\[-`{-~]|<br>|[\s\S]")


def table_text(text: str) -> str:
    """Steps 1 to 4 of "Text in a table cell": newlines, tabs, trim, shared escaping, then `<br>`."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").strip(" \n")
    return escape_inline(text).replace("\n", "<br>")


def cut_escaped(text: str, limit: int) -> str:
    """Cut escaped text at a token boundary: never inside an escape or a `<br>`."""
    end = 0
    for token in _TOKEN.finditer(text):
        if token.end() > limit:
            break
        end = token.end()
    return text[:end]


def normalize_block(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ").strip(" \n")


def block_escape(norm: str) -> str:
    """Escape block text: each line with `escape_block`, hard breaks inside a paragraph, one blank line between."""
    paragraphs, current = [], []
    for line in norm.split("\n"):
        if line.strip(" "):
            current.append(escape_block(line))
        elif current:
            paragraphs.append("\\\n".join(current))
            current = []
    if current:
        paragraphs.append("\\\n".join(current))
    return "\n\n".join(paragraphs)


def split_long(ctx, norm: str, link: str | None, prefix_length: int):
    """Return (eligible text, remainder or None) for one paragraph of block text, as "Long text" says."""
    full = block_escape(norm)
    if link:
        linked = f"[{full}]({link})"
        if prefix_length + len(linked) <= PARAGRAPH:
            return linked, None
        ctx.counts["links_dropped"] += 1
    if prefix_length + len(full) <= PARAGRAPH:
        return full, None
    room = PARAGRAPH - 2 - prefix_length
    cut = min(len(norm), room)
    while True:
        head = block_escape(norm[:cut])
        if len(head) <= room or cut <= 1:
            break
        cut = max(1, cut - max(1, (len(head) - room) // 2))
    rest = block_escape(norm[cut:])
    return head + " …", rest or None


def remainder_unit(ctx, rest: str) -> str:
    return f"\n\n<!--{PH}more-{MORE}-->\n{rest}\n<!--{PH}more-{MORE}-end-->"


def header_yaml(pairs) -> str:
    """The note header: one line per top-level key, nested values in flow style."""
    def dump(key, value):
        encoded = yaml.dump({key: value}, Dumper=yaml.SafeDumper, allow_unicode=True, width=float("inf"),
                            default_flow_style=True, sort_keys=False)
        return encoded.strip()[1:-1]
    return "---\n" + "\n".join(dump(key, value) for key, value in pairs) + "\n---\n\n"


# -- context -------------------------------------------------------------------------------


class Ctx:
    """Counters and budgets of one conversion."""

    def __init__(self, kind: str, counters):
        self.kind = kind
        self.counts = Counter()
        for name in counters:
            self.counts[name] = 0
        self.width = len(f"mdfy-{kind}-") + 6 + 1
        self.cells_left = CELLS_BUDGET
        self.candidate_bytes = 0

    def weigh(self, text: str) -> int:
        return len(text.encode()) + text.count(PH) * (self.width - 1)


# -- rows ----------------------------------------------------------------------------------


class RowRec:
    __slots__ = ("rownum", "lines", "sizes", "paras")

    def __init__(self, rownum, lines, paras):
        self.rownum = rownum
        self.lines = lines
        self.sizes = tuple(len(line.encode()) + 1 for line in lines)
        self.paras = paras


def _text_of(cell: Cell) -> str:
    return cell.text


def _rank(key):
    return (0, key) if isinstance(key, Decimal) else (1, key)


def _extend(low, high, cell: Cell):
    """Keep the smallest and largest (rank, label) seen; keys of two kinds never meet in a comparison."""
    entry = (_rank(cell.key), cell.label)
    if low is None:
        return entry, entry
    return (entry if entry[0] < low[0] else low), (entry if entry[0] > high[0] else high)


class ColumnProfile:
    __slots__ = ("first", "filled", "numbers", "dates", "text", "bools", "errors", "nmin", "nmax", "dmin", "dmax",
                 "distinct", "overflow")

    def __init__(self):
        self.first = ""
        self.filled = self.numbers = self.dates = self.text = self.bools = self.errors = 0
        self.nmin = self.nmax = self.dmin = self.dmax = None
        self.distinct = Counter()
        self.overflow = False

    def add(self, cell: Cell) -> None:
        self.filled += 1
        cls = cell.cls
        if cls == "n":
            self.numbers += 1
            self.nmin, self.nmax = _extend(self.nmin, self.nmax, cell)
        elif cls == "t":
            self.text += 1
            value = cell.text.strip(" \t\r\n")
            if len(value) <= 100 and not self.overflow:
                self.distinct[value] += 1
                if len(self.distinct) > 1000:
                    self.overflow = True
                    self.distinct = Counter()
        elif cls == "d":
            self.dates += 1
            self.dmin, self.dmax = _extend(self.dmin, self.dmax, cell)
        elif cls == "b":
            self.bools += 1
        else:
            self.errors += 1


@dataclass
class Area:
    sheet: int
    kept_only: bool
    planned: int
    groups: list  # of AreaGroup


@dataclass
class AreaGroup:
    line: str | None
    header: str
    delim: str
    recs: list


@dataclass
class Content:
    form: str  # full, large, kept, none
    items: list  # note items of the cells part (without its heading)
    eligible_bytes: int
    rows: int
    columns: int
    kept_rows: int


class Accumulator:
    """Take the rows of one worksheet (or CSV table) in order and decide its form."""

    def __init__(self, ctx: Ctx, ordinal: int, columns: list[int], *, classify=None):
        self.ctx = ctx
        self.ordinal = ordinal
        self.columns = columns
        self.groups = [columns[i:i + GROUP_COLUMNS] for i in range(0, len(columns), GROUP_COLUMNS)]
        self.group_of = {col: index // GROUP_COLUMNS for index, col in enumerate(columns)}
        self.profiled = {col: ColumnProfile() for col in columns[:PROFILE_COLUMNS]}
        self.n = 0
        self.first_row = None
        self.last_row = None
        self.rows: list[RowRec] = []
        self.head: list[RowRec] = []
        self.tail: deque = deque(maxlen=TAIL_ROWS)
        self.stored_bytes = 0
        self.first_cells: dict[int, str] = {}
        self.first_rownum = None
        self.first_head_rownum = None
        self.fiftieth = None

    # -- reading rows ----------------------------------------------------------------------

    def _make(self, rownum: int, cells, count: bool = True) -> RowRec:
        ctx = self.ctx
        by_col, paras = {}, []
        for cell in cells:
            text = table_text(cell.text)
            if len(text) <= LONG_CELL:
                by_col[cell.col] = f"[{text}]({cell.link})" if cell.link else text
            else:
                if count:
                    ctx.counts["long_cells"] += 1
                address = f"{letters(cell.col)}{rownum}"
                by_col[cell.col] = cut_escaped(text, LONG_SHOW) + f" … ({address})"
                paras.append((self.group_of[cell.col], address, cell.text, cell.link))
        number = str(rownum)
        lines = tuple("| " + number + " | " + " | ".join([by_col.get(col, "") for col in group]) + " |"
                      for group in self.groups)
        return RowRec(rownum, lines, tuple(paras))

    def _count_long(self, cells) -> None:
        for cell in cells:
            if len(cell.text) > LONG_CELL // 4 and len(table_text(cell.text)) > LONG_CELL:
                self.ctx.counts["long_cells"] += 1

    def add_row(self, rownum: int, cells) -> None:
        ctx = self.ctx
        self.n += 1
        ctx.counts["cells"] += len(cells)
        if self.n == 1:
            self.first_rownum = rownum
            self.first_cells = {cell.col: cell.text for cell in cells}
        else:
            profiled = self.profiled
            for cell in cells:
                profile = profiled.get(cell.col)
                if profile is not None:
                    profile.add(cell)
        self.last_row = rownum
        store = self.stored_bytes <= FULL_FORM_BYTES or ctx.candidate_bytes + self.stored_bytes <= CANDIDATE_CAP
        record = None
        if store or self.n <= HEAD_ROWS:
            record = self._make(rownum, cells)
            if self.n <= HEAD_ROWS:
                self.head.append(record)
                if self.n == HEAD_ROWS:
                    self.fiftieth = rownum
            if store:
                self.rows.append(record)
                self.stored_bytes += sum(record.sizes)
        else:
            self._count_long(cells)
        self.tail.append((rownum, cells, record))

    # -- layout ----------------------------------------------------------------------------

    def _header(self, group_index: int) -> tuple[str, str]:
        columns = self.groups[group_index]
        header = "| # | " + " | ".join(letters(col) for col in columns) + " |"
        return header, "| --- |" + " --- |" * len(columns)

    def _group_line(self, group_index: int) -> str | None:
        if len(self.groups) < 2:
            return None
        group = self.groups[group_index]
        return f"**Columns {letters(group[0])}–{letters(group[-1])}**"

    def _blocks(self, recs, group_index):
        header, delim = self._header(group_index)
        base = len(header) + len(delim) + 2
        blocks, current, paras, size = [], [], [], 0
        for rec in recs:
            if not current:
                size = base
            current.append(rec.lines[group_index])
            size += rec.sizes[group_index]
            paras.extend(p for p in rec.paras if p[0] == group_index)
            if size >= BLOCK_BYTES:
                blocks.append((current, paras))
                current, paras = [], []
        if current:
            blocks.append((current, paras))
        return header, delim, blocks

    def _table_items(self, recs, group_index) -> list:
        items = []
        header, delim, blocks = self._blocks(recs, group_index)
        for lines, paras in blocks:
            items.append(("S", "\n\n", False, self.ordinal))
            items.append(("F", header + "\n" + delim + "\n" + "\n".join(lines), True, self.ordinal))
            for _, address, text, link in paras:
                items.extend(self.ctx_para(f"**{address}** · ", text, link))
        return items

    def ctx_para(self, prefix: str, text: str, link: str | None) -> list:
        head, rest = split_long(self.ctx, normalize_block(text), link, len(prefix))
        items = [("S", "\n\n", False, self.ordinal), ("F", prefix + head, True, self.ordinal)]
        if rest is not None:
            items.append(("U", remainder_unit(self.ctx, rest), self.ordinal))
        return items

    @staticmethod
    def _bytes(items) -> int:
        return sum(len(item[1].encode()) for item in items if item[0] == "F" and item[2])

    def _profile_items(self) -> list:
        ordinal = self.ordinal
        first = self.first_rownum
        shown = self.columns
        rows_text = (f"**Shape** · {self.n} rows with values (rows {first}–{self.last_row}) × {len(shown)} columns "
                     f"({letters(shown[0])}" + (f"–{letters(shown[-1])}" if len(shown) > 1 else "") + ")")
        if self.n > HEAD_ROWS + TAIL_ROWS:
            rows_text += f"; rows {first}–{self.fiftieth} and the last {TAIL_ROWS} below"
        else:
            rows_text += "; all rows below"
        head = ["| Column | First row | Filled | Numbers | Dates | Text | Booleans | Errors | Range | Distinct text | "
                "Most frequent text |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        lines = []
        for col in shown[:PROFILE_COLUMNS]:
            profile = self.profiled[col]
            first_text = self.first_cells.get(col, "").strip(" \t\r\n")[:60]
            ranges = []
            if profile.nmin is not None:
                from .xlsx_values import canonical  # exact values are written in canonical form, only here
                low, high = (item[1] if item[1] is not None else canonical(item[0][1]) for item in
                             (profile.nmin, profile.nmax))
                ranges.append(f"{low[:40]} … {high[:40]}")
            if profile.dmin is not None:
                ranges.append(f"{profile.dmin[1][:40]} … {profile.dmax[1][:40]}")
            if profile.overflow:
                distinct, frequent = "> 1000", ""
            else:
                distinct = str(len(profile.distinct))
                top = sorted(profile.distinct.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
                frequent = "; ".join(f"{value[:40]} ({count})" for value, count in top)
            cells = [letters(col), first_text, str(profile.filled), str(profile.numbers), str(profile.dates),
                     str(profile.text), str(profile.bools), str(profile.errors), "; ".join(ranges), distinct,
                     frequent]
            lines.append("| " + " | ".join([cells[0]] + [table_text(cell) for cell in cells[1:]]) + " |")
        items = [("S", "\n\n", False, ordinal), ("F", rows_text, True, ordinal)]
        block, size = [], 0
        for line in lines + [None]:  # a profile is cut into row blocks like any table, each with its own header
            if line is not None:
                if not block:
                    size = sum(len(h.encode()) + 1 for h in head)
                block.append(line)
                size += len(line.encode()) + 1
            if block and (line is None or size >= BLOCK_BYTES):
                items.extend([("S", "\n\n", False, ordinal), ("F", "\n".join(head + block), True, ordinal)])
                block = []
        if len(shown) > PROFILE_COLUMNS:
            items.extend([("S", "\n\n", False, ordinal),
                          ("F", f"Columns not profiled: {len(shown) - PROFILE_COLUMNS}", True, ordinal)])
        return items

    def _summary_rows(self) -> list[RowRec]:
        tail = []
        for rownum, cells, record in self.tail:
            tail.append(record if record is not None else self._make(rownum, cells, False))
        return self.head + [rec for rec in tail if rec.rownum > self.head[-1].rownum]

    def finish(self) -> Content:
        ctx = self.ctx
        ordinal = self.ordinal
        if self.n == 0:
            return Content("none", [], 0, 0, 0, 0)
        budget = ctx.cells_left
        groups = len(self.groups)
        full = None
        if len(self.rows) == self.n and self.stored_bytes <= FULL_FORM_BYTES:
            items = []
            for gi in range(groups):
                line = self._group_line(gi)
                if line:
                    items.extend([("S", "\n\n", False, ordinal), ("F", line, True, ordinal)])
                items.extend(self._table_items(self.rows, gi))
            if self._bytes(items) <= FULL_FORM_BYTES and self._bytes(items) <= budget:
                full = items
        if full is not None:
            size = self._bytes(full)
            ctx.cells_left = max(0, budget - size)
            return Content("full", full, size, self.n, len(self.columns), 0)
        ctx.candidate_bytes += self.stored_bytes
        rows = self.rows
        large = self._profile_items()
        summary = self._summary_rows()
        line = self._group_line(0)
        if line:
            large.extend([("S", "\n\n", False, ordinal), ("F", line, True, ordinal)])
        large.extend(self._table_items(summary, 0))
        size = self._bytes(large)
        if size <= budget:
            ctx.cells_left = budget - size
            ctx.counts["large_sheets"] += 1
            group_rows = [rows[HEAD_ROWS:self.n - TAIL_ROWS] if self.n > HEAD_ROWS + TAIL_ROWS else []]
            planned = max(0, self.n - HEAD_ROWS - TAIL_ROWS) + (groups - 1) * self.n
            area_groups = []
            for gi in range(groups):
                recs = group_rows[0] if gi == 0 else rows
                header, delim = self._header(gi)
                area_groups.append(AreaGroup(self._group_line(gi), header, delim, recs))
            items = large
            kept_only = False
        else:
            ctx.counts["sheets_not_sent"] += 1
            size = 0
            items = []
            planned = self.n * groups
            area_groups = []
            for gi in range(groups):
                header, delim = self._header(gi)
                area_groups.append(AreaGroup(self._group_line(gi), header, delim, rows))
            kept_only = True
        ctx.counts["rows_not_sent"] += planned
        if planned > 0:
            if kept_only:
                text = "*Cells kept below, not sent to the text model: the workbook's limit was reached*"
            else:
                text = f"*Rows kept below, not sent to the text model: {planned} rows*"
            items = items + [("S", "\n\n", False, ordinal), ("F", text, False, ordinal),
                             ("A", Area(ordinal, kept_only, planned, area_groups), ordinal)]
        return Content("kept" if kept_only else "large", items, size, self.n, len(self.columns), planned)


# -- the note ------------------------------------------------------------------------------


@dataclass
class Placed:
    pieces: list  # (text, eligible, sheet, slot)
    native_bytes: int
    budget: int
    kept_units: int
    omitted_units: int
    rows_omitted: int
    eligible_bytes: int = 0


class Placement:
    """Place the kept units of a whole note under the kept budget, in note order."""

    def __init__(self, ctx: Ctx, items: list, pictures: int):
        self.ctx = ctx
        self.items = items
        self.pictures = pictures

    def run(self) -> Placed:
        ctx = self.ctx
        weigh = ctx.weigh
        has_units = set()
        native = 0
        previous = None
        for item in self.items:
            tag = item[0]
            if tag == "F" or (tag == "S" and previous != "A"):  # the separator after an area is the area's own
                native += weigh(item[1])
            if tag in ("U", "A"):
                has_units.add(item[-1] if tag == "U" else item[2])
            if tag == "A":
                native += 2  # the blank line after the area line: a separator, in N (written only if a row is placed)
            if tag == "O" and item[1] in has_units:  # its separator is the area's blank line after an area
                native += weigh(LONGEST_OMISSION) + (0 if previous == "A" else 2)
            if tag != "P":  # a picture's blank lines are in its 160 bytes: it does not move the separator rules
                previous = tag
        # a sheet's omission line is counted at its longest; an area that places no row leaves its separators written
        # but not counted (two bytes, only when the first row does not fit)
        native += 1  # the final line feed of the body
        budget = max(0, KEPT_TOTAL - native - PICTURE_COST * self.pictures)
        state = {"used": 0, "blocked": False, "units": 0, "omitted": 0, "rows": 0}
        omitted: dict[int, list[int]] = {}
        out = []
        number = 0
        after_area = False
        for item in self.items:
            tag = item[0]
            if tag == "S":
                if not after_area:
                    out.append((item[1], False, item[3], None))
                after_area = False
                continue
            skip_separator = after_area and tag == "O"
            if not (tag == "O" and not (omitted.get(item[1]) and any(omitted[item[1]]))):
                after_area = False  # an omission line that is not written leaves the area's blank line in force
            if tag == "F":
                out.append((item[1], item[2], item[3], None))
            elif tag == "U":
                text, sheet = item[1], item[2]
                if MORE in text:
                    number += 1
                    text = text.replace(MORE, str(number))
                size = weigh(text)
                if not state["blocked"] and state["used"] + size <= budget:
                    state["used"] += size
                    state["units"] += 1
                    out.append((text, False, sheet, None))
                else:
                    state["blocked"] = True
                    state["omitted"] += 1
                    omitted.setdefault(sheet, [0, 0])[1] += 1
            elif tag == "A":
                placed = self._area(item[1], state, budget, omitted)
                if placed:
                    out.append((placed, False, item[2], None))
                    after_area = True  # the area ends with its blank line
            elif tag == "O":
                counts = omitted.get(item[1])
                if counts and (counts[0] or counts[1]):
                    text = (f"*Not in this note: {counts[0]} kept rows and {counts[1]} other kept items "
                            f"of this sheet*")
                    out.append((text if skip_separator else "\n\n" + text, False, item[1], None))
            else:  # "P": a picture slot, filled at render
                out.append(("", False, item[2], ("pic", item[1])))
        rows = sum(counts[0] for counts in omitted.values())
        return Placed(out, native, budget, state["units"], state["omitted"], rows)

    def _area(self, area: Area, state, budget, omitted) -> str:
        ctx = self.ctx
        weigh = ctx.weigh
        sheet = area.sheet
        if ctx.kind == "xlsx":
            start, end = f"<!--{PH}rows-{sheet}-->", f"<!--{PH}rows-{sheet}-end-->"
        else:
            start, end = f"<!--{PH}rows-->", f"<!--{PH}rows-end-->"
        # the two delimiter lines with their line feeds and the blank line after the area (SPEC-019, "Units"); the
        # blank line before the start line is a separator in N
        first_extra = weigh(start) + 1 + weigh(end) + 1 + 1
        parts: list[str] = []
        rows_placed = blocks_started = paras_placed = 0
        total_paras = sum(1 for index, group in enumerate(area.groups) for rec in group.recs
                          for para in rec.paras if para[0] == index)

        def place_paras(paras):
            nonlocal paras_placed
            for _, address, text, link in paras:
                if state["blocked"]:
                    return
                head = block_escape(normalize_block(text))
                if link:
                    head = f"[{head}]({link})"
                unit = f"\n**{address}** · {head}\n"
                size = weigh(unit)
                if state["used"] + size > budget:
                    state["blocked"] = True
                    return
                state["used"] += size
                state["units"] += 1
                paras_placed += 1
                parts.append(unit)

        for gi, group in enumerate(area.groups):
            block_size, block_paras, new_group = 0, [], True
            header_line = group.header + "\n" + group.delim + "\n"
            header_bytes = len(header_line.encode())
            for rec in group.recs:
                if state["blocked"]:
                    break
                extra = first_extra if rows_placed == 0 else 0
                lead = ""
                if new_group and group.line:
                    extra += (1 if rows_placed else 0) + weigh(group.line) + 2
                    lead = ("\n" if rows_placed else "") + group.line + "\n\n"
                new_block = block_size == 0
                block_lead = ""
                if new_block:
                    extra += header_bytes
                    if blocks_started and not (new_group and group.line):
                        extra += 1
                        block_lead = "\n"
                size = rec.sizes[gi] + extra
                if state["used"] + size > budget:
                    state["blocked"] = True
                    break
                state["used"] += size
                state["units"] += 1
                rows_placed += 1
                if new_block:
                    blocks_started += 1
                    block_size = len(header_line.encode())
                parts.append(lead + (block_lead + header_line if new_block else "") + rec.lines[gi] + "\n")
                block_size += rec.sizes[gi]
                block_paras.extend(p for p in rec.paras if p[0] == gi)
                new_group = False
                if block_size >= BLOCK_BYTES:
                    place_paras(block_paras)
                    block_size, block_paras = 0, []
            if block_paras and not state["blocked"]:
                place_paras(block_paras)
            if state["blocked"]:
                break
        skipped_rows = area.planned - rows_placed
        skipped_paras = max(0, total_paras - paras_placed)
        if skipped_rows or skipped_paras:
            counts = omitted.setdefault(sheet, [0, 0])
            counts[0] += skipped_rows
            counts[1] += skipped_paras
            state["omitted"] += skipped_rows + skipped_paras
            state["blocked"] = True
        if not rows_placed:
            return ""
        return "\n\n" + start + "\n" + "".join(parts) + end + "\n\n"


def fill_prefix(text: str, prefix: str) -> str:
    return text.replace(PH, prefix)


def build_body(pieces: list, kind: str, *, sheets: bool):
    """Choose the prefix, fill it, and lay the pieces out as a body with its spans.

    `pieces` are (text, eligible, sheet, reading number or None). The prefix `mdfy-<kind>-N-` uses the smallest N
    found in no native piece and no reading. Returns (body, spans, reading ranges, prefix).
    """
    used_pattern = re.compile(rf"mdfy-{kind}-([0-9]{{1,9}})-")
    used = set()
    for text, _, _, _ in pieces:
        for found in used_pattern.finditer(text):
            used.add(int(found.group(1)))
    number = 0
    while number in used:
        number += 1
    prefix = f"mdfy-{kind}-{number}-"
    parts, spans, ranges = [], [], {}
    offset = 0
    for text, eligible, sheet, reading in pieces:
        text = text.replace(PH, prefix)
        if not text:
            continue
        end = offset + len(text.encode())
        if reading is not None:
            ranges[reading] = (offset, end)
        if spans and spans[-1].get("sheet") == (sheet if sheets else None) and spans[-1]["eligible"] == eligible:
            spans[-1]["end_byte"] = end
        else:
            span = {"start_byte": offset, "end_byte": end, "eligible": eligible}
            if sheets:
                span["sheet"] = sheet
            spans.append(span)
        parts.append(text)
        offset = end
    return "".join(parts), spans, ranges, prefix, number
