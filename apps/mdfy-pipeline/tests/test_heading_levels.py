"""A heading says what it stands under, so a passage of a file with several projects can say which one it is about.

The first tests give the worker's own functions invented headings of an invented PDF. The last ones run the real local
Docling worker (the pinned interpreter of `MEMORY_OS_T325_PYTHON`; they skip without it). No model is called."""

import io
import json
import subprocess
from pathlib import Path

import pypdfium2
import pytest

from memory_os.converters import docling_structured_child as child

import test_docling_holds_a10 as a10
from test_scan_text import converted

WIDTH, HEIGHT = 595, 842
HARBOUR = [  # two projects with the same kind of sections: (size, text), body lines in 11
    [(24, "Project Lazurite"), (15, "Stores"), (11, "Maria checks the water stock by 15 February and writes"),
     (11, "the count into the ledger of the northern shed."), (15, "Supply"),
     (11, "For watering 42 containers were ordered from the harbour"), (11, "and they arrive with the timber carts.")],
    [(24, "Project Sapphire"), (15, "Delivery"), (11, "Olga signs the delivery acts on Friday and sends the"),
     (11, "copies to the office of the willow quay.")]]


def pdf(pages, *, scale=1, mode=0):
    """An A4 PDF written by hand, one text object a line, from the top down. `scale`: the size stands in the text matrix
    and not in the font, as some programs write it. `mode`: the text rendering mode (3 is invisible). A line may be set in
    several sizes: then its text is a list of (size, text)."""
    objects, kids = [b"<< /Type /Catalog /Pages 2 0 R >>", b"", b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"], []
    for lines in pages:
        y, content = 800, []
        for size, text in lines:
            y -= size * 2
            runs = "".join(f"/F1 {part / scale} Tf ({run}) Tj " for part, run in ([(size, text)] if isinstance(text, str) else text))
            content.append(f"BT {mode} Tr {scale} 0 0 {scale} 60 {y} Tm {runs}ET")
        stream = "\n".join(content).encode()
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> "
                       b"/Contents %d 0 R >>" % len(objects))
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Count %d /Kids [%s] >>" % (len(kids), b" ".join(b"%d 0 R" % k for k in kids))
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start)
    return bytes(out)


def headings(pages, rotation=0, shift=0):
    """The items Docling gives for `pdf(pages)`: every line above 11 points is a heading of level 1, in a box as the page is
    seen (turned by `rotation`), from its upper left corner."""
    items = []
    for number, lines in enumerate(pages, 1):
        y = 800
        for size, text in lines:
            text = text if isinstance(text, str) else "".join(run for _, run in text)
            y -= size * 2
            left, bottom, right, top = 60, y - size * .2, 60 + size * .5 * len(text), y + size * .8
            if rotation == 90:
                box = dict(l=bottom, t=left, r=top, b=right)
            elif rotation == 180:
                box = dict(l=WIDTH - right, t=bottom, r=WIDTH - left, b=top)
            elif rotation == 270:
                box = dict(l=HEIGHT - top, t=WIDTH - right, r=HEIGHT - bottom, b=WIDTH - left)
            else:
                box = dict(l=left, t=HEIGHT - top, r=right, b=HEIGHT - bottom)
            item = {"id": f"#/texts/{len(items)}", "kind": "heading" if size != 11 else "paragraph", "text": text,
                    "location": {"page": number, "bbox": {**box, "coord_origin": "TOPLEFT"}}}
            items.append(item | ({"level": 1} if size != 11 else {}))
    return items


def levels(items):
    return [(item["level"], item["text"]) for item in items if item["kind"] == "heading"]


NESTED = [(1, "Project Lazurite"), (2, "Stores"), (2, "Supply"), (1, "Project Sapphire"), (2, "Delivery")]


@pytest.mark.parametrize("scale", [1, 12], ids=["size-in-the-font", "size-in-the-matrix"])
def test_a_section_of_a_pdf_stands_under_the_project_printed_larger_above_it(scale):
    items = headings(HARBOUR)
    child.nest_pdf_headings(items, pdf(HARBOUR, scale=scale))
    assert levels(items) == NESTED


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
@pytest.mark.parametrize("shift", [0, 100])
def test_the_page_may_be_turned_and_its_box_may_begin_elsewhere(rotation, shift):
    document = pypdfium2.PdfDocument(pdf(HARBOUR))
    for page in document:
        page.set_mediabox(-shift, -shift, WIDTH - shift, HEIGHT - shift)
        for item in page.get_objects():
            item.transform(pypdfium2.PdfMatrix().translate(-shift, -shift))
        page.gen_content()
        page.set_rotation(rotation)
    out = io.BytesIO()
    document.save(out)
    items = headings(HARBOUR, rotation)
    child.nest_pdf_headings(items, out.getvalue())
    assert levels(items) == NESTED


