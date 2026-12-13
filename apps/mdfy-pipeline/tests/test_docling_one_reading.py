"""T-114 (SPEC-090 amendment 2, DEC-086): local OCR reads Cyrillic, and a scanned page the page model read keeps one
reading.

The pure tests run everywhere. The worker tests run the pinned local Docling interpreter, as `test_docling_holds_a10.py`
does (`MEMORY_OS_T325_PYTHON`, `MEMORY_OS_T325_TOKENIZER` and the macOS sandbox; they skip without them), on an invented
Russian scan the test draws itself; the page job is stubbed, so no model is called and nothing leaves the machine."""

import importlib.util
import io
import json
import re
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from memory_os import visual_input
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note

import test_docling_holds_a10 as a10

CHILD = Path(cmp.__file__).with_name("docling_structured_child.py")
FONT = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
CYRILLIC_RECOGNIZER_SHA256 = "90f761b4bfcce0c8c561c0cb5c887b0971d3ec01c32164bdf7374a35b0982711"
LINES = [
    "Протокол собрания читателей сельской библиотеки",
    "Дата: 14 марта 2026 года. Место: село Акжар, библиотека.",
    "Председатель: Даурен Альжанов. Секретарь: Айгерим Сапарова.",
    "1. Слушали отчёт о работе библиотеки за зимний сезон.",
    "За три месяца выдано 412 книг, записались 37 новых читателей.",
    "2. Решили открыть кружок чтения для школьников по субботам.",
    "Ответственный: Даурен Альжанов, срок — до 1 апреля 2026 года.",
    "3. Разное. Просить акимат выделить средства на новые полки.",
    "Смета: 85 000 тенге. Голосовали: за — 12, против — 0.",
    "Следующее собрание назначено на 5 мая 2026 года.",
]


def child():
    spec = importlib.util.spec_from_file_location("one_reading_child", CHILD)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_worker_names_the_cyrillic_recognizer_and_turns_the_orientation_classifier_off():
    worker = child()
    assert worker.OCR_MODELS["rec_model_path"] == "cyrillic_PP-OCRv5_rec_mobile.onnx"
    assert worker.OCR_MODELS["det_model_path"] == "PP-OCRv6_det_small.onnx"
    assert worker.OCR_ORIENTATION_CLASSIFIER is False


OPTIONS_PROBE = """
import importlib.util, json, sys, tempfile
from pathlib import Path
spec = importlib.util.spec_from_file_location("child", sys.argv[1])
child = importlib.util.module_from_spec(spec)
spec.loader.exec_module(child)
with tempfile.TemporaryDirectory() as artifacts:
    ocr = child.pdf_options(Path(artifacts), {}).pipeline_options.ocr_options
    print(json.dumps({"use_cls": ocr.use_cls, "rec": Path(ocr.rec_model_path).name, "det": Path(ocr.det_model_path).name}))
"""


@a10.needs_worker
def test_the_options_the_worker_builds_carry_the_cyrillic_recognizer_and_no_classifier():
    environment = {"PATH": "/usr/bin:/bin", "HF_HUB_CACHE": str(Path.home() / ".cache/huggingface/hub"), "HF_HUB_OFFLINE": "1"}
    reply = subprocess.run([a10.PYTHON, "-I", "-B", "-c", OPTIONS_PROBE, str(CHILD)], env=environment,
                           capture_output=True, check=True, timeout=120)
    options = json.loads(reply.stdout.decode().strip().splitlines()[-1])
    assert options == {"use_cls": False, "rec": "cyrillic_PP-OCRv5_rec_mobile.onnx", "det": "PP-OCRv6_det_small.onnx"}


def items_of_two_pages():
    box = {"l": 0, "t": 0, "r": 10, "b": 10, "coord_origin": "TOPLEFT"}
    return [
        {"id": "full-page-scan:1", "kind": "picture", "location": {"page": 1, "picture": 1, "bbox": box}},
        {"id": "#/texts/0", "kind": "paragraph", "location": {"page": 1, "bbox": box}},
        {"id": "#/tables/0", "kind": "table", "location": {"page": 1, "bbox": box}},
        {"id": "#/texts/1", "kind": "paragraph", "location": {"page": 2, "bbox": box}},
    ]


def admission(outcome):
    return SimpleNamespace(pictures=[{"picture": 1, "page": 1, "outcome": outcome}])


def test_a_read_scan_drops_its_pages_ocr_items_and_names_the_scan_for_them():
    kept, replaced, facts = office.keep_one_reading(items_of_two_pages(), "pdf", admission("read"))
    assert [item["id"] for item in kept] == ["full-page-scan:1", "#/texts/1"]
    assert replaced == {"#/texts/0": "full-page-scan:1", "#/tables/0": "full-page-scan:1"}
    assert facts == {"pages": 1, "items": 2, "unread": 0}


@pytest.mark.parametrize("outcome", ["visual_unread", "not_issued", None])
def test_a_scan_the_page_model_did_not_read_keeps_its_ocr_items(outcome):
    items = items_of_two_pages()
    kept, replaced, facts = office.keep_one_reading(items, "pdf", admission(outcome))
    assert kept == items and replaced == {}
    assert facts == {"pages": 0, "items": 0, "unread": 1}


