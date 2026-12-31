"""Invented originals and controlled Docling and page replies, through both preparation paths."""

import base64
import io
import json
from hashlib import sha256

import pytest
from PIL import Image, ImageDraw, ImageFont

from memory_os import harness_structured, visual_input
from memory_os.converters import docling_comparison as cmp, docling_image_trial as image, docling_office_trial as office
from memory_os.markdown_escape import escape_block
from memory_os.notes import split_note
from memory_os.visual_evidence import complete_text
from test_docling_default import isolated_route  # noqa: F401
from test_docling_image_trial import worker_reply
from test_harness_amendment10 import EPOCH, PAGE, UNIT, VERSIONS
from test_harness_amendment10_kinds import receipts, written


def original(kind, lines):
    page = Image.new("RGB", (595, 842), "white")
    try:
        font = ImageFont.truetype("Arial.ttf", 15)
    except OSError:
        font = ImageFont.load_default()
    draw = ImageDraw.Draw(page)
    for number, line in enumerate(lines):
        draw.text((20, 15 + number * 25), line, font=font, fill="black")
    png, source = io.BytesIO(), io.BytesIO()
    page.save(png, "PNG")
    page.save(source, "PDF" if kind == "pdf" else "PNG", resolution=72, creationDate=None, modDate=None)
    return png.getvalue(), source.getvalue()


def convert(tmp_path, monkeypatch, kind, local, scan, printed, headings=0):
    """The first `headings` rows of the local reading are headings."""
    folder = receipts(tmp_path)
    png, source = original(kind, printed)
    path, digest = written(tmp_path, "scan." + ("pdf" if kind == "pdf" else "png"), source)
    calls, decisions = [], []

    def trace(level, block, **fields):
        if block == "SCAN_RECONCILED":
            decisions.append(fields)

    def read(unit, ordinal, picture, *args, **kwargs):
        calls.append((ordinal, kwargs["mode"], sha256(picture.data).hexdigest()))
        text = scan if kwargs["mode"] == "scan" else "A visible caption."
        return visual_input.VisualReading(text=text, claims=[], credits=[])

    def box(y, bottom):
        return {"page": 1, "bbox": {"l": 0, "r": 595, "t": y, "b": bottom, "coord_origin": "TOPLEFT"}}

    def worker(trial, form, raw, **options):
        result = worker_reply(raw) if kind == "image" else {
            "versions": VERSIONS, "metrics": {"transport_sha256": sha256(raw).hexdigest()}}
        rows = [{"id": f"#/texts/{i}", "kind": "heading" if i < headings else "paragraph", "text": line,
                 "location": box(10+i*25, 32+i*25)} for i, line in enumerate(local)]
        if kind == "pdf":
            rows.insert(0, {"id": "full-page-scan:1", "kind": "picture", "supplement": True,
                            "image": base64.b64encode(png).decode(), "location": box(0, 842)})
        return dict(result, items=rows, chunks=[[row["id"]] for row in rows])

    monkeypatch.setattr(visual_input, "read_visual", read)
    monkeypatch.setattr(visual_input.VisualSession, "admit", lambda *a, **k: None)
    monkeypatch.setattr(cmp, "read_worker", worker)
    cfg = cmp.Trial(folder, folder / "python", folder / "tokenizer",
                    image.MODE if kind == "image" else office.MODE, default=True)
    if kind == "image":
        note, _, proof = image.prepare(cfg, path, digest, EPOCH, UNIT, PAGE, trace, confirm_attempt=lambda: None)
    else:
        note, _, proof = cmp.prepare_office(cfg, path, kind, digest, EPOCH, UNIT, PAGE, trace)
    report = harness_structured.load_receipt({"kind": kind, "sha256": digest, "epoch": EPOCH}, note, proof)
    retry = {"kind": kind, "sha256": digest, "epoch": EPOCH + 1}
    assert harness_structured.load_receipt(retry, note, {**proof, "epoch": EPOCH + 1, "base_epoch": EPOCH}) == report
    body = split_note(note)[1].encode()
    assert sha256(path.read_bytes()).hexdigest() == digest
    assert sha256(body).hexdigest() == report["markdown_sha256"]
    assert report["status"] == "ready"
    assert [(n, mode) for n, mode, _ in calls] == ([(1, "scan")] if kind == "pdf" else [(1, "scan"), (1, "describe")])
    assert all(body[row["start_byte"]:row["end_byte"]].decode() for row in report["items"])
    assert b"".join(body[c["start_byte"]:c["end_byte"]] for c in report["chunks"]) == body
    spans = harness_structured.source_spans(body, report)
    eligible = "".join(body[s["start_byte"]:s["end_byte"]].decode() for s in spans if s["eligible"])
    return body, eligible, report, decisions


