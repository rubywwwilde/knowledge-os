"""SPEC-084 frozen raw files and independently authored addressed values."""

from dataclasses import dataclass, field
from pathlib import Path


CANARY = Path("/private/tmp/t327-delimited-scenario/canary.fifo")
FILE_URL = f"file://{CANARY}"
REMOTE_URL = "https://delimited-fixture.invalid/picture.png"


@dataclass(frozen=True)
class Fixture:
    name: str
    filename: str
    raw: bytes
    rows: tuple = ()
    encoding: str = "utf-8"
    basis: str = "valid_utf8"
    label: str = "comma"
    separator: str | None = ","
    directive: bool = False
    records: int = 0
    census: dict = field(default_factory=dict)
    display: tuple = ()
    form: str = "full"
    scope: str | None = None
    observed: int | None = None
    refusal: str | None = None
    refusal_limit: str | None = None
    env: dict = field(default_factory=dict)
    blob: bool = False
    replay: bool = False
    signature: str = "csv"

    @property
    def alias(self):
        return Path(self.filename).suffix[1:].lower()


def compact(name, filename, text, rows, *, codec="utf-8", bom=b"", encoding="utf-8",
            basis="valid_utf8", label="comma", separator=",", directive=False,
            records=None, census=None, display=(), **kwargs):
    return Fixture(name, filename, bom + text.encode(codec), rows, encoding, basis, label,
                   separator, directive, records if records is not None else rows[-1][0],
                   census or {}, display, **kwargs)


