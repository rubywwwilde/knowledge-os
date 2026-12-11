"""Read a CSV file into addressed Markdown tables: decoding, dialect and records, with limits.

The same renderer that writes a worksheet writes the one table of a CSV (`sheet_render`). Nothing is guessed from
a file name; the decoding order, the delimiter rule and the record rules are the specification's.
"""

import re
from collections import Counter
from datetime import datetime
from decimal import Decimal
from typing import NamedTuple

from .text_decoding import ALIAS, NOT_TEXT, DecodeRefusal, SettingInvalid, decode_text, weighing_facts
from .sheet_render import MAX_TEXT, Accumulator, Cell, Ctx, Placement, build_body, header_yaml

READER = "csv-rfc4180/1"
MEDIA_TYPE = "text/csv"
SETTING = ALIAS  # the CSV name of the one setting stays an alias (SPEC-023)
MAX_FIELD = 1_048_576
MAX_COLUMNS = 16_384
MAX_FIELDS = 5_000_000
SAMPLE_BYTES = 1024 * 1024
SAMPLE_RECORDS = 100
COUNTERS = ("rows", "columns", "cells", "ragged_rows", "quote_irregular", "controls_removed", "long_cells",
            "texts_cut", "large_sheets", "sheets_not_sent", "rows_not_sent", "rows_omitted")
DELIMITERS = (";", ",", "\t", "|")  # in the order that settles a full tie: the semicolon first
LABELS = {",": "comma", ";": "semicolon", "\t": "tab", "|": "pipe"}
BINARY = (b"\x89PNG", b"\xff\xd8\xff", b"GIF8", b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\x1f\x8b",
          b"\x7fELF", bytes.fromhex("d0cf11e0a1b11ae1"))
_CONTROL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x80-\x9f]")
# a decimal-comma number: a sign, digits and the three group separators (space, no-break space, narrow no-break
# space) before a comma and its decimals, as `1 234,50` (SPEC-019, "Dialect and parsing")
_DECIMAL_COMMA = re.compile("[+-]?[0-9][0-9 \u00a0\u202f]*,[0-9]+")
_RUN = re.compile(r"[\r\n]+")  # a class, not an alternation: no backtracking state per line break


class CsvError(Exception):
    """An anticipated refusal: args[0] is the stable reason."""

    def __init__(self, reason: str, *, check: str | None = None, limit: str | None = None):
        super().__init__(reason)
        self.check = check
        self.limit = limit


class NoteInvalid(Exception):
    """A saved note cannot be re-derived from the source."""


class Decoded(NamedTuple):
    text: str
    encoding: str
    controls: int
    basis: str = "valid_utf8"


def decode(data: bytes, event=None) -> Decoded:
    """Admission rows 1 to 7: empty, binary, the shared decoding of `text_decoding`, controls.

    The byte-order marks, the NUL rule, strict UTF-8 and the fallback to a Windows encoding are SPEC-023's table;
    this function only gives each refusal its CSV reason. `event` reports the weighing of the two Windows readings."""
    if not data:
        raise CsvError("empty_source")
    bare = data[3:] if data.startswith(b"\xef\xbb\xbf") else data
    if bare.startswith(BINARY):
        raise CsvError("csv_not_text")
    try:
        decoded = decode_text(data)
    except DecodeRefusal as error:
        if event is not None and error.weighed is not None:
            event(9, "ENCODING_WEIGHED", **weighing_facts(error.weighed))
        raise CsvError("csv_not_text" if error.args[0] == NOT_TEXT else "csv_encoding_unsupported",
                       check=error.check) from None
    except SettingInvalid:
        raise CsvError("csv_setting_invalid") from None
    if event is not None and decoded.weighed is not None:
        event(9, "ENCODING_WEIGHED", **weighing_facts(decoded.weighed, decoded))
    text, removed = _CONTROL.subn("", decoded.text)
    return Decoded(text, decoded.encoding, removed, decoded.basis)


class Dialect(NamedTuple):
    delimiter: str | None
    label: str
    sep_line: bool
    start: int
    sampled: int
    score: int
    width: int


