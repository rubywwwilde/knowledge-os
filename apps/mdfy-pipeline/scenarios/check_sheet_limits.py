"""Run the heavy limit and size scenarios of SPEC-019 (AC-3, AC-8, AC-10, AC-15, AC-16) under `/usr/bin/time -l`.

Usage: check_sheet_limits.py NEW_OUTPUT_DIRECTORY [NAME ...]

Each scenario builds one fictional input into the directory (streamed to disk, so the builder itself stays small),
runs `read_host_sheet.py` on it in a child process and prints one line: name, expected reason, observed reason,
seconds and peak resident MiB. With names, only those scenarios run. The directory must be new and empty; the
inputs stay there for inspection and are not kept under version control.
"""

import hashlib
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

import sheet_fixtures as fixtures

SCRIPT = Path(__file__).with_name("read_host_sheet.py")
LAST = {}
EMOJI = [chr(0x1F300 + index) for index in range(200)]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def skeleton(path, sheet_parts, *, strings=None, styles=None, extra=()):
    """Write a workbook to disk; `sheet_parts` maps a sheet part name to a generator of text chunks."""
    book = fixtures.Book()
    names = []
    for index, part in enumerate(sheet_parts, 1):
        book.sheets.append((f"S{index}", "visible", f"rIdS{index}"))
        book.wb_rels.append((f"rIdS{index}", f"{fixtures.REL}/worksheet", f"worksheets/sheet{index}.xml", False))
        book.overrides[f"/xl/worksheets/sheet{index}.xml"] = fixtures.CONTENT_TYPES["worksheet"]
        names.append(part)
    if strings is not None:
        book.overrides["/xl/sharedStrings.xml"] = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml")
        book.wb_rels.append(("rIdStrings", f"{fixtures.REL}/sharedStrings", "sharedStrings.xml", False))
    if styles is not None:
        book.overrides["/xl/styles.xml"] = "application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"
        book.wb_rels.append(("rIdStyles", f"{fixtures.REL}/styles", "styles.xml", False))
    skeleton_bytes = fixtures.zip_parts(book.build())
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in skeleton_bytes:
            archive.writestr(name, content)
        for index, generator in enumerate(sheet_parts.values(), 1):
            with archive.open(f"xl/worksheets/sheet{index}.xml", "w") as handle:
                for chunk in generator:
                    handle.write(chunk.encode())
        if strings is not None:
            with archive.open("xl/sharedStrings.xml", "w") as handle:
                for chunk in strings:
                    handle.write(chunk.encode())
        if styles is not None:
            with archive.open("xl/styles.xml", "w") as handle:
                for chunk in styles:
                    handle.write(chunk.encode())
        for name, content in extra:
            archive.writestr(name, content)


def sheet_chunks(cells, per_row=10):
    head = f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}" xmlns:r="{fixtures.NS_R}"><sheetData>'
    yield head
    count = 0
    row = 0
    while count < cells:
        row += 1
        width = min(per_row, cells - count)
        yield f'<row r="{row}">' + "".join(f"<c><v>{(count + i) * 7 % 1000003}</v></c>" for i in range(width)) + "</row>"
        count += width
    yield "</sheetData></worksheet>"


def run(path, kind, env=None):
    started = __import__("time").monotonic()
    done = subprocess.run(["/usr/bin/time", "-l", sys.executable, "-B", str(SCRIPT), str(path), sha256(path),
                           "--kind", kind], capture_output=True, text=True, env=env)
    seconds = __import__("time").monotonic() - started
    memory = re.search(r"(\d+)\s+maximum resident set size", done.stderr)
    cpu = re.search(r"([\d.]+)\s+user\s+([\d.]+)\s+sys", done.stderr)
    LAST["cpu"] = float(cpu.group(1)) + float(cpu.group(2)) if cpu else -1  # CPU seconds: wall time depends on load
    result = json.loads(done.stdout) if done.stdout.strip() else {}
    return result, seconds, int(memory.group(1)) / (1 << 20) if memory else -1, done.stderr


