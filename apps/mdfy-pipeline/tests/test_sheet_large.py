"""AC-3: large sheets follow option (C); the text model's share and the note stay bounded."""

import re
from collections import Counter

import sheet_big as big
import sheet_fixtures as fixtures
import xlsxwriter

from memory_os.converters import sheet_render
from memory_os.model_roles import ModelRoles
from sheet_support import cells_by_sheet, convert, unescape

BUDGET_LINE = re.compile(r"\*Rows kept below, not sent to the text model: (\d+) rows\*")


def run(tmp_path, sheets, **options):
    path = tmp_path / "big.xlsx"
    big.big_workbook(path, sheets)
    result, events, _ = convert(tmp_path, path.read_bytes(), "xlsx", roles=ModelRoles(), **options)
    assert result.outcome == "done", result.reason
    return result, events


def sheet_part(markdown, ordinal):
    start = markdown.index(f"## Sheet {ordinal}")
    end = markdown.find(f"\n\n## Sheet {ordinal + 1}", start)
    return markdown[start:end if end > 0 else None]


def eligible_bytes(result, ordinal):
    body = result.markdown.split("\n---\n\n", 1)[1].encode()
    return sum(s["end_byte"] - s["start_byte"] for s in result.spans if s["eligible"] and s["sheet"] == ordinal), body


def test_a_50001_row_sheet_is_in_large_form_with_a_profile_and_kept_rows(tmp_path):
    result, events = run(tmp_path, [("Big", 50_001, 10, "")])
    part = result.markdown
    assert "**Shape** · 50001 rows with values (rows 1–50001) × 10 columns (A–J); rows 1–50 and the last 5 below" in part
    read = next(e for e in events if e.block == "XLSX_SHEET_READ")
    assert read.facts["form"] == "large" and read.facts["rows"] == "50001"
    profile = re.search(r"\| Column \|.*\n\| --- .*\n((?:\| [A-J] \|.*\n){10})", part).group(1).splitlines()
    assert len(profile) == 10
    for col, line in enumerate(profile):
        cells = [c.strip() for c in line.strip("|").split("|")]
        assert cells[0] == "ABCDEFGHIJ"[col] and cells[1] == f"Col{col}" and cells[2] == "50000"
        values = [big.value(r, col) for r in range(1, 50_001)]
        if col % 3 == 1:
            counts = Counter(values)
            top = sorted(counts.items(), key=lambda p: (-p[1], p[0]))[:3]
            assert cells[3:7] == ["0", "0", "50000", "0"] and cells[9] == str(len(counts))
            assert cells[10] == "; ".join(f"{v} ({n})" for v, n in top)
        else:
            low, high = min(values), max(values)
            fmt = lambda v: str(v)[:-2] if str(v).endswith(".0") else str(v)  # noqa: E731
            assert cells[3] == "50000" and cells[8] == f"{fmt(low)} … {fmt(high)}"
    area = BUDGET_LINE.search(part)
    assert area and int(area.group(1)) == 49_946 and result.summary["rows_not_sent"] == 49_946
    assert result.summary["rows_omitted"] == 0 and "*Not in this note" not in part
    eligible, _ = eligible_bytes(result, 1)
    assert eligible <= 20_000
    head = part[:part.index("<!--mdfy-xlsx-0-rows-1-->")]
    rows_seen = {int(m) for m in re.findall(r"^\| (\d+) \|", head, re.M)}
    assert set(range(1, 51)) <= rows_seen and set(range(49_997, 50_002)) <= rows_seen
    assert 51 not in rows_seen and 49_996 not in rows_seen
    area_rows = [int(m) for m in re.findall(r"^\| (\d+) \|", part[part.index("<!--mdfy-xlsx-0-rows-1-->"):], re.M)]
    assert area_rows[0] == 51 and area_rows[-1] == 49_996 and len(area_rows) == 49_946


def test_kept_rows_are_not_eligible_and_blocks_obey_the_rules(tmp_path):
    result, _ = run(tmp_path, [("Big", 6_000, 10, "")])
    body = result.markdown.split("\n---\n\n", 1)[1].encode()
    kept_start = body.index(b"<!--mdfy-xlsx-0-rows-1-->")
    for span in result.spans:
        if span["start_byte"] >= kept_start:
            assert not span["eligible"]
    assert sum(1 for s in result.spans if s["eligible"] and s["start_byte"] > kept_start) == 0
    blocks = re.split(r"(?:\n\n|-->\n)(?=\| # \|)", result.markdown)
    for block in blocks[1:]:
        table = [line for line in block.split("\n") if line.startswith("| ")]
        if len(table) > 3:
            without_last = "\n".join(table[:-1]).encode()
            assert len(without_last) < 8192 + 10
    assert max(len(line) for line in result.markdown.split("\n")) < 20_000