def test_headings_of_one_size_stay_side_by_side_and_a_smaller_line_above_a_title_is_not_above_it():
    pages = [[(9, "WORK PLAN"), (24, "Project Lazurite"), (10, "STORES"), (11, "Body."), (10.2, "SUPPLY"), (11, "Body.")]]
    items = headings(pages)
    child.nest_pdf_headings(items, pdf(pages))
    assert levels(items) == [(1, "WORK PLAN"), (1, "Project Lazurite"), (2, "STORES"), (2, "SUPPLY")]


def page(words, *projects):
    """Projects as `(size of the title, title, its sections)`; a section is printed in 15 and the text in 11. `words`: whether a
    title has a line of text under it before its first section."""
    return [line for size, title, sections in projects for line in
            [(size, title), *([(11, "Words.")] if words or not sections else []), *(part for name in sections for part in ((15, name), (11, "Body.")))]]


@pytest.mark.parametrize("words", [True, False], ids=["text-under-the-title", "a-section-right-under-the-title"])
@pytest.mark.parametrize("sizes, first", [((20, 11.5, 20), ["Stores", "Supply"]), ((20, 11.5, 20), []), ((24, 18, 21), ["Stores", "Supply"]),
                                          ((20, 17, 17), ["Stores", "Supply"]), ((20, 17, 17), ["Stores"])],
                         ids=["bold-at-the-size-of-the-text", "after-a-project-without-sections", "three-sizes", "the-first-larger", "the-first-larger-one-section"])
def test_a_project_whose_title_is_printed_smaller_does_not_stand_under_the_one_before_it(first, sizes, words):
    pages = [[(26, "Port report"), (11, "Words."), *page(words, (sizes[0], "Project Lazurite", first), (sizes[1], "Project Sapphire", ["Delivery", "People"]))],
             page(words, (sizes[2], "Project Amber", ["Terms", "Costs"]))]
    items = headings(pages)
    child.nest_pdf_headings(items, pdf(pages))
    above, found = [], {}
    for level, title in levels(items):
        above = [(other, name) for other, name in above if other < level] + [(level, title)]
        found[title] = {name for _, name in above if name.startswith("Project")}
    assert set().union(*(found[title] for title in ("Project Sapphire", "Delivery", "People"))) <= {"Project Sapphire"}, found
    assert found["Terms"] == found["Costs"] == {"Project Amber"}


def test_a_part_of_a_section_printed_smaller_leaves_the_file_without_the_project_above_it():
    """A limit: it looks like the title of a project printed small, so less is said and nothing false."""
    pages = [[(24, "Project Lazurite"), (15, "Stores"), (11, "Body."), (12, "Ropes"), (11, "Body."), (15, "Supply"), (11, "Body."),
              (24, "Project Sapphire"), (15, "Delivery"), (11, "Body.")]]
    items = headings(pages)
    child.nest_pdf_headings(items, pdf(pages))
    assert levels(items) == [(1, "Project Lazurite"), (1, "Stores"), (1, "Ropes"), (1, "Supply"), (1, "Project Sapphire"), (2, "Delivery")]


def small_capitals(size, text):
    """The first letter of a word in the full size and the others as capitals of three quarters of it."""
    return size, [run for word in text.upper().split() for run in ((size, word[0]), (size * .75, word[1:]), (size, " "))]


@pytest.mark.parametrize("project", [
    lambda name: small_capitals(18, f"The {name} Project"),
    lambda name: (18, [(18, name), (9, ", the project of the northern yard")]),
], ids=["small-capitals", "mixed-sizes"])
def test_a_heading_set_in_several_sizes_has_the_largest_of_them(project):
    """The middle of its box may lie on a sign of the smaller size, below the size of the sections."""
    pages = [[project("Lazurite"), (15, "Stores"), (15, "* * *"), (11, "Body."), project("Sapphire"), (15, "Delivery")]]
    items = headings(pages)
    child.nest_pdf_headings(items, pdf(pages))
    assert [level for level, _ in levels(items)] == [1, 2, 2, 1, 2]


