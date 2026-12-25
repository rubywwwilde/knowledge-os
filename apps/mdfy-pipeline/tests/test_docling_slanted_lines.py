"""A line of a slanted scan whose upper left and lower right corners stand at one height stays in its paragraph, and the file
is read. `fixtures/slanted.pdf` is one page of invented sentences, numbered 1 to 32, printed and turned by 1.8 degrees; three
of its lines are such. The tests of that page run the real local worker and skip without it. No model is called."""

import io
import re
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy
import pypdfium2
import pytest

import test_docling_holds_a10 as a10
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_image_trial as trial
from memory_os.model_roles import ModelRoles

PDF = Path(__file__).parent / "fixtures/slanted.pdf"
CHILD = Path(common.__file__).with_name("docling_structured_child.py")


def numbers(texts):
    return [int(number) for text in texts for number in re.findall(r"number (\d+)", text)]


@pytest.mark.parametrize("corners, first, third", [
    ([[10, 30], [90, 12], [91, 30], [11, 48]], [10, 12], [91, 48]),  # one height
    ([[10, 30], [90, 12], [10, 60], [5, 48]], [5, 12], [90, 60]),  # one x
    ([[10, 30], [90, 12], [91, 31], [11, 49]], [10, 30], [91, 31]),  # a pixel of height: as Docling has it
])
def test_only_a_line_without_area_gets_the_box_of_its_four_corners(monkeypatch, corners, first, third):
    class RapidOCR:
        def __call__(self, found):
            return found

    monkeypatch.setitem(sys.modules, "rapidocr", SimpleNamespace(RapidOCR=RapidOCR))
    runpy.run_path(str(CHILD))["give_flat_lines_their_height"]()
    found = RapidOCR()(SimpleNamespace(boxes=numpy.array([corners], dtype="float32")))
    assert found.boxes[0][[0, 2]].tolist() == [first, third] and found.boxes[0][[1, 3]].tolist() == [corners[1], corners[3]]
    assert RapidOCR()(None) is None and RapidOCR()(SimpleNamespace(boxes=None)).boxes is None


@a10.needs_worker
def test_a_slanted_scan_gets_its_note_with_whole_paragraphs(tmp_path, monkeypatch):
    markdown, receipt, events = a10.convert(tmp_path, "pdf", PDF.read_bytes(), monkeypatch=monkeypatch, roles=ModelRoles())
    paragraphs = [item for item in receipt["items"] if item["kind"] == "paragraph"]
    assert numbers([markdown]) == list(range(1, 33)) and len(paragraphs) == 4
    boxes = [item["location"]["bbox"] for item in paragraphs]
    assert all(box["l"] < box["r"] and box["t"] != box["b"] for box in boxes)
    assert events.of("DOCLING_OFFICE_HELD") == []


@a10.needs_worker
def test_the_same_page_as_a_picture_is_read(tmp_path):
    png = io.BytesIO()
    pypdfium2.PdfDocument(PDF)[0].render(scale=2).to_pil().convert("L").save(png, "PNG")
    worker = SimpleNamespace(directory=tmp_path, mode=trial.MODE, default=True, python=Path(a10.PYTHON),
                             tokenizer=Path(a10.TOKENIZER))
    reply = common.read_worker(worker, "image", png.getvalue())
    assert numbers(item.get("text") or "" for item in reply["items"]) == list(range(1, 33)) and len(reply["items"]) == 4
