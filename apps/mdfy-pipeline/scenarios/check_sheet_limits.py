"""Run the heavy limit and size scenarios of SPEC-019 (AC-3, AC-8, AC-10) under `/usr/bin/time -l`.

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
EMOJI = [chr(0x1F300 + index) for index in range(200)]


def sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def skeleton(path, sheet_parts, *, strings=None, extra=()):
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
    result = json.loads(done.stdout) if done.stdout.strip() else {}
    return result, seconds, int(memory.group(1)) / (1 << 20) if memory else -1, done.stderr


def report(name, expected, result, seconds, peak, extra=""):
    observed = result.get("reason") or "done"
    mark = "ok " if (observed == expected) else "BAD"
    print(f"{mark} {name:34s} expected={expected:24s} observed={observed:24s} {seconds:7.1f} s {peak:8.1f} MiB {extra}")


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


SCENARIOS = [big_sheet_50001, csv_900000, three_hundred_sheets, sheet_declares_512_mib, ratio, members, streamed_total,
             sheets_1001, cells_5000001, strings_2000001, depth_65, doctypes, sparse, macro, cells_5000000,
             strings_64_mib, long_texts, at_limit_workbook, at_limit_csv, csv_empty_lines, csv_fields_5000001,
             csv_field_over, csv_columns_over]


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
