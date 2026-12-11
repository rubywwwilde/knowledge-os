"""Verify the pinned CSV backend's canonical transport and the addressed display it owns."""

import csv
import hashlib
import io
import re
from dataclasses import dataclass

from . import csv_table
from .sheet_render import letters


PINNED = {"docling": "2.99.0", "docling-core": "2.82.0", "transformers": "5.8.1", "tokenizers": "0.22.2",
          "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08",
          "chunk_max_tokens": 512}
RESOURCE_FETCH = {"local": False, "remote": False, "images": False}
TRANSPORT_LIMIT = 1024 * 1024


class ScopeLimit(ValueError):
    def __init__(self, category, observed):
        super().__init__("comparison_csv_scope_limit")
        self.category, self.observed = category, observed


class Invalid(ValueError):
    """A worker protocol, cell or block verification failure with a stable reason."""


def _limit(category, observed, maximum):
    if observed > maximum:
        raise ScopeLimit(category, observed)


@dataclass
class Transport:
    data: bytes
    rows: list
    header: list

    @property
    def shape(self):
        return [len(self.rows) + 1, len(self.header)]

    @property
    def digest(self):
        return hashlib.sha256(self.data).hexdigest()


def transport(admission, input_limit):
    """Check padded dimensions first, then preflight the exact serialized UTF-8 size row by row."""
    _limit("input_bytes", admission.size, input_limit)
    _limit("records", admission.rows, 256)
    _limit("columns", admission.max_width, 64)
    width = admission.max_width + 1
    _limit("positions", (admission.rows + 1) * width, 4096)
    header = ['record "id"', *(letters(column) for column in range(1, width))]
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, quoting=csv.QUOTE_ALL, lineterminator="\r\n")
    size = 0

    def write(fields):
        nonlocal size
        # All positions have two quotes. The separators are width-1 commas and two CRLF bytes.
        size += 3 * width + 1
        for field in fields:
            _limit("field_chars", len(field), 32767)
            size += len(field.encode("utf-8")) + field.count('"')
        _limit("transport_bytes", size, TRANSPORT_LIMIT)
        writer.writerow([*fields, *([""] * (width - len(fields)))])

    write(header)
    rows = []
    for ordinal, fields in csv_table.data_rows(admission):
        write([str(ordinal), *fields])
        rows.append((ordinal, fields))
    return Transport(stream.getvalue().encode("utf-8"), rows, header)


def require_full(native):
    if native.ctx.counts["large_sheets"] or native.ctx.counts["sheets_not_sent"]:
        raise ScopeLimit("form", "large" if native.ctx.counts["large_sheets"] else "kept")
    _limit("kept_units", native.placed.kept_units, 0)
    _limit("omitted_units", native.placed.omitted_units, 0)


def recover(reply, wire):
    """Check every worker address and span against the verified source, including generated padding."""
    metrics = reply["metrics"]
    if (reply["versions"] != PINNED or metrics.get("transport_sha256") != wire.digest
            or metrics.get("resource_fetch") != RESOURCE_FETCH or len(reply["items"]) != 1):
        raise Invalid("comparison_reply_invalid")
    table = reply["items"][0]
    if (not isinstance(table, dict) or table.get("kind") != "table"
            or table.get("id") != "#/tables/0" or not isinstance(table.get("cells"), list)):
        raise Invalid("comparison_reply_invalid")
    shape = table.get("shape")
    if not isinstance(shape, list) or len(shape) != 2 or any(type(n) is not int for n in shape):
        raise Invalid("comparison_reply_invalid")
    height, width = wire.shape
    if shape != wire.shape or len(table["cells"]) != height * width:
        raise Invalid("comparison_csv_cell_mismatch")
    actual = {}
    for cell in table["cells"]:
        if (not isinstance(cell, dict) or not isinstance(cell.get("text"), str)
                or type(cell.get("header")) is not bool or any(type(cell.get(key)) is not int
                    for key in ("row", "column", "end_row", "end_column", "row_span", "column_span"))):
            raise Invalid("comparison_reply_invalid")
        row, col = cell["row"], cell["column"]
        if (not 0 <= row < height or not 0 <= col < width or (row, col) in actual
                or cell["header"] != (row == 0) or cell["end_row"] != row + 1 or cell["end_column"] != col + 1
                or cell["row_span"] != 1 or cell["column_span"] != 1):
            raise Invalid("comparison_csv_cell_mismatch")
        actual[row, col] = cell["text"]
    if [actual[0, col] for col in range(width)] != wire.header:
        raise Invalid("comparison_csv_cell_mismatch")
    rows = []
    for row, (ordinal, fields) in enumerate(wire.rows, 1):
        values = [actual[row, col] for col in range(1, width)]
        if (actual[row, 0] != str(ordinal) or values[:len(fields)] != fields or any(values[len(fields):])):
            raise Invalid("comparison_csv_cell_mismatch")
        rows.append((ordinal, values[:len(fields)]))
    return table["id"], rows


def physical_items(rendered, rows, columns, parent):
    """Use the renderer's eligible pieces as block boundaries and verify the emitted address labels."""
    body = rendered.body.encode("utf-8")
    widths = {ordinal: len(fields) for ordinal, fields in rows}
    by_letter = {letters(column): column for column in columns}
    expected_header = "| # | " + " | ".join(by_letter) + " |"
    tables, items = [], []
    previous_end = 0
    for span in rendered.spans:
        start, end = span["start_byte"], span["end_byte"]
        if (type(start) is not int or type(end) is not int or start != previous_end
                or not start < end <= len(body)):
            raise Invalid("comparison_csv_range_invalid")
        previous_end = end
        try:
            block = body[start:end].decode("utf-8")
        except UnicodeError:
            raise Invalid("comparison_csv_range_invalid") from None
        if not span["eligible"]:
            if block not in {"\n\n", "\n"}:
                raise Invalid("comparison_csv_range_invalid")
            continue
        location = {"table_ref": parent}
        if block.startswith("| # | "):
            lines = block.split("\n")
            if len(lines) < 3:
                raise Invalid("comparison_csv_range_invalid")
            header, rule, *data = lines
            matches = [re.match(r"^\| ([1-9][0-9]*) \| ", line) for line in data]
            if (header != expected_header or rule != "| --- |" + " --- |" * len(columns)
                    or not matches or not all(matches)):
                raise Invalid("comparison_csv_range_invalid")
            ordinals = [int(match[1]) for match in matches]
            tables.extend(ordinals)
            kind = "table"
            location.update(records=ordinals, columns=columns)
        else:
            address = re.match(r"^\*\*([A-Z]+)([1-9][0-9]*)\*\* · ", block)
            if not address or address[1] not in by_letter:
                raise Invalid("comparison_csv_range_invalid")
            column, record = by_letter[address[1]], int(address[2])
            if record not in widths or column > widths[record] or record not in tables:
                raise Invalid("comparison_csv_range_invalid")
            kind = "paragraph"
            location.update(record=record, column=column)
        items.append({"id": f"block-{len(items) + 1}", "kind": kind, "headings": [],
                      "start_byte": start, "end_byte": end, "location": location})
    if previous_end != len(body) or tables != list(widths):
        raise Invalid("comparison_csv_range_invalid")
    return items