def test_sheets_take_full_form_until_the_budget_is_used_then_large_form(tmp_path):
    sheets = [(f"S{i}", 1_500, 10, " " * 0) for i in range(1, 7)]
    result, events = run(tmp_path, sheets)
    forms = [e.facts["form"] for e in events if e.block == "XLSX_SHEET_READ"]
    first_large = forms.index("large") if "large" in forms else len(forms)
    assert forms[:first_large] == ["full"] * first_large and set(forms[first_large:]) <= {"large", "kept"}
    used = sum(eligible_bytes(result, n + 1)[0] for n in range(first_large))
    alone, _ = run(tmp_path / "alone" if (tmp_path / "alone").mkdir() is None else tmp_path, [sheets[0]])
    one_full = eligible_bytes(alone, 1)[0]
    assert used + one_full > sheet_render.CELLS_BUDGET - 200 or first_large == len(forms)
    assert first_large >= 1


def test_a_wide_sheet_is_cut_into_column_groups_of_64(tmp_path):
    result, _ = run(tmp_path, [("Wide", 30, 200, "")])
    def name(number):
        text = ""
        while number:
            number, rest = divmod(number - 1, 26)
            text = chr(65 + rest) + text
        return text

    expected = [(name(first), name(min(first + 63, 200))) for first in (1, 65, 129, 193)]
    assert expected[0] == ("A", "BL") and expected[1] == ("BM", "DX") and expected[-1] == ("GK", "GR")
    assert re.findall(r"^\*\*Columns ([A-Z]+)–([A-Z]+)\*\*$", result.markdown, re.M) == expected
    for group, _ in expected:
        assert f"| # | {group} |" in result.markdown
    shown = cells_by_sheet(result.markdown)[1]
    assert len(shown) == 30 * 200 and unescape(shown["GR12"]) == str(big.value(11, 199)).rstrip("0").rstrip(".")


def test_a_large_sheet_with_wide_cells_summarises_the_first_group_and_keeps_the_second(tmp_path):
    path = tmp_path / "w.xlsx"
    book = xlsxwriter.Workbook(path, {"constant_memory": True})
    sheet = book.add_worksheet("W")
    for row in range(60):
        for col in range(100):
            sheet.write_string(row, col, f"{row:02d}{col:03d}" + "x" * 45)
    book.close()
    result, events, _ = convert(tmp_path, path.read_bytes(), "xlsx", roles=ModelRoles())
    read = next(e for e in events if e.block == "XLSX_SHEET_READ")
    assert read.facts["form"] == "large"
    part = result.markdown
    assert part.count("**Shape**") == 1
    area = part[part.index("<!--mdfy-xlsx-0-rows-1-->"):]
    first_group_rows = [int(m) for m in re.findall(r"^\| (\d+) \|", area.split("**Columns BM–CV**")[0], re.M)]
    assert first_group_rows == [51, 52, 53, 54, 55]
    second = area.split("**Columns BM–CV**")[1]
    assert [int(m) for m in re.findall(r"^\| (\d+) \|", second, re.M)] == list(range(1, 61))
    assert BUDGET_LINE.search(part).group(1) == str(5 + 60)


def test_many_sheets_leave_later_ones_kept_only_and_the_kept_budget_omits_the_rest(tmp_path, monkeypatch):
    monkeypatch.setattr(sheet_render, "KEPT_TOTAL", 2 * 1024 * 1024)
    sheets = [(f"S{i}", 2_000, 10, "") for i in range(1, 25)]
    result, events = run(tmp_path, sheets)
    forms = [e.facts["form"] for e in events if e.block == "XLSX_SHEET_READ"]
    assert "kept" in forms and forms.index("kept") > forms.index("large")
    assert result.summary["sheets_not_sent"] == forms.count("kept")
    assert result.summary["rows_omitted"] > 0 and "*Not in this note:" in result.markdown
    kept = next(e for e in events if e.block == "XLSX_KEPT_BUDGET")
    assert int(kept.facts["omitted_units"]) >= result.summary["rows_omitted"]
    assert "Cells kept below, not sent to the text model: the workbook's limit was reached" in result.markdown
    heads = [e for e in events if e.block == "XLSX_SHEET_READ"]
    eligible_cells = sum(int(e.facts["eligible_bytes"]) for e in heads)
    assert eligible_cells <= sheet_render.CELLS_BUDGET + 24 * 60
    body = len(result.markdown.encode())
    assert body < sheet_render.KEPT_TOTAL + 300_000 + 8192