def report(name, expected, result, seconds, peak, extra=""):
    observed = result.get("reason") or "done"
    mark = "ok " if (observed == expected) else "BAD"
    print(f"{mark} {name:34s} expected={expected:24s} observed={observed:24s} {seconds:7.1f} s ({LAST.get('cpu', -1):6.1f} s CPU) {peak:8.1f} MiB {extra}")


def facts(stderr, block, key):
    found = re.findall(rf"\[{block}\].*? {key}=(\S+)", stderr)
    return found[-1] if found else None


# -- scenarios ----------------------------------------------------------------------------


def big_sheet_50001(directory):
    sys.path.insert(0, str(Path(__file__).parent.parent / "tests"))
    import sheet_big
    path = directory / "large_50001.xlsx"
    sheet_big.big_workbook(path, [("Big", 50_001, 10, "")])
    return path, "xlsx", "done"


def csv_900000(directory):
    path = directory / "one_column_900000.csv"
    with open(path, "w") as handle:
        for index in range(1, 900_001):
            handle.write(f"{index}\n")
    return path, "csv", "done"


def three_hundred_sheets(directory):
    """300 sheets of 1,600 rows x 10 columns: SPEC-019 names 2,000 rows, which is 6,000,000 cells, over the limit."""
    path = directory / "sheets_300.xlsx"
    skeleton(path, {f"s{i}": sheet_chunks(16_000) for i in range(1, 301)})
    return path, "xlsx", "done"


def sheet_declares_512_mib(directory):
    path = directory / "h1.xlsx"
    path.write_bytes(fixtures.declared_size_workbook())
    return path, "xlsx", "xlsx_limit"


def ratio(directory):
    path = directory / "h2.xlsx"
    path.write_bytes(fixtures.ratio_workbook())
    return path, "xlsx", "xlsx_limit"


def members(directory):
    path = directory / "h3.xlsx"
    path.write_bytes(fixtures.members_workbook())
    return path, "xlsx", "xlsx_limit"


def streamed_total(directory):
    path = directory / "h4.xlsx"
    path.write_bytes(fixtures.streamed_total_workbook())
    return path, "xlsx", "xlsx_limit"


def sheets_1001(directory):
    path = directory / "h5.xlsx"
    path.write_bytes(fixtures.many_sheets_workbook(1001))
    return path, "xlsx", "xlsx_limit"


def cells_5000001(directory):
    path = directory / "h6.xlsx"
    skeleton(path, {"s": sheet_chunks(5_000_001)})
    return path, "xlsx", "xlsx_limit"


def strings_2000001(directory):
    path = directory / "h7.xlsx"
    strings = (["%s<sst xmlns=\"%s\">" % (fixtures.XML_HEAD, fixtures.NS_M)]
               + [f"<si><t>{i}</t></si>" for i in range(2_000_001)] + ["</sst>"])
    skeleton(path, {"s": iter([fixtures.sheet_xml([fixtures.row(1, fixtures.c("A1", 0, "s"))])])}, strings=strings)
    return path, "xlsx", "xlsx_limit"


def depth_65(directory):
    path = directory / "h8.xlsx"
    path.write_bytes(fixtures.deep_workbook(65))
    return path, "xlsx", "xlsx_limit"


def doctypes(directory):
    path = directory / "h9.xlsx"
    path.write_bytes(fixtures.doctype_workbook(straddle=True))
    return path, "xlsx", "xlsx_malformed"


def sparse(directory):
    path = directory / "h10.xlsx"
    path.write_bytes(fixtures.sparse_workbook())
    return path, "xlsx", "done"


def macro(directory):
    path = directory / "h13.xlsx"
    path.write_bytes(fixtures.macro_workbook())
    return path, "xlsx", "done"


def cells_5000000(directory):
    path = directory / "h14.xlsx"
    skeleton(path, {"s": sheet_chunks(5_000_000)})
    return path, "xlsx", "done"


