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

from memory_os.door import UNIT_IDENTIFIERS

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


# ---- SPEC-115: a local model reads the scans the page model did not read ----

import functools
import os

from memory_os.converters import granite_child, granite_route as granite

GRANITE_PYTHON = os.environ.get("MEMORY_OS_GRANITE_PYTHON", "")
GRANITE_WEIGHTS = os.environ.get("MEMORY_OS_GRANITE_WEIGHTS", "")
needs_granite = pytest.mark.skipif(
    not (GRANITE_PYTHON and GRANITE_WEIGHTS and Path(GRANITE_PYTHON).is_file() and Path(GRANITE_WEIGHTS).is_dir()),
    reason="the Granite runtime (MEMORY_OS_GRANITE_PYTHON, MEMORY_OS_GRANITE_WEIGHTS) is not configured")

@functools.cache
def the_scan():
    """One invented scan for the test: drawn again, a PDF would carry another date and so another digest."""
    return russian_scan()


READ = ["Протокол собрания читателей", "Дата: 14 марта 2026 года.", "Председатель: Даурен Альжанов."]


class FakeReading:
    def __init__(self, page, ids, items):
        self.ordinal, self.ids, self.items, self.outcome = page, ids, items, "read"


def granite_items(page, *texts):
    items = [{"id": f"granite:{page}:{n}", "kind": "paragraph", "text": text,
              "location": {"page": page, "origin": "granite"}} for n, text in enumerate(texts, 1)]
    return FakeReading(page, [item["id"] for item in items], items)


@pytest.fixture(autouse=True)
def faithful_unit_trace(monkeypatch):
    """The conversions of this file trace as the door's unit does: the identifiers of `door.UNIT_IDENTIFIERS` go with
    every line, so a fact of the same name is a duplicate keyword (TypeError). Lines are kept without them."""
    class Faithful(a10.Events):
        def __call__(self, importance, block, /, **facts):
            self._record(importance, block, **dict.fromkeys(UNIT_IDENTIFIERS, "x"), **facts)

        def _record(self, importance, block, **facts):
            super().__call__(importance, block, **{k: v for k, v in facts.items() if k not in UNIT_IDENTIFIERS})

    monkeypatch.setattr(a10, "Events", Faithful)


@pytest.fixture(autouse=True)
def granite_off():
    granite.reset()
    yield
    granite.reset()


def test_a_page_granite_read_loses_its_ocr_items_and_the_scan_is_followed_by_the_granite_items():
    items = items_of_two_pages()
    reading = granite_items(1, "alpha", "beta")
    kept, replaced, facts = office.keep_one_reading(items, "pdf", admission(None), {1: reading})
    assert [item["id"] for item in kept] == ["full-page-scan:1", "granite:1:1", "granite:1:2", "#/texts/1"]
    assert replaced == {"#/texts/0": ["granite:1:1", "granite:1:2"], "#/tables/0": ["granite:1:1", "granite:1:2"]}
    assert facts == {"pages": 0, "local": 1, "items": 2, "unread": 0}


def test_the_log_line_has_local_only_when_the_route_is_on_and_a_page_the_page_model_read_is_never_taken():
    assert "local" not in office.keep_one_reading(items_of_two_pages(), "pdf", admission(None))[2]
    kept, replaced, facts = office.keep_one_reading(items_of_two_pages(), "pdf", admission(None), {})
    assert facts == {"pages": 0, "local": 0, "items": 0, "unread": 1} and replaced == {}
    kept, replaced, facts = office.keep_one_reading(items_of_two_pages(), "pdf", admission("read"),
                                                    {1: granite_items(1, "alpha")})
    assert replaced == {"#/texts/0": "full-page-scan:1", "#/tables/0": "full-page-scan:1"}
    assert facts == {"pages": 1, "local": 0, "items": 2, "unread": 0}
    assert "granite:1:1" not in [item["id"] for item in kept]


def on_granite(monkeypatch, replies):
    """Granite on, with a worker that answers each page with the next of `replies` (a list of blocks, or an error)."""
    granite.install(granite.State("/granite/python", "/granite/weights", "available", "-"))
    calls = []

    def call_worker(state, pages, budget):
        calls.append([key for key, _, _ in pages])
        reply = replies if isinstance(replies, Exception) else replies
        if isinstance(reply, Exception):
            raise reply
        return {"manifest_sha256": granite_child.MANIFEST_SHA256, "versions": {}, "peak_mib": 1,
                "pages": [{"key": key, "sha256": digest, "outcome": "read", "tokens": 5, "scaled": 0, "duration_ms": 5,
                           "items": [{"n": n, "kind": "paragraph", "text": text, "box": [10, 10 + 10 * n, 200, 18 + 10 * n]}
                                     for n, text in enumerate(reply, 1)], "words": [], "aligned": 0, "unaligned": 0}
                          for key, digest, _ in pages]}

    monkeypatch.setattr(granite, "call_worker", call_worker)
    return calls