def test_forty_charts_are_eligible_until_300000_bytes_then_kept(tmp_path):
    path = tmp_path / "charts.xlsx"
    book = xlsxwriter.Workbook(path)
    sheet = book.add_worksheet("Data")
    sheet.write_string(0, 0, "x")
    for index in range(40):
        chart = book.add_chart({"type": "column"})
        for series in range(8):
            sheet.write_number(index + 1, series, series)
        values = [f"{index}{n}" * 4 for n in range(300)]
        for n in range(1, 301):
            sheet.write_string(n + 100, index % 20, values[n - 1][:40])
        chart.add_series({"categories": "=Data!$A$102:$A$401", "values": "=Data!$A$102:$A$401",
                          "name": f"S{index}"})
        sheet.insert_chart(f"J{index * 20 + 2}", chart)
    book.close()
    result, events, _ = convert(tmp_path, path.read_bytes(), "xlsx", roles=ModelRoles())
    assert result.outcome == "done", result.reason
    placed = next(e for e in events if e.block == "XLSX_DRAWINGS_PLACED")
    assert int(placed.facts["eligible_bytes"]) <= 300_000
    kept = int(placed.facts["kept_blocks"])
    assert kept == result.summary["drawing_blocks_not_sent"]
    if kept:
        assert result.markdown.count("*Kept, not sent to the text model*") == kept
        first = result.markdown.index("*Kept, not sent to the text model*")
        assert "**Chart" in result.markdown[first:]


def test_the_kept_rows_of_a_one_column_table_follow_the_rules_of_the_kept_budget(tmp_path, monkeypatch):
    """An independent calculation of N and K for a one-column CSV whose kept rows pass K."""
    monkeypatch.setattr(sheet_render, "KEPT_TOTAL", 200_000)
    rows = 30_000
    text = "".join(f"{value}\n" for value in range(1, rows + 1)).encode()
    result, events_csv, _ = convert(tmp_path, text, "csv", name="one.csv")
    assert result.outcome == "done", result.reason
    body = result.markdown.split("\n---\n\n", 1)[1]
    start, end = "<!--mdfy-csv-0-rows-->\n", "<!--mdfy-csv-0-rows-end-->\n"
    area_start = body.index(start)
    area_end = body.index(end) + len(end) + 1  # the area ends with its blank line
    native = len(body.encode()) - len(body[area_start:area_end].encode()) - len(
        re.search(r"\*Not in this note:.*\*", body).group().encode())
    # N: every byte but the kept units, the omission line at its longest and the delimiter lines of the first row
    longest = len(sheet_render.LONGEST_OMISSION.encode())  # its separator is the area's blank line
    prefix_width = len("mdfy-csv-") + 6 + 1
    fixed = native + longest
    budget = max(0, 200_000 - fixed - 0)
    stated = next(e for e in events_csv if e.block == "CSV_KEPT_BUDGET").facts
    assert int(stated["native_bytes"]) == fixed and int(stated["budget"]) == budget  # N is the hand sum
    assert body[area_end - 2:area_end] == "\n\n" and body[area_end - 3] != "\n" and body[area_end:].startswith("*Not in")
    # unit sizes in note order
    first_extra = len(f"<!--{'x' * prefix_width}rows-->".encode()) - 0
    del first_extra
    start_line = f"<!--{'x' * prefix_width}rows-->"
    end_line = f"<!--{'x' * prefix_width}rows-end-->"
    # (the area start is preceded by the separator counted in N)
    extra_first = len(start_line) + 1 + len(end_line) + 1 + 1  # the blank line before the area is in N
    header = len("| # | A |") + 1 + len("| --- | --- |") + 1
    used, placed, block = 0, 0, 0
    last = None
    for index in range(51, rows - 5 + 1):
        line = len(f"| {index} | {index} |") + 1
        size = line
        if placed == 0:
            size += extra_first
        if block == 0:
            size += header + (1 if placed else 0)  # and the blank line before every block but the first
        if used + size > budget:
            break
        used += size
        placed += 1
        block = header if block == 0 else block
        block += line
        last = index
        if block >= 8192:
            block = 0
    rows_in_note = [int(m) for m in re.findall(r"^\| (\d+) \|", body[area_start:area_end], re.M)]
    assert rows_in_note[-1] == last
    planned = rows - 55
    omission = re.search(r"\*Not in this note: (\d+) kept rows and (\d+) other kept items of this sheet\*", body)
    assert omission and int(omission.group(1)) == planned - placed and int(omission.group(2)) == 0
    assert f"{planned} rows*" in body