@pytest.mark.parametrize("kind", ["image", "pdf"])
def test_one_shared_line_and_two_unique_lines(tmp_path, monkeypatch, kind, isolated_route):  # noqa: F811
    printed = ["Только слева", "Әдіс *құны* 410", "Только справа"]
    result = convert(tmp_path, monkeypatch, kind, [printed[0], "Әдіс  *құны* 410"], "\n".join(printed[1:]), printed)
    body, eligible, report, decisions = result
    for text in printed:
        expected = escape_block(text)
        assert body.decode().count(expected) == eligible.count(expected) == 1
    assert "Visual transcription" not in eligible and "Picture 1" not in eligible
    shared, = [i for i in report["items"] if i["location"].get("scan_match") == "paired"]
    assert "bbox" in shared["location"] and shared["location"]["origins"] == ["ocr", "page_model"]
    assert body[shared["start_byte"]:shared["end_byte"]].decode() == escape_block(printed[1])
    last, = [i for i in report["items"] if body[i["start_byte"]:i["end_byte"]].decode() == printed[2]]
    assert "bbox" not in last["location"]
    assert len(decisions) == 1 and decisions[0]["paired"] == 1
    assert not any(line in json.dumps(decisions, ensure_ascii=False) for line in printed)
    assert "uncertain" not in eligible


def test_unique_partition_and_protected_quote():
    answer = {"text": "ҚазанАймақ", "lines": ["Қазан", "Аймақ"], "claims": [], "credits": []}
    assert complete_text(answer)[0]["text"] == "Қазан\nАймақ"
    refused = {**answer, "claims": [{"quote": "занАйм"}]}
    assert complete_text(refused)[0]["text"].startswith(answer["text"])
    ambiguous = {**answer, "claims": [{"quote": "Қаза"}, {"quote": "нАймақ"}]}
    assert complete_text(ambiguous)[0]["text"].startswith(answer["text"])
    assert complete_text(answer, limit=len(answer["text"]))[0]["text"] == answer["text"]


@pytest.mark.parametrize("kind", ["image", "pdf"])
@pytest.mark.parametrize("lines", [
    ["Бюджет 700 ₸", "Договор готов", "Договор готов"],
    ["Алматы", "Қойма", "Әдіс"],
])
def test_equal_lists_keep_order_multiplicity_and_ranges(tmp_path, monkeypatch, kind, lines, isolated_route):
    scan = "\r\n".join(lines)
    body, eligible, report, facts = convert(tmp_path, monkeypatch, kind, lines, scan, lines)
    assert facts[0]["paired"] == len(lines)
    assert "Uncertain alignment" not in body.decode()
    for line in lines:
        assert body.decode().count(line) == eligible.count(line) == lines.count(line)
    matches = [r for r in report["items"] if r["location"].get("origins")]
    assert [body[r["start_byte"]:r["end_byte"]].decode() for r in matches] == lines
    assert [r["location"]["bbox"]["t"] for r in matches] == [10 + i * 25 for i in range(len(lines))]
    for group in report["metrics"]["projected_proposals"]:
        assert len(group) == len(set(group)) and set(group) <= {r["id"] for r in report["items"]}
    again, _, repeat, _ = convert(tmp_path, monkeypatch, kind, lines, scan, lines)
    assert again == body and report["items"] == repeat["items"]


@pytest.mark.parametrize("local, scan, pairs", [
    (["Работа", "Работа"], ["Работа"], 0),
    (["Билет 43", "Сумма 80"], ["Билет 43", "Сумма 90"], 1),
    (["Aрка", "План"], ["Арка", "План на год"], 0),
    (["Цена", "Срок"], ["Срок", "Цена"], 0),
    (["Цена", "42"], ["42", "Время"], 0),
    (["Окно.", "Площадь"], ["Окно", "площадь"], 0),
    (["Раз", "Все", "Раз", "Конец"], ["Раз", "Конец"], 1),
    (["Приход", "Остаток", "Итог"], ["Выход", "Остаток", "Срок"], 1),
])
def test_alternatives_stay_separate(tmp_path, monkeypatch, local, scan, pairs, isolated_route):
    body, eligible, report, decisions = convert(tmp_path, monkeypatch, "image", local, "\n".join(scan), local + scan)
    assert decisions[0]["paired"] == pairs
    assert "Uncertain alignment" in body.decode() and "Uncertain alignment" not in eligible
    for origin, expected in (("ocr", local), ("page_model", scan)):
        rows = [r for r in report["items"] if origin in r["location"].get("origins", [])]
        assert [body[row["start_byte"]:row["end_byte"]].decode() for row in rows] == expected
    assert decisions[0]["retained"] == len(local) + len(scan) - pairs