def records(text: str, delimiter: str | None, start: int = 0, strict: bool = True, tally: list | None = None,
            max_fields: int | None = None):
    """Yield (ordinal, fields, irregular) for each non-empty-line record; empty lines keep their ordinal. With
    `tally`, its first item ends as the number of records parsed, empty lines included. With `max_fields` a record
    wider than that is refused as it is built; the dialect trials pass none, since their sample is bounded and a
    wrong delimiter splits one field into many."""
    length = len(text)
    position = start
    ordinal = 0
    unquoted = re.compile(rf"[^{re.escape(delimiter)}\r\n]*" if delimiter else r"[^\r\n]*")
    while position < length:
        if text[position] in "\r\n":
            found = _RUN.match(text, position)
            run = found.group()
            ordinal += run.count("\n") + run.count("\r") - run.count("\r\n")
            if tally is not None:
                tally[0] = ordinal
            position = found.end()
            continue
        ordinal += 1
        if tally is not None:
            tally[0] = ordinal
        fields = []
        irregular = False
        while True:
            if position < length and text[position] == '"':
                pieces = []
                index = position + 1
                while True:
                    end = text.find('"', index)
                    if end < 0:
                        if strict:
                            raise CsvError("csv_malformed", check="quote")
                        return
                    pieces.append(text[index:end])
                    if text.startswith('""', end):
                        pieces.append('"')
                        index = end + 2
                        continue
                    index = end + 1
                    break
                value = "".join(pieces)
                found = unquoted.match(text, index)
                tail = found.group()
                position = found.end()
                if tail:
                    value += tail
                    irregular = True
            else:
                found = unquoted.match(text, position)
                value = found.group()
                position = found.end()
            fields.append(value)
            # The width is bounded as the fields arrive: a record of a million delimiters is refused before its
            # fields are all held in memory.
            if max_fields is not None and len(fields) > max_fields:
                raise CsvError("csv_limit", limit="columns")
            if delimiter and position < length and text[position] == delimiter:
                position += 1
                continue
            break
        if position < length:
            position += 2 if text.startswith("\r\n", position) else 1
        yield ordinal, fields, irregular


def _decimal_comma(field: str) -> bool:
    return _DECIMAL_COMMA.fullmatch(field.strip(" \t\r\n")) is not None


def choose_dialect(text: str) -> Dialect:
    """The `sep=` line, else the delimiter whose first 100 records agree best on a width of two or more.

    The comma is set aside when another candidate's fields hold decimal-comma numbers in at least half of its
    sampled records: a file saved where the comma is the decimal separator uses `;` between fields. Among the
    candidates left, the highest score wins, then the larger width, then the order semicolon, comma, tab, pipe."""
    end = len(text)
    for index, char in enumerate(text[:8]):
        if char in "\r\n":
            end = index
            break
    first = text[:end]
    if len(first) == 5 and first.startswith("sep=") and first[4] not in '"\r\n':
        start = end + (2 if text.startswith("\r\n", end) else 1 if end < len(text) else 0)
        delimiter = first[4]
        return Dialect(delimiter, LABELS.get(delimiter, "other"), True, start, 0, 0, 0)
    sample = text[:SAMPLE_BYTES]
    sampled = 0
    candidates = {}  # delimiter -> (score, width, decimal commas in at least half of its records)
    for delimiter in DELIMITERS:
        widths = Counter()
        count = decimal = 0
        for _, fields, _ in records(sample, delimiter, 0, strict=False):
            if not any(field.strip(" \t\r\n") for field in fields):
                continue
            widths[len(fields)] += 1
            count += 1
            decimal += any(_decimal_comma(field) for field in fields)
            if count >= SAMPLE_RECORDS:
                break
        sampled = max(sampled, count)
        if not widths:
            continue
        width = max(widths, key=lambda w: (widths[w], w))
        if width >= 2:
            candidates[delimiter] = (widths[width], width, 2 * decimal >= count)
    if "," in candidates and any(found[2] for delimiter, found in candidates.items() if delimiter != ","):
        del candidates[","]
    if not candidates:
        return Dialect(None, "none", False, 0, sampled, 0, 0)
    delimiter = max(candidates, key=lambda d: (candidates[d][0], candidates[d][1], -DELIMITERS.index(d)))
    score, width, _ = candidates[delimiter]
    return Dialect(delimiter, LABELS[delimiter], False, 0, sampled, score, width)


# -- classification for the profile --------------------------------------------------------

_NUMBER = re.compile(r"[+-]?[0-9]+(?:[.,][0-9]+)?")
_ISO = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?: ([0-9]{2}):([0-9]{2})(?::([0-9]{2}))?)?")
_DOTTED = re.compile(r"([0-9]{2})\.([0-9]{2})\.([0-9]{4})")


def classify(text: str):
    """(class, key, label) of a CSV field: number, date or text."""
    value = text.strip(" \t\r\n")
    if _NUMBER.fullmatch(value):
        return "n", Decimal(value.replace(",", ".")), value
    found = _ISO.fullmatch(value)
    if found:
        year, month, day, hour, minute, second = (int(part) if part else 0 for part in found.groups())
        try:
            datetime(year, month, day, hour, minute, second)
        except ValueError:
            return "t", None, ""
        return "d", (year, month, day, hour, minute, second), value
    found = _DOTTED.fullmatch(value)
    if found:
        day, month, year = (int(part) for part in found.groups())
        try:
            datetime(year, month, day)
        except ValueError:
            return "t", None, ""
        return "d", (year, month, day, 0, 0, 0), value
    return "t", None, ""


# -- the native layer ----------------------------------------------------------------------


class CsvNative(NamedTuple):
    ctx: Ctx
    decoded: Decoded
    dialect: Dialect
    placed: object
    size: int


class Admission(NamedTuple):
    decoded: Decoded
    dialect: Dialect
    columns: list[int]
    max_width: int
    record_count: int
    rows: int
    ragged_rows: int
    irregular: int
    size: int