def one_column_with_picture(rows, picture=True, alt=None):
    """A workbook twin of the one-column CSV table, with one qualifying picture beside it."""
    book = fixtures.Book()
    book.defaults["png"] = "image/png"
    cells = [fixtures.row(index, fixtures.c(f"A{index}", index)) for index in range(1, rows + 1)]
    after = ""
    rels = None
    if picture:
        book.part("xl/media/image1.png", fixtures.digits_png("4821"))
        book.part("xl/drawings/drawing1.xml", fixtures.drawing_xml([fixtures.anchor(fixtures.pic(2, "rId1", alt=alt))]),
                  fixtures.DRAWING_CT)
        book.part("xl/drawings/_rels/drawing1.xml.rels",
                  fixtures.rels_xml([("rId1", f"{fixtures.REL}/image", "../media/image1.png", False)]))
        after = '<drawing r:id="rIdD"/>'
        rels = [("rIdD", f"{fixtures.REL}/drawing", "../drawings/drawing1.xml", False)]
    book.sheet("T", fixtures.sheet_xml(cells, after=after), rels=rels)
    return book.build()


def test_a_picture_costs_160_bytes_of_the_kept_budget_and_a_reading_changes_no_row(tmp_path, monkeypatch):
    from pptx_support import Loopback

    monkeypatch.setattr(sheet_render, "KEPT_TOTAL", 300_000)
    plain, events_plain, _ = convert(tmp_path, one_column_with_picture(30_000), "xlsx", roles=ModelRoles())
    none, events_none, _ = convert(tmp_path, one_column_with_picture(30_000, picture=False), "xlsx",
                                   roles=ModelRoles())
    budget = lambda events: int(next(e for e in events if e.block == "XLSX_KEPT_BUDGET").facts["budget"])  # noqa: E731
    assert budget(events_none) - budget(events_plain) == 160
    _, events_alt, _ = convert(tmp_path, one_column_with_picture(30_000, alt="Gauge"), "xlsx", roles=ModelRoles())
    assert budget(events_none) - budget(events_alt) == 160 + len("\n\nAlt text: Gauge")
    server = Loopback(lambda body: (__import__("json").dumps({"text": "r" * 30_000, "claims": [], "credits": []}), 200))
    read, _, _ = convert(tmp_path, one_column_with_picture(30_000), "xlsx", roles=server.roles())
    server.close()
    assert len(server.requests) == 1 and read.summary["model_read"] == 1

    def kept_rows(result):
        body = result.markdown
        area = body[body.index("<!--mdfy-xlsx-0-rows-1-->"):]
        return [int(m) for m in re.findall(r"^\| (\d+) \|", area.split("<!--mdfy-xlsx-0-rows-1-end-->")[0], re.M)]

    assert kept_rows(read) == kept_rows(plain) and len(kept_rows(plain)) > 1000
    assert "*Not in this note:" in plain.markdown and "*Not in this note:" in read.markdown


def test_every_sheet_has_one_heading_even_when_an_omission_line_follows_an_area(tmp_path, monkeypatch):
    from markdown_it import MarkdownIt
    monkeypatch.setattr(sheet_render, "KEPT_TOTAL", 1_200_000)
    sheets = [(f"S{i}", 2_000, 10, "") for i in range(1, 25)]
    result, _ = run(tmp_path, sheets)
    assert result.summary["rows_omitted"] > 0
    body = result.markdown.split("\n---\n\n", 1)[1]
    assert not re.search(r"\*## Sheet", body) and "*Not in this note:" in body
    tokens = MarkdownIt().parse(body)
    headings = [t for t, nxt in zip(tokens, tokens[1:]) if t.type == "heading_open" and t.tag == "h2"]
    assert len(headings) == 24
    assert len(re.findall(r"^## Sheet \d+", body, re.M)) == 24
    for match in re.finditer(r"\*Not in this note:[^\n]*\*", body):
        assert body[match.end():match.end() + 2] in ("\n\n", "\n")
        assert body[match.end():].startswith("\n\n") or match.end() == len(body.rstrip("\n"))