@a10.needs_worker
@needs_font
def test_granite_reads_the_scan_and_the_body_the_receipt_and_the_chunks_follow(tmp_path, monkeypatch):
    calls = on_granite(monkeypatch, READ)
    markdown, receipt, events = a10.convert(tmp_path, "pdf", the_scan(), monkeypatch=monkeypatch, roles=ModelRoles())
    assert calls == [["p1"]]
    ids = [item["id"] for item in receipt["items"]]
    assert ids[0] == "full-page-scan:1" and ids[1] == "granite:1:label" and ids[2:] == [f"granite:1:{n}" for n in (1, 2, 3)]
    assert all(item["location"].get("origin") != "ocr" and not item["id"].startswith("#/") for item in receipt["items"])
    assert "Даурен Альжанов" in markdown and "local model" in markdown and "Granite" in markdown
    granite_item = receipt["items"][2]
    assert granite_item["location"]["origin"] == "granite" and granite_item["location"]["page_width"] > 500
    assert receipt["status"] == "ready" and receipt["chunks"]
    assert receipt["metrics"]["projected_proposals"] == [["granite:1:1", "granite:1:2", "granite:1:3"]]
    assert all(ref.startswith("#/") for chunk in receipt["metrics"]["docling_proposals"] for ref in chunk)
    assert receipt["office"]["granite"]["pages"]["1"]["outcome"] == "read"
    assert receipt["markdown_sha256"] == cmp.docling_office_trial.sha(split_note(markdown)[1].encode())
    assert [line for line, _ in events.lines if line.startswith(("GRANITE", "DOCLING_SCAN"))] == [
        "GRANITE_READ_STARTED", "GRANITE_PAGE_READ", "GRANITE_READ_FINISHED", "DOCLING_SCAN_OCR_DROPPED"]
    [dropped] = events.of("DOCLING_SCAN_OCR_DROPPED")
    assert dropped["pages"] == 0 and dropped["local"] == 1 and dropped["items"] > 0 and dropped["unread"] == 0
    [started] = events.of("GRANITE_READ_STARTED")
    assert started["kind"] == "pdf" and started["pages"] == 1 and started["kept_ocr"] == 0
    assert "Альжанов" not in repr(events.lines)


@a10.needs_worker
@needs_font
def test_a_scan_the_page_model_read_is_not_sent_to_granite(tmp_path, monkeypatch, stub_page_job):
    calls = on_granite(monkeypatch, READ)
    markdown, receipt, events = a10.convert(tmp_path, "pdf", the_scan(), monkeypatch=monkeypatch)
    assert calls == [] and stub_page_job == [1]
    assert [item["id"] for item in receipt["items"]] == ["full-page-scan:1"]
    assert [name for name, _ in events.lines if name.startswith("GRANITE")] == []
    [dropped] = events.of("DOCLING_SCAN_OCR_DROPPED")
    assert dropped["pages"] == 1 and dropped["local"] == 0 and dropped["unread"] == 0


@a10.needs_worker
@needs_font
@pytest.mark.parametrize("error", [granite.GraniteFailure("granite_worker_timeout"),
                                   granite.GraniteFailure("granite_reply_invalid"),
                                   granite.GraniteFailure("granite_metal_unavailable")])
def test_a_granite_failure_leaves_the_note_byte_equal_to_the_one_without_granite(tmp_path, monkeypatch, error):
    reference, _, _ = a10.convert(tmp_path / "reference", "pdf", the_scan(), monkeypatch=monkeypatch, roles=ModelRoles())
    on_granite(monkeypatch, error)
    markdown, receipt, events = a10.convert(tmp_path / "failed", "pdf", the_scan(), monkeypatch=monkeypatch,
                                            roles=ModelRoles())
    assert markdown == reference and not any(i["id"].startswith("granite:") for i in receipt["items"])
    [finished] = events.of("GRANITE_READ_FINISHED")
    assert finished["granite_reason"] == error.reason and finished["count"] == 0
    [dropped] = events.of("DOCLING_SCAN_OCR_DROPPED")
    assert dropped["local"] == 0 and dropped["unread"] == 1
    assert receipt["office"]["granite"]["reason"] == error.reason
    assert receipt["status"] == "ready"