def corpus():
    duplicate = ("0007", "", 'mirror, "east"\r\nport', "x", "")
    return (
        compact(
            "comma-addresses", "Invented.CsV",
            '0007,,"mirror, ""east""\r\nport",x,\r\n\r\n'
            '0007,,"mirror, ""east""\r\nport",x,\r\n'
            '009,,"closed"tail,réel\x01\r\n010,,"Сәлем 🧭",e\r\n'
            '011,,bare"quote, f\r\n012,,"left\rright\ttab"," "\r\n'
            ',,,,\r\n013,,end\r\n',
            ((1, duplicate), (3, duplicate), (4, ("009", "", "closedtail", "réel")),
             (5, ("010", "", "Сәлем 🧭", "e")), (6, ("011", "", 'bare"quote', " f")),
             (7, ("012", "", "left\rright\ttab", " ")), (9, ("013", "", "end"))),
            census={"rows": 7, "columns": 3, "cells": 19, "ragged_rows": 3,
                    "quote_irregular": 1, "controls_removed": 1},
            display=(
                '| # | A | C | D |', '| 1 | 0007 | mirror, "east"<br>port | x |',
                '| 3 | 0007 | mirror, "east"<br>port | x |', '| 4 | 009 | closedtail | réel |',
                '| 5 | 010 | Сәлем 🧭 | e |', '| 6 | 011 | bare"quote | f |',
                '| 7 | 012 | left<br>right tab |  |', '| 9 | 013 | end |  |',
            ),
        ),
        compact(
            "decimal-semicolon", "Tides.csv",
            "03;2,50;open\r04;1 234,05;sheltered\r05;-0,4;closed\r",
            ((1, ("03", "2,50", "open")), (2, ("04", "1 234,05", "sheltered")),
             (3, ("05", "-0,4", "closed"))),
            label="semicolon", separator=";", census={"rows": 3, "columns": 3, "cells": 9},
            display=("| 2 | 04 | 1 234,05 | sheltered |",),
        ),
        compact(
            "tab-bom-resources", "Keeper.TsV",
            f'007\t=SUM(04+2)\t"![signal]({FILE_URL})"\n'
            f'008\t"[reading]({REMOTE_URL})"\t"{FILE_URL}"\n'
            f'009\t"<img src=""{REMOTE_URL}"">"\t"mooring\tlabel"\n',
            ((1, ("007", "=SUM(04+2)", f"![signal]({FILE_URL})")),
             (2, ("008", f"[reading]({REMOTE_URL})", FILE_URL)),
             (3, ("009", f'<img src="{REMOTE_URL}">', "mooring\tlabel"))),
            bom=b"\xef\xbb\xbf", encoding="utf-8-bom", basis="byte_order_mark",
            label="tab", separator="\t", census={"rows": 3, "columns": 3, "cells": 9},
            display=("=SUM(04+2)", rf"!\[signal\]({FILE_URL})", rf"\[reading\]({REMOTE_URL})",
                     rf'\<img src="{REMOTE_URL}">', "mooring label"),
            blob=True,
        ),
        compact(
            "pipe-utf16-le", "Channel.csv",
            '42|"reef|lighthouse"|航路 🐟\r\n43|"double ""glass"""|Маяк\r\n',
            ((1, ("42", "reef|lighthouse", "航路 🐟")), (2, ("43", 'double "glass"', "Маяк"))),
            codec="utf-16-le", bom=b"\xff\xfe", encoding="utf-16-le", basis="byte_order_mark",
            label="pipe", separator="|", census={"rows": 2, "columns": 3, "cells": 6},
            display=(r"| 1 | 42 | reef\|lighthouse | 航路 🐟 |",),
        ),
        compact(
            "declared-semicolon-utf16-be", "Shift.tsv",
            'sep=;\n9;"three;four"\n\n2;"first\nsecond"\n',
            ((1, ("9", "three;four")), (3, ("2", "first\nsecond"))),
            codec="utf-16-be", bom=b"\xfe\xff", encoding="utf-16-be", basis="byte_order_mark",
            label="semicolon", separator=";", directive=True, census={"rows": 2, "columns": 2, "cells": 4},
            display=("| 1 | 9 | three;four |", "| 3 | 2 | first<br>second |"),
        ),
        compact(
            "custom-windows-1251", "Wharf.csv",
            'sep=~\r15~"Север~восток"\r16~Речной берег\r',
            ((1, ("15", "Север~восток")), (2, ("16", "Речной берег"))),
            codec="cp1251", encoding="windows-1251", basis="setting", label="other", separator="~",
            directive=True, env={"MEMORY_OS_LEGACY_TEXT_ENCODING": "windows-1251"},
            census={"rows": 2, "columns": 2, "cells": 4}, display=(r"| 1 | 15 | Север\~восток |",),
        ),
        compact(
            "one-column-windows-1252", "Log.tsv",
            'Café: ouvert\r“Étage”\rCœur d’orme\r',
            ((1, ("Café: ouvert",)), (2, ("“Étage”",)), (3, ("Cœur d’orme",))),
            codec="cp1252", encoding="windows-1252", basis="setting", label="none", separator=None,
            env={"MEMORY_OS_LEGACY_TEXT_ENCODING": "windows-1252"},
            census={"rows": 3, "columns": 1, "cells": 3}, display=("| 3 | Cœur d’orme |",),
        ),
        multi_block(),
        record_boundary(256),
        column_boundary(64),
        position_boundary(63),
        field_boundary(32_767),
        transport_boundary(1024 * 1024),
    )


def multi_block():
    repeated = "a narrow stone quay overlooks the quiet estuary at evening while the keeper records another tide"
    long_cell = ("Under the eastern gallery a fictional keeper checked the brass tide scale and logged the reading. " * 7
                 + "The third mark remained clear.")
    rows = tuple((i, (f"{i:04}", repeated, repeated, long_cell if i == 9 else "equal"))
                 for i in range(1, 52))
    source = "".join("\t".join(fields) + "\n" for _, fields in rows)
    return compact("multi-block-subdivision", "Harbour.TSV", source, rows, label="tab", separator="\t",
                   census={"rows": 51, "columns": 4, "cells": 204, "long_cells": 1},
                   display=("**D9** · " + long_cell, f"| 1 | 0001 | {repeated} | {repeated} | equal |"),
                   replay=True)