def admit(data: bytes, event) -> Admission:
    """Validate the entire input and compute its source census before display normalization."""
    decoded = decode(data, event)
    event(9, "CSV_DECODED", encoding=decoded.encoding, bytes=len(data), characters=len(decoded.text),
          controls_removed=decoded.controls, basis=decoded.basis)
    text = decoded.text
    dialect = choose_dialect(text)
    event(9, "CSV_DIALECT_CHOSEN", delimiter=dialect.label, sep_line=int(dialect.sep_line),
          records_sampled=dialect.sampled, score=dialect.score, width=dialect.width)

    columns: set[int] = set()
    widths: Counter = Counter()
    rows = fields_total = irregular_records = 0
    tally = [0]
    for _, fields, irregular in records(text, dialect.delimiter, dialect.start, tally=tally,
                                        max_fields=MAX_COLUMNS):
        if len(fields) > MAX_COLUMNS:
            raise CsvError("csv_limit", limit="columns")
        # A field's length is checked before a row of white space is passed over: such a row is no record, but the
        # bytes it holds are still read, so the limit must hold for them too.
        for field in fields:
            if len(field) > MAX_FIELD:
                raise CsvError("csv_limit", limit="field")
        if not any(field.strip(" \t\r\n") for field in fields):
            continue
        rows += 1
        fields_total += len(fields)
        if fields_total > MAX_FIELDS:
            raise CsvError("csv_limit", limit="cells")
        widths[len(fields)] += 1
        irregular_records += irregular
        for index, field in enumerate(fields, 1):
            if field.strip(" \t\r\n"):
                columns.add(index)
    if rows == 0:
        raise CsvError("empty_source")
    mode = max(widths, key=lambda w: (widths[w], w))
    return Admission(decoded, dialect, sorted(columns), max(widths), tally[0], rows,
                     rows - widths[mode], irregular_records, len(data))


def data_rows(admission):
    for ordinal, fields, _ in records(admission.decoded.text, admission.dialect.delimiter, admission.dialect.start):
        if any(field.strip(" \t\r\n") for field in fields):
            yield ordinal, fields


def place_rows(admission, rows, event) -> CsvNative:
    """Lay out addressed fields, whether the source parser or a verified adapter supplied them."""
    ctx = Ctx("csv", COUNTERS)
    ctx.counts.update(controls_removed=admission.decoded.controls, ragged_rows=admission.ragged_rows,
                      quote_irregular=admission.irregular, rows=admission.rows)
    columns = admission.columns

    accumulator = Accumulator(ctx, 1, columns)
    for ordinal, fields in rows:
        cells = []
        for index, field in enumerate(fields, 1):
            if not field.strip(" \t\r\n"):
                continue
            label_text = field
            if len(field) > MAX_TEXT:
                label_text = field[:MAX_TEXT] + " …"
                ctx.counts["texts_cut"] += 1
            cls, key, label = classify(label_text)
            cells.append(Cell(index, label_text, cls, key, label, None))
        accumulator.add_row(ordinal, cells)
    content = accumulator.finish()
    ctx.counts["columns"] = len(columns)
    items = list(content.items)
    if items and items[0][0] == "S":
        items = items[1:]
    items.append(("O", 1))
    event(9, "CSV_PARSED", records=admission.record_count, rows=admission.rows, columns=len(columns),
          cells=ctx.counts["cells"], ragged_rows=admission.ragged_rows, quote_irregular=admission.irregular,
          form=content.form)
    placed = Placement(ctx, items, 0).run()
    ctx.counts["rows_omitted"] = placed.rows_omitted
    event(9, "CSV_KEPT_BUDGET", budget=placed.budget, native_bytes=placed.native_bytes,
          kept_units=placed.kept_units, omitted_units=placed.omitted_units)
    return CsvNative(ctx, admission.decoded, admission.dialect, placed, admission.size)


def read_native(data: bytes, event) -> CsvNative:
    admission = admit(data, event)
    return place_rows(admission, data_rows(admission), event)


class Rendered(NamedTuple):
    body: str
    spans: list
    summary: dict
    prefix: str
    eligible_bytes: int
    placed: object


def render(native: CsvNative) -> Rendered:
    pieces = list(native.placed.pieces)
    if not (pieces and pieces[-1][0].endswith("\n")):
        pieces.append(("\n", False, 1, None))
    body, spans, _, prefix, number = build_body(pieces, "csv", sheets=False)
    if number > 999_999:
        raise CsvError("csv_limit", limit="prefix")
    summary = {key: native.ctx.counts[key] for key in COUNTERS}
    eligible = sum(span["end_byte"] - span["start_byte"] for span in spans if span["eligible"])
    return Rendered(body, spans, summary, prefix, eligible, native.placed)


def render_note(native: CsvNative, rendered: Rendered, sha256: str, *, reader: str = READER) -> str:
    dialect = native.dialect
    pairs = [("kind", "csv"), ("media_type", MEDIA_TYPE), ("sha256", sha256), ("size_bytes", native.size),
             ("converter", reader), ("source_encoding", native.decoded.encoding),
             ("csv_dialect", {"delimiter": dialect.label, "sep_line": dialect.sep_line}),
             ("csv_census", rendered.summary)]
    return header_yaml(pairs) + rendered.body