@a10.needs_worker
@needs_font
def test_a_render_that_still_raises_is_redone_without_granite_items(tmp_path, monkeypatch):
    reference, _, _ = a10.convert(tmp_path / "reference", "pdf", the_scan(), monkeypatch=monkeypatch, roles=ModelRoles())
    on_granite(monkeypatch, READ)
    real = office.render_office
    seen = []

    def render_office(items, kind, admission, readings, directory):
        seen.append(any(item["id"].startswith("granite:") for item in items))
        if seen[-1]:
            raise cmp.ComparisonError("render", "comparison_item_invalid")
        return real(items, kind, admission, readings, directory)

    monkeypatch.setattr(office, "render_office", render_office)
    markdown, receipt, events = a10.convert(tmp_path / "redone", "pdf", the_scan(), monkeypatch=monkeypatch,
                                            roles=ModelRoles())
    assert seen[-2:] == [True, False] and seen.count(True) == 1
    assert markdown == reference
    [finished] = events.of("GRANITE_READ_FINISHED")
    assert finished["outcome"] == "failed" and finished["granite_reason"] == "granite_reply_invalid"
    assert finished["count"] == 0 and events.of("DOCLING_SCAN_OCR_DROPPED")[0]["local"] == 0   # the redo's facts, written once
    assert receipt["status"] == "ready"


@a10.needs_worker
@needs_font
@needs_granite
def test_the_real_model_reads_the_invented_scan_and_a_changed_weights_file_leaves_it_on_the_ocr(tmp_path, monkeypatch):
    reference, _, _ = a10.convert(tmp_path / "reference", "pdf", the_scan(), monkeypatch=monkeypatch, roles=ModelRoles())
    environ = {granite.PYTHON_SETTING: GRANITE_PYTHON, granite.WEIGHTS_SETTING: GRANITE_WEIGHTS}
    granite.start_check(lambda *a, **k: None, environ=environ, docling_available=True)
    markdown, receipt, events = a10.convert(tmp_path / "read", "pdf", the_scan(), monkeypatch=monkeypatch,
                                            roles=ModelRoles())
    page = receipt["office"]["granite"]["pages"]["1"]
    assert page["outcome"] == "read" and page["items"] >= 8 and "Granite" in markdown
    printed = words(" ".join(LINES))
    assert len(printed & words(markdown)) >= 0.9 * len(printed)
    [finished] = events.of("GRANITE_READ_FINISHED")
    assert finished["outcome"] == "done" and finished["count"] == 1 and finished["peak_mib"] > 0
    changed = tmp_path / "weights"
    changed.mkdir()
    for name in granite_child.WEIGHTS:
        if name == "generation_config.json":
            (changed / name).write_bytes((Path(GRANITE_WEIGHTS) / name).read_bytes() + b" ")
        else:
            (changed / name).symlink_to(Path(GRANITE_WEIGHTS) / name)
    granite.start_check(lambda *a, **k: None, environ=environ | {granite.WEIGHTS_SETTING: str(changed)},
                        docling_available=True)
    markdown2, receipt2, events2 = a10.convert(tmp_path / "mismatch", "pdf", the_scan(), monkeypatch=monkeypatch,
                                               roles=ModelRoles())
    assert markdown2 == reference
    [finished] = events2.of("GRANITE_READ_FINISHED")
    assert finished["outcome"] == "unavailable" and finished["granite_reason"] == "granite_weights_mismatch"
    assert granite.active() is None   # turned off until the service restarts


@a10.needs_worker
@needs_font
def test_a_render_that_fails_for_good_still_writes_the_granite_finish_line_and_the_scan_line_as_before(tmp_path, monkeypatch):
    calls = on_granite(monkeypatch, READ)
    real = office.render_office

    def render_office(items, kind, admission, readings, directory):
        if calls:   # after the Granite read, whatever the items are
            raise cmp.ComparisonError("render", "comparison_item_invalid")
        return real(items, kind, admission, readings, directory)

    made = []

    class Recorded(a10.Events):
        def __init__(self):
            super().__init__()
            made.append(self)

    monkeypatch.setattr(office, "render_office", render_office)
    monkeypatch.setattr(a10, "Events", Recorded)
    with pytest.raises(cmp.ComparisonError):
        a10.convert(tmp_path, "pdf", the_scan(), monkeypatch=monkeypatch, roles=ModelRoles())
    [finished] = made[0].of("GRANITE_READ_FINISHED")
    assert finished["granite_reason"] == "granite_reply_invalid" and finished["count"] == 0
    assert len(made[0].of("DOCLING_SCAN_OCR_DROPPED")) == 1   # written before the render, as without Granite