def test_a_300_column_profile_is_cut_into_row_blocks_of_8192_bytes(tmp_path):
    path = tmp_path / "w300.xlsx"
    book = xlsxwriter.Workbook(path, {"constant_memory": True})
    sheet = book.add_worksheet("W")
    for row in range(60):
        for col in range(300):
            sheet.write_string(row, col, ("|" * 40) + f"{row:02d}{col:03d}")
    book.close()
    result, events, _ = convert(tmp_path, path.read_bytes(), "xlsx", roles=ModelRoles())
    assert next(e for e in events if e.block == "XLSX_SHEET_READ").facts["form"] == "large"
    body = result.markdown
    assert "Columns not profiled: 44" in body
    profile = body[body.index("| Column |"):body.index("Columns not profiled")]
    blocks = re.split(r"\n\n(?=\| Column \|)", profile.strip())
    assert len(blocks) > 1
    assert sum(len(re.findall(r"^\| [A-Z]+ \|", b, re.M)) for b in blocks) == 256
    for b in blocks:
        assert b.startswith("| Column |")
        lines = b.split("\n")
        assert len("\n".join(lines[:-1]).encode()) < 8192 or len(lines) == 3


def test_the_form_switch_with_seven_sheets_of_232_kb(tmp_path):
    result, events = run(tmp_path, [(f"S{i}", 1_500, 10, "x" * 24) for i in range(1, 8)])
    forms = [e.facts["form"] for e in events if e.block == "XLSX_SHEET_READ"]
    assert forms == ["full"] * 6 + ["large"]


def test_too_many_drawing_objects_are_refused(tmp_path, monkeypatch):
    from memory_os.converters import xlsx
    monkeypatch.setattr(xlsx, "MAX_DRAWING_OBJECTS", 3)
    book = fixtures.Book()
    book.sheet("S", fixtures.sheet_xml([fixtures.row(1, fixtures.c("A1", 1))], after='<drawing r:id="rIdD"/>'),
               rels=[("rIdD", f"{fixtures.REL}/drawing", "../drawings/drawing1.xml", False)])
    book.part("xl/drawings/drawing1.xml", fixtures.drawing_xml(
        [fixtures.anchor(fixtures.connector(i + 2)) for i in range(4)]), fixtures.DRAWING_CT)
    result, events, _ = convert(tmp_path, book.build(), "xlsx", roles=ModelRoles())
    assert result.reason == "xlsx_limit" and events[[e.block for e in events].index("FAILED")].facts["limit_kind"] == \
        "drawing_objects"


def test_one_blank_line_follows_an_area_and_n_is_the_sum_of_what_is_written(tmp_path, monkeypatch):
    monkeypatch.setattr(sheet_render, "KEPT_TOTAL", 2_100_000)
    result, events = run(tmp_path, [(f"S{i}", 2_000, 10, "") for i in range(1, 11)])
    body = result.markdown.split("\n---\n\n", 1)[1]
    ends = [m.end() for m in re.finditer(r"<!--mdfy-xlsx-0-rows-\d+-end-->", body)]
    assert ends
    for end in ends:
        assert re.match(r"\n\n(?!\n)", body[end:]), repr(body[end:end + 12])
    assert "\n\n\n" not in body
    stated = int(next(e for e in events if e.block == "XLSX_KEPT_BUDGET").facts["native_bytes"])
    omission = re.findall(r"\*Not in this note:[^\n]*\*", body)
    kept = [m for m in re.finditer(r"<!--mdfy-xlsx-0-rows-(\d+)-->.*?<!--mdfy-xlsx-0-rows-\1-end-->\n\n?", body, re.S)]
    written = len(body.encode()) - sum(len(m.group().encode()) for m in kept) - sum(len(o.encode()) for o in omission)
    areas = len(re.findall(r"kept below, not sent to the text model", body))
    assert areas >= len(kept) >= 1
    anchors = len(re.findall(r'<a id="mdfy-xlsx-0-s', body))  # counted at 6 digits: five bytes more than written
    final_lf = 0 if body.endswith("\n\n") else 1  # the body ends with its last area's blank line: no extra line feed
    assert stated == written + len(sheet_render.LONGEST_OMISSION.encode()) * areas + 5 * anchors + (1 - final_lf)