def test_a_figure_inside_a_read_scan_stays_and_only_the_read_scans_page_loses_its_ocr():
    box = {"l": 0, "t": 0, "r": 10, "b": 10, "coord_origin": "TOPLEFT"}
    items = [
        {"id": "full-page-scan:1", "kind": "picture", "location": {"page": 1, "picture": 1, "bbox": box}},
        {"id": "#/pictures/0", "kind": "picture", "location": {"page": 1, "picture": 2, "bbox": box}},
        {"id": "#/texts/0", "kind": "heading", "location": {"page": 1, "bbox": box}},
        {"id": "full-page-scan:2", "kind": "picture", "location": {"page": 2, "picture": 3, "bbox": box}},
        {"id": "#/texts/1", "kind": "paragraph", "location": {"page": 2, "bbox": box}},
    ]
    slots = SimpleNamespace(pictures=[{"picture": 1, "outcome": "read"}, {"picture": 2, "outcome": "read"},
                                      {"picture": 3, "outcome": "model_budget"}])
    kept, replaced, facts = office.keep_one_reading(items, "pdf", slots)
    assert [item["id"] for item in kept] == ["full-page-scan:1", "#/pictures/0", "full-page-scan:2", "#/texts/1"]
    assert replaced == {"#/texts/0": "full-page-scan:1"}
    assert facts == {"pages": 1, "items": 1, "unread": 1}


def test_a_pdf_without_a_full_page_scan_and_other_kinds_are_untouched():
    items = items_of_two_pages()[1:]
    assert office.keep_one_reading(items, "pdf", admission("read")) == (items, {}, None)
    picture = [{"id": "#/pictures/0", "kind": "picture", "location": {"page": 1, "picture": 1}}]
    assert office.keep_one_reading(picture + items, "pdf", admission("read")) == (picture + items, {}, None)
    assert office.keep_one_reading(items_of_two_pages(), "docx", admission("read"))[1:] == ({}, None)


@pytest.fixture
def stub_page_job(monkeypatch):
    """The page job answers every picture with one plain line; no model is called (as in test_docling_holds_a10)."""
    calls = []

    def read_visual(unit, ordinal, picture, native_text, session, trace, **options):
        calls.append(ordinal)
        return visual_input.VisualReading(text=f"Reading of picture {len(calls)}.", claims=[], credits=[])

    monkeypatch.setattr(visual_input, "read_visual", read_visual)
    monkeypatch.setattr(visual_input.VisualSession, "admit", lambda self, *a, **k: None, raising=False)
    return calls


def russian_scan():
    from PIL import Image, ImageDraw, ImageFont
    page = Image.new("L", (1654, 2339), 250)
    draw = ImageDraw.Draw(page)
    font = ImageFont.truetype(str(FONT), 38)
    for number, line in enumerate(LINES):
        draw.text((140, 200 + 78 * number), line, font=font, fill=25)
    data = io.BytesIO()
    page.save(data, "PDF", resolution=200)
    return data.getvalue()


def words(text):
    return set(re.findall(r"\w+", text.lower()))


needs_font = pytest.mark.skipif(not FONT.is_file(), reason="the Cyrillic font of the invented scan is not on this Mac")


@a10.needs_worker
@needs_font
def test_a_russian_scan_without_a_page_model_reads_cyrillic_and_leaves_no_tail(tmp_path, monkeypatch):
    markdown, receipt, events = a10.convert(tmp_path, "pdf", russian_scan(), monkeypatch=monkeypatch, roles=ModelRoles())
    assert receipt["versions"]["pdf_artifact_sha256"]["rec_model_path"] == CYRILLIC_RECOGNIZER_SHA256
    printed = words(" ".join(LINES))
    assert len(printed & words(markdown)) >= 0.9 * len(printed)
    body = split_note(markdown)[1].encode()
    texts = [body[i["start_byte"]:i["end_byte"]].decode() for i in receipt["items"] if i["kind"] != "picture"]
    assert texts and all(re.search(r"[^\W\d_]", text) for text in texts)
    assert events.of("DOCLING_SCAN_OCR_DROPPED") == [{"pages": 0, "items": 0, "unread": 1}]


@a10.needs_worker
@needs_font
def test_a_russian_scan_the_page_model_read_keeps_only_that_reading(tmp_path, monkeypatch, stub_page_job):
    markdown, receipt, events = a10.convert(tmp_path, "pdf", russian_scan(), monkeypatch=monkeypatch)
    assert stub_page_job == [1]
    assert [item["id"] for item in receipt["items"]] == ["full-page-scan:1"]
    assert "Reading of picture 1." in markdown and "Альжанов" not in markdown
    [dropped] = events.of("DOCLING_SCAN_OCR_DROPPED")
    assert dropped["pages"] == 1 and dropped["items"] > 0 and dropped["unread"] == 0
    assert receipt["status"] == "ready"
    assert receipt["metrics"]["projected_proposals"] and all(
        proposal == ["full-page-scan:1"] for proposal in receipt["metrics"]["projected_proposals"])


@a10.needs_worker
def test_a_pdf_of_native_pages_around_a_read_scan_keeps_valid_chunks(tmp_path, monkeypatch, stub_page_job):
    markdown, receipt, events = a10.convert(tmp_path, "pdf", a10.measure.build_pdf(3, scanned=(2,)), monkeypatch=monkeypatch)
    [dropped] = events.of("DOCLING_SCAN_OCR_DROPPED")
    assert dropped["pages"] == 1 and dropped["unread"] == 0
    on_scan = [item["id"] for item in receipt["items"] if item["location"].get("page") == 2]
    assert on_scan == ["full-page-scan:2"]
    assert {item["location"].get("page") for item in receipt["items"]} >= {1, 3}
    assert receipt["status"] == "ready" and receipt["chunks"]
    ids = {item["id"] for item in receipt["items"]}
    assert all(ref in ids for proposal in receipt["metrics"]["projected_proposals"] for ref in proposal)