@pytest.mark.parametrize("printed", [
    ["Report on the stores", "of the northern yard", "Ropes arrive on Monday"],
    ["Есеп *қойма*", "туралы", "2 бөлім", "Ropes arrive on Monday"],
    ["Report on the stores", "of the northern yard"],      # a title page: nothing but the heading
], ids=["two-lines", "three-lines", "title-page"])
def test_a_heading_printed_on_several_lines_is_in_the_note_once(tmp_path, monkeypatch, printed, isolated_route):  # noqa: F811
    lines = [line for line in printed if line != "Ropes arrive on Monday"]
    heading, rest = " ".join(lines), printed[len(lines):]
    body, eligible, report, decisions = convert(
        tmp_path, monkeypatch, "pdf", [heading, *rest], "\n".join(printed), printed, headings=1)
    for text in (heading, *rest):
        assert body.decode().count(escape_block(text)) == eligible.count(escape_block(text)) == 1
    assert "Uncertain alignment" not in body.decode() and decisions[0]["uncertain"] == 0
    assert decisions[0]["paired_scan"] == decisions[0]["scan_lines"] == len(printed)
    row, = [row for row in report["items"] if row["kind"] == "heading" and row["location"].get("origins")]
    assert row["location"]["origins"] == ["ocr", "page_model"] and row["location"]["bbox"]["t"] == 10
    assert body[row["start_byte"]:row["end_byte"]].decode() == f"# {escape_block(heading)}"


@pytest.mark.parametrize("text, scan", [
    ("Stores of the yard", ["Stores of the", "northern yard"]),      # the readings differ
    ("Stores of the yard", ["Stores of the"]),                       # a line is missing in one of them
    ("Stores of the", ["Stores of the yard", "Ropes"]),
    ("Stores", ["Stores Ropes"]),                                    # one reading joins the heading and the text below it
    ("Stores\nRopes", ["Stores Ropes and bells"]),
    ("Stores of\nthe yard", ["the yard", "Stores of"]),
])
def test_a_heading_that_the_readings_give_differently_stays_in_both(text, scan):
    from memory_os.converters import scan_merge
    rows = [{"id": "h", "kind": "heading", "text": text, "location": {"page": 1, "bbox": {}}},
            {"id": "p", "kind": "paragraph", "text": "Ropes", "location": {"page": 1}}]
    facts = []
    merged = scan_merge.reconcile(rows, "\n".join(scan), {"page": 1}, "p", "ocr", facts)
    texts = [row["text"] for row in merged]
    assert text in texts and all(line in texts for line in scan)
    assert any(line.startswith("Uncertain alignment") for line in texts) and facts[0]["uncertain"] > 0


def test_a_heading_kept_on_two_lines_by_both_readings_leaves_nothing_uncertain():
    from memory_os.converters import scan_merge
    facts = []
    merged = scan_merge.reconcile([{"id": "h", "kind": "heading", "text": "Stores of\nthe yard", "location": {"page": 1}}],
                                  "Stores of the yard", {"page": 1}, "p", "ocr", facts)
    assert [row["text"] for row in merged] == ["Stores of the yard"] and facts[0]["uncertain"] == 0
    assert (facts[0]["local_lines"], facts[0]["paired_local"], facts[0]["paired_scan"]) == (2, 2, 1)


def test_cell_and_independent_region_are_not_plain_lines():
    from memory_os.converters import scan_merge
    cells = [{"id": "table", "kind": "table", "rows": [[{"text": "42"}, {"text": "42"}]], "location": {}}]
    regions = [{"id": "separate", "kind": "paragraph", "text": "Счёт", "location": {"picture": "#/pictures/1"}}]
    facts = []
    merged = scan_merge.reconcile(cells + regions, "42\nСчёт", {"page": 1}, "p", "ocr", facts)
    assert facts[0]["paired"] == 0
    assert [row["rows"] for row in merged if "rows" in row] == [cells[0]["rows"]]
    assert [r["text"] for r in merged if r.get("text") == "Счёт"] == ["Счёт", "Счёт"]


@pytest.mark.parametrize("failure", [True, False])
def test_approved_local_reader_and_ocr_fallback(tmp_path, monkeypatch, failure, isolated_route):
    from memory_os.converters import granite_route
    from test_docling_image_trial import granite_on

    local = "План местный"
    ocr = "План исходный"
    selected = ocr if failure else local
    failed = granite_route.GraniteFailure("granite_worker_timeout") if failure else None
    calls = granite_on(monkeypatch, texts=[local], failure=failed)
    try:
        body, eligible, report, decisions = convert(tmp_path, monkeypatch, "image", [ocr], selected, [selected])
    finally:
        granite_route.reset()
    assert len(calls) == 1 and body.decode().count(selected) == eligible.count(selected) == 1
    assert decisions[0]["reader"] == ("ocr" if failure else "granite")
    assert decisions[0]["paired"] == 1
    if not failure:
        assert ocr not in body.decode() and "local model" not in eligible
    assert {r for chunk in report["metrics"]["projected_proposals"] for r in chunk} <= {i["id"] for i in report["items"]}