def strings_64_mib(directory):
    import random
    generator = random.Random(1)
    path = directory / "h15.xlsx"
    def strings():
        yield f'{fixtures.XML_HEAD}<sst xmlns="{fixtures.NS_M}">'
        limit = 64 * 1024 * 1024 - 2_000_000
        written = 0
        while written < limit:
            text = "".join(generator.choice(EMOJI) for _ in range(1000))
            item = f"<si><t>{text}</t></si>"
            written += len(item.encode())
            yield item
        yield "</sst>"

    rows = [fixtures.row(i, fixtures.c(f"A{i}", i - 1, "s")) for i in range(1, 6)]
    skeleton(path, {"s": iter([fixtures.sheet_xml(rows)])}, strings=strings())
    return path, "xlsx", "done"


def long_texts(directory):
    path = directory / "h16.xlsx"
    path.write_bytes(fixtures.long_text_workbook())
    return path, "xlsx", "done"


def at_limit_workbook(directory):
    path = directory / "h17.xlsx"
    pipes = [fixtures.pipe_text(i) for i in range(1900)]
    head = f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData>'

    def chunks():
        yield head
        for index, text in enumerate(pipes, 1):
            yield f'<row r="{index}"><c r="A{index}" t="inlineStr"><is><t>{text}</t></is></c></row>'
        yield "</sheetData></worksheet>"

    skeleton(path, {"s": chunks()})
    return path, "xlsx", "done"


def at_limit_csv(directory):
    path = directory / "h17.csv"
    path.write_bytes(fixtures.at_limit_csv())
    return path, "csv", "done"


def csv_empty_lines(directory):
    path = directory / "c_empty_lines.csv"
    with open(path, "wb") as handle:
        for _ in range(50):
            handle.write(b"\n" * (1024 * 1024))
    return path, "csv", "empty_source"


def csv_fields_5000001(directory):
    path = directory / "c_fields.csv"
    with open(path, "w") as handle:
        for index in range(5_000_001):
            handle.write("1\n")
    return path, "csv", "csv_limit"


def csv_field_over(directory):
    path = directory / "c_field.csv"
    path.write_bytes(("a;" + "x" * (1_048_576 + 1) + "\n").encode())
    return path, "csv", "csv_limit"


def csv_columns_over(directory):
    path = directory / "c_columns.csv"
    path.write_bytes((";".join(["1"] * 16_385) + "\n").encode())
    return path, "csv", "csv_limit"


# -- the pre-merge amendment (AC-15, AC-16) -------------------------------------------------


def number_formats(directory):
    """AC-15: `formats.xlsx`, one cell under each code at or past a cap."""
    path = directory / "a15_formats.xlsx"
    path.write_bytes(fixtures.formats_workbook())
    return path, "xlsx", "done"


def bulk_formats_1000000(directory):
    """AC-15: 1,000,000 number cells under a code at every cap, values cycling from the double range's low end to
    its high end."""
    from decimal import Decimal
    top = Decimal("1.7976931348623157E308")
    values = [format(top * (2 * k - 9) / 9, ".16E") for k in range(10)]
    code = fixtures.FORMATS_CODES[1]
    path = directory / "a15_bulk.xlsx"

    def sheet():
        yield f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData>'
        for index in range(100_000):
            yield f'<row r="{index + 1}">' + "".join(f'<c s="1"><v>{values[(index + k) % 10]}</v></c>'
                                                   for k in range(10)) + "</row>"
        yield "</sheetData></worksheet>"

    styles = [f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><numFmts count="1"><numFmt numFmtId="165" '
              f'formatCode="{fixtures._numfmt(code)}"/></numFmts><cellXfs count="2"><xf numFmtId="0"/>'
              '<xf numFmtId="165"/></cellXfs></styleSheet>']
    skeleton(path, {"s": sheet()}, styles=styles)
    return path, "xlsx", "done"