def record_boundary(count):
    rows = tuple((i, (f"log entry {i:03}",)) for i in range(1, count + 1))
    return compact(f"records-{count}", "Rows.csv", "".join(fields[0] + "\n" for _, fields in rows), rows,
                   label="none", separator=None, scope=None if count == 256 else "records",
                   observed=None if count == 256 else count,
                   census={"rows": count, "columns": 1, "cells": count},
                   display=(f"| {count} | log entry {count:03} |",))


def column_boundary(count):
    fields = tuple(f"c{i:02}" for i in range(1, count + 1))
    return compact(f"columns-{count}", "Columns.csv", "sep=,\n" + ",".join(fields) + "\n", ((1, fields),),
                   directive=True, scope=None if count == 64 else "columns",
                   observed=None if count == 64 else count,
                   census={"rows": 1, "columns": count, "cells": count}, display=("| 1 | c01 | c02 |",))


def position_boundary(count):
    # 63 source columns and 63 rows means (63+1)*(63+1) transport positions.
    # The adjacent outside case is deliberately ragged: only one row is wide.
    wide = tuple(f"c{i:02}" for i in range(1, 64))
    if count == 63:
        rows = tuple((i, wide) for i in range(1, count + 1))
        census = {"rows": count, "columns": 63, "cells": count * 63}
    else:
        rows = ((1, wide),) + tuple((i, (f"n{i:02}",)) for i in range(2, count + 1))
        census = {"rows": count, "columns": 63, "cells": 63 + count - 1, "ragged_rows": 1}
    raw = "sep=,\n" + "".join(",".join(fields) + "\n" for _, fields in rows)
    return compact(f"positions-{(count + 1) * 64}", "Grid.csv", raw, rows, directive=True,
                   scope=None if count == 63 else "positions", observed=None if count == 63 else (count + 1) * 64,
                   census=census, display=("| 1 | c01 | c02 |",))


def field_boundary(count):
    # Literal all-space field is accounted for by the adapter but absent from display.
    fields = ("signal", " " * count)
    return compact(f"field-{count}", "Whitespace.csv", "sep=,\nsignal," + fields[1] + "\n", ((1, fields),),
                   directive=True, scope=None if count == 32_767 else "field_chars",
                   observed=None if count == 32_767 else count,
                   census={"rows": 1, "columns": 1, "cells": 1}, display=("| 1 | signal |",))


def transport_boundary(size):
    # CSV transport bytes calculated directly from the fixed synthetic header and
    # 33 numbered data records, including the quotes, commas and CRLF.
    header_size = len(b'"record ""id""","A","B"\r\n')
    overhead = header_size + sum(len(f'"{i}","seed",""\r\n') for i in range(1, 34))
    space_total = size - overhead
    fields = (("seed", " " * min(32_000, space_total - (i - 1) * 32_000)) for i in range(1, 34))
    rows = tuple(enumerate(fields, 1))
    raw = "sep=,\n" + "".join(f"{left},{right}\n" for _, (left, right) in rows)
    return compact(f"transport-{size}", "Transport.tsv", raw, rows, directive=True,
                   scope=None if size == 1024 * 1024 else "transport_bytes",
                   observed=None if size == 1024 * 1024 else size,
                   census={"rows": 33, "columns": 1, "cells": 33}, display=("| 33 | seed |",))


def input_boundary(size):
    first = b"sep=,\n01,harbour\n"
    raw = first + b"\n" * (size - len(first))
    return Fixture(f"input-{size}", "Size.csv", raw, ((1, ("01", "harbour")),),
                   records=1 + size - len(first), directive=True, census={"rows": 1, "columns": 2, "cells": 2},
                   display=("| 1 | 01 | harbour |",), scope="input_bytes" if size > 16 * 1024 * 1024 else None,
                   observed=size if size > 16 * 1024 * 1024 else None)