def test_a_small_line_right_above_a_larger_title_begins_what_the_title_begins():
    pages = [[(24, "Spring works"), (18, "Supply of Project Lazurite"), (11, "Body."), (13, "Dates"), (11, "Body.")],
             [(12, "APPENDIX 1"), (18, "Estimate of Project Sapphire"), (11, "Body."), (13, "Terms"), (11, "Body.")]]
    items = headings(pages)
    child.nest_pdf_headings(items, pdf(pages))
    assert levels(items) == [(1, "Spring works"), (1, "Supply of Project Lazurite"), (2, "Dates"), (1, "APPENDIX 1"),
                             (1, "Estimate of Project Sapphire"), (2, "Terms")]


def test_a_file_with_a_heading_whose_size_is_not_known_keeps_all_its_headings_at_one_level():
    """A scanned page between two printed ones: nothing says whether its heading opens another project."""
    pages = [[(24, "Project Lazurite"), (15, "Stores")], [(15, "Supply")]]
    items = headings(pages)
    unseen = {"id": "#/texts/9", "kind": "heading", "level": 1, "text": "Project Sapphire",
              "location": {"page": 1, "bbox": {"l": 60, "t": 700, "r": 200, "b": 720, "coord_origin": "TOPLEFT"}}}
    items.insert(2, unseen)
    child.nest_pdf_headings(items, pdf(pages))
    assert levels(items) == [(1, "Project Lazurite"), (1, "Stores"), (1, "Project Sapphire"), (1, "Supply")]
    hidden = headings(HARBOUR)      # the invisible text that a scanner's program lays over the picture has no printed size
    child.nest_pdf_headings(hidden, pdf(HARBOUR, mode=3))
    assert {level for level, _ in levels(hidden)} == {1}


TITLES = r"""
import importlib.util, json, sys
from docling_core.types.doc import DoclingDocument
spec = importlib.util.spec_from_file_location("child", sys.argv[1]); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
def levels(title, *found):
    doc = DoclingDocument(name="x")
    if title:
        doc.add_title(text=title)
    for level, text in found:
        doc.add_heading(text=text, level=level)
    items, _, _ = m.render_items(doc, "docx", {}, {}, {"losses": []})
    return [[item["level"], item["text"]] for item in items]
print(json.dumps([levels("Project Lazurite", (1, "Stores"), (2, "Counting"), (1, "Supply")),
                  levels(None, (1, "Project Lazurite"), (2, "Stores")),
                  levels("Project Lazurite", (2, "Stores"), (3, "Counting"))]))
"""


@a10.needs_worker
def test_the_title_of_a_document_stands_above_its_first_headings():
    reply = subprocess.run([a10.PYTHON, "-I", "-c", TITLES, child.__file__], capture_output=True, text=True, timeout=300)
    assert reply.returncode == 0, reply.stderr[-400:]
    titled, plain, absolute = json.loads(reply.stdout.strip().splitlines()[-1])
    assert titled == [[1, "Project Lazurite"], [2, "Stores"], [3, "Counting"], [2, "Supply"]]
    assert plain == [[1, "Project Lazurite"], [2, "Stores"]]                          # no title: as the file has them
    assert absolute == [[1, "Project Lazurite"], [2, "Stores"], [3, "Counting"]]      # levels that leave the first free


@a10.needs_worker
def test_a_passage_of_a_converted_pdf_can_say_which_project_it_is_about(tmp_path, monkeypatch):
    markdown, receipt, _, _ = converted(tmp_path, pdf(HARBOUR), monkeypatch)
    paths = {" ".join(markdown_of(receipt, markdown, item).split()[:2]): item["headings"]
             for item in receipt["items"] if item["kind"] == "paragraph"}
    assert paths["For watering"] == ["Project Lazurite", "Supply"]
    assert paths["Olga signs"] == ["Project Sapphire", "Delivery"]
    assert "\n## Supply\n" in markdown


def markdown_of(receipt, markdown, item):
    body = markdown.split("\n---\n", 1)[1].lstrip("\n") if markdown.startswith("---\n") else markdown
    return body.encode()[item["start_byte"]:item["end_byte"]].decode()