def merges_16384_columns(directory):
    """AC-16 run 1: 16,384 one-column ranges over every row, rows 1 to 61 of 16,384 values, then 1,000,000 empty rows."""
    from memory_os.converters.sheet_render import letters
    path = directory / "a16_1.xlsx"

    def sheet():
        yield f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData>'
        for index in range(1, 62):
            yield f'<row r="{index}">' + "".join(f"<c><v>{index * 16384 + k}</v></c>" for k in range(16384)) + "</row>"
        for index in range(62, 1_000_062):
            yield f'<row r="{index}"/>'
        yield "</sheetData><mergeCells>"
        for column in range(1, 16385):
            yield f'<mergeCell ref="{letters(column)}1:{letters(column)}1048576"/>'
        yield "</mergeCells></worksheet>"

    skeleton(path, {"s": sheet()})
    return path, "xlsx", "done"


def merges_overlapping_100000(directory):
    """AC-16 run 2: 100,000 ranges, all `A1:B2`."""
    path = directory / "a16_2.xlsx"

    def sheet():
        yield (f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData><row r="1"><c><v>1</v></c></row>'
               "</sheetData><mergeCells>")
        for index in range(100_000):  # a varying attribute keeps the part under the ratio limit
            yield f'<mergeCell ref="A1:B2" id="{index * 7919 % 1000003}"/>'
        yield "</mergeCells></worksheet>"

    skeleton(path, {"s": sheet()})
    return path, "xlsx", "xlsx_malformed"


def merges_disjoint_100000(directory):
    """AC-16 run 3: 100,000 ranges `A1:B1` to `A100000:B100000`, a value in `A` and `B` of each row."""
    path = directory / "a16_3.xlsx"

    def sheet():
        yield f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData>'
        for index in range(1, 100_001):
            yield f'<row r="{index}"><c><v>{index}</v></c><c><v>{index + 1}</v></c></row>'
        yield "</sheetData><mergeCells>"
        for index in range(1, 100_001):
            yield f'<mergeCell ref="A{index}:B{index}"/>'
        yield "</mergeCells></worksheet>"

    skeleton(path, {"s": sheet()})
    return path, "xlsx", "done"


def hidden_columns_1000000(directory):
    """AC-16 run 4: 1,000,000 `col` elements for column 16384, a varying width, one row of 16,384 values."""
    path = directory / "a16_4.xlsx"

    def sheet():
        yield f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><cols>'
        for index in range(1_000_000):
            yield f'<col min="16384" max="16384" width="{9 + index * 7919 % 1000003 / 1000:.3f}" hidden="1"/>'
        yield '</cols><sheetData><row r="1">'
        for index in range(16384):
            yield f"<c><v>{index}</v></c>"
        yield "</row></sheetData></worksheet>"

    skeleton(path, {"s": sheet()})
    return path, "xlsx", "done"