def profiled():
    rows = tuple((i, (f"row {i:03}", ("preserved report " * 82) + f"entry {i:03}")) for i in range(1, 231))
    return compact("profiled", "Ledger.tsv", "".join("\t".join(fields) + "\n" for _, fields in rows),
                   rows, label="tab", separator="\t", form="large", scope="form",
                   census={"rows": 230, "columns": 2, "cells": 460, "long_cells": 230,
                           "large_sheets": 1, "rows_not_sent": 175, "rows_omitted": 0},
                   display=("Rows kept below, not sent to the text model: 175 rows", "entry 230"))


def kept():
    rows = ((1, ("well", "extended record " * 160 + "retained ending")),)
    return compact("kept-cell", "Remainder.csv", "well," + rows[0][1][1] + "\n", rows, scope="kept_units",
                   observed=1, census={"rows": 1, "columns": 2, "cells": 2, "long_cells": 1},
                   display=("retained ending",))


def bounds():
    return (record_boundary(257), column_boundary(65), position_boundary(64), field_boundary(32_768),
            transport_boundary(1024 * 1024 + 1), input_boundary(16 * 1024 * 1024),
            input_boundary(16 * 1024 * 1024 + 1), profiled(), kept())


def refusals():
    return (
        Fixture("empty", "Empty.csv", b"", refusal="empty_source"),
        Fixture("blank", "Blank.tsv", b"sep=\t\r\n \t \r\n\t\r\n", refusal="empty_source"),
        Fixture("binary", "PNG.csv", b"\x89PNG\r\n\x1a\nA,02\n", refusal="csv_not_text"),
        Fixture("nul", "Nul.tsv", b"001\tA\0B\n", refusal="csv_not_text"),
        Fixture("utf32", "Utf32.csv", b"\xff\xfe\x00\x00" + "001,reef\n".encode("utf-32-le"),
                refusal="csv_encoding_unsupported"),
        Fixture("bad-bom", "Undecodable.tsv", b"\xfe\xff\x00", refusal="csv_encoding_unsupported"),
        Fixture("legacy-disabled", "Disabled.csv", b"01,caf\xe9\n", refusal="csv_encoding_unsupported",
                env={"MEMORY_OS_LEGACY_TEXT_ENCODING": "none"}),
        Fixture("legacy-conflict", "Conflicting.csv", b"01,caf\xe9\n", refusal="csv_setting_invalid",
                env={"MEMORY_OS_LEGACY_TEXT_ENCODING": "windows-1252",
                     "MEMORY_OS_CSV_LEGACY_ENCODING": "windows-1251"}),
        Fixture("unclosed", "Quote.tsv", b'sep=\t\n01\t"unterminated\n', refusal="csv_malformed"),
        Fixture("reference-input-ceiling", "Source-size.csv", b"x" + b"\n" * (50 * 1024 * 1024),
                refusal="source_limit"),
        Fixture("reference-field-ceiling", "Field.csv", b"sep=,\n" + b"x" * 1_048_577 + b"\n",
                refusal="csv_limit", refusal_limit="field"),
        Fixture("reference-column-ceiling", "Column.csv", b"sep=,\n" + b"x," * 16_384 + b"x\n",
                refusal="csv_limit", refusal_limit="columns"),
        Fixture("reference-cell-ceiling", "Cell.csv", b"sep=,\n" + (b"x" + b"," * 9999 + b"\n") * 500 + b"x\n",
                refusal="csv_limit", refusal_limit="cells"),
    )


def inline_marker():
    return compact("inline-marker", "Marker.csv", "08,inline mdfy-v3-0- witness\n",
                   ((1, ("08", "inline mdfy-v3-0- witness")),),
                   census={"rows": 1, "columns": 2, "cells": 2},
                   display=("| 1 | 08 | inline mdfy-v3-0- witness |",))