def _elements(directory, name, total):
    """A workbook whose streamed parts hold `total` elements: five in the cells, the rest small elements after
    `sheetData`, one letter in every 64 bytes changed so that the part stays under the ratio limit."""
    import random
    generator = random.Random(7)
    path = directory / name
    remaining = total - 5

    def sheet():
        nonlocal remaining
        yield (f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData><row r="1"><c><v>1</v></c></row>'
               "</sheetData><extra>")
        remaining -= 1  # <extra>
        while remaining > 0:
            groups = min(remaining // 16, 8000)
            if groups == 0:
                yield "<x/>" * remaining
                break
            yield "".join("<x/>" * 15 + f"<y{generator.choice('abcdefghijklmnop')}/>" for _ in range(groups))
            remaining -= groups * 16
        yield "</extra></worksheet>"

    skeleton(path, {"s": sheet()})
    return path


def elements_30000000(directory):
    return _elements(directory, "a16_5.xlsx", 30_000_000), "xlsx", "done"


def elements_30000001(directory):
    return _elements(directory, "a16_5_over.xlsx", 30_000_001), "xlsx", "xlsx_limit"


def _styles(directory, name, numfmts, xfs):
    path = directory / name
    codes = [f'0.00"{index:04d}' + "y" * 245 + '"' for index in range(numfmts)]
    assert all(len(code) == 255 for code in codes[:1])
    styles = [f'{fixtures.XML_HEAD}<styleSheet xmlns="{fixtures.NS_M}"><numFmts count="{numfmts}">']
    styles += [f'<numFmt numFmtId="{165 + index}" formatCode="{fixtures._numfmt(code)}"/>'
               for index, code in enumerate(codes)]
    styles.append(f'</numFmts><cellXfs count="{xfs}">')
    styles += [f'<xf numFmtId="{165 + index % numfmts}"/>' for index in range(xfs)]
    styles.append("</cellXfs></styleSheet>")

    def sheet():
        yield f'{fixtures.XML_HEAD}<worksheet xmlns="{fixtures.NS_M}"><sheetData>'
        for index in range(65_536 // 16):
            yield f'<row r="{index + 1}">' + "".join(f'<c s="{index * 16 + k}"><v>{index * 16 + k + 0.5}</v></c>'
                                                   for k in range(16)) + "</row>"
        yield "</sheetData></worksheet>"

    skeleton(path, {"s": sheet()}, styles=styles)
    return path


def styles_at_limits(directory):
    return _styles(directory, "a16_6.xlsx", 4096, 65_536), "xlsx", "done"


def styles_over_numfmts(directory):
    return _styles(directory, "a16_6_numfmts.xlsx", 4097, 65_536), "xlsx", "xlsx_limit"


def styles_over_xfs(directory):
    return _styles(directory, "a16_6_xfs.xlsx", 4096, 65_537), "xlsx", "xlsx_limit"


def pictures_over_whole_sheet(directory):
    """AC-16 run 7, with no role: 10,000 pictures sharing one media part, anchored over the whole sheet."""
    path = directory / "a16_7.xlsx"
    path.write_bytes(fixtures.whole_sheet_pictures_workbook())
    return path, "xlsx", "done"


SCENARIOS = [big_sheet_50001, csv_900000, three_hundred_sheets, sheet_declares_512_mib, ratio, members, streamed_total,
             sheets_1001, cells_5000001, strings_2000001, depth_65, doctypes, sparse, macro, cells_5000000,
             strings_64_mib, long_texts, at_limit_workbook, at_limit_csv, csv_empty_lines, csv_fields_5000001,
             csv_field_over, csv_columns_over, number_formats, bulk_formats_1000000, merges_16384_columns,
             merges_overlapping_100000, merges_disjoint_100000, hidden_columns_1000000, elements_30000000,
             elements_30000001, styles_at_limits, styles_over_numfmts, styles_over_xfs, pictures_over_whole_sheet]


def main(arguments):
    directory = Path(arguments[0])
    directory.mkdir(parents=True, exist_ok=False)
    chosen = set(arguments[1:])
    for scenario in SCENARIOS:
        if chosen and scenario.__name__ not in chosen:
            continue
        path, kind, expected = scenario(directory)
        result, seconds, peak, stderr = run(path, kind)
        summary = result.get("sheets") or result.get("table") or {}
        extra = f"note={len(result.get('markdown') or '') / (1 << 20):.1f} MiB" if result.get("markdown") else ""
        extra += f" kept={facts(stderr, 'XLSX_KEPT_BUDGET', 'kept_units') or facts(stderr, 'CSV_KEPT_BUDGET', 'kept_units')}"
        extra += f" omitted={facts(stderr, 'XLSX_KEPT_BUDGET', 'omitted_units') or facts(stderr, 'CSV_KEPT_BUDGET', 'omitted_units')}"
        report(scenario.__name__, expected, result, seconds, peak, extra)
        del summary
        if kind == "xlsx" or True:
            path.unlink()


if __name__ == "__main__":
    main(sys.argv[1:])
