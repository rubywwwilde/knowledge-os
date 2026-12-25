"""A PDF page stored turned (/Rotate), with a box that does not begin at 0,0, or both, is read as the same page stored
upright: the picture is cut from the page as it is seen, and only where a place is compared with the file's own objects
is it turned into the file's coordinates. Every PDF is built here from a few lines; no worker and no model is called but
in the one test that needs the pinned Docling interpreter, which skips without it."""

import io
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageChops, ImageStat

import test_docling_holds_a10 as a10
import test_docling_table_twin as twin
from memory_os.converters import docling_office_trial as office
from memory_os.converters.pdf_geometry import page_objects

SEEN = (400, 600)  # the page as a person sees it, in points
# (turn, where the box begins, margin of the MediaBox around the CropBox, the turn is set in the page tree)
KINDS = [(rot, origin, None, False) for rot in (90, 180, 270) for origin in ((0, 0), (50, 70), (-120, -200))] + [
    (0, (50, 70), None, False),
    (0, (-120, -200), None, False),
    (0, (40, 60), 30, False),
    (90, (40, 60), 30, False),
    (270, (0, 24.7), None, False),
    (90, (0.8, 25.6), None, False),
    (90, (0, 0), None, True),
    (180, (50, 70), None, True),
]
UPRIGHT = (0, (0, 0), None, False)


def name(kind):
    rot, origin, margin, tree = kind
    return f"r{rot}-{origin[0]}x{origin[1]}-{margin}-{'tree' if tree else 'page'}"


def where(kind, size=SEEN):
    """The matrix that carries a point of the seen page to the file's own coordinates, and the stored size."""
    rot, (x0, y0), _, _ = kind
    width, height = size
    stored = (height, width) if rot in (90, 270) else (width, height)
    return {
        0: (1, 0, 0, 1, x0, y0),
        90: (0, 1, -1, 0, x0 + stored[0], y0),
        180: (-1, 0, 0, -1, x0 + stored[0], y0 + stored[1]),
        270: (0, -1, 1, 0, x0, y0 + stored[1]),
    }[rot], stored


def stored_box(kind, box, size=SEEN):
    """A box of the seen page in the file's own coordinates, worked out from the page's own matrix."""
    (a, b, c, d, e, f), _ = where(kind, size)
    points = [(a * x + c * y + e, b * x + d * y + f) for x, y in ((box[0], box[1]), (box[2], box[3]))]
    return (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points))


def stream(entries, data):
    return b"<< %s /Length %d >>\nstream\n" % (entries, len(data)) + data + b"\nendstream"


def build(content, kind, *, size=SEEN, images=(), annotations=()):
    """A one-page PDF. `content` is drawn in the seen page's coordinates; `images` are `(name, w, h, rgb bytes)`;
    `annotations` are `(entries, appearance or None)`."""
    rot, (x0, y0), margin, tree = kind
    matrix, (width, height) = where(kind, size)
    body = ("q %g %g %g %g %g %g cm\n" % matrix + content + "\nQ").encode("latin-1")
    objects = [b"", b"", b"", stream(b"", body), b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]

    def add(data):
        objects.append(data)
        return len(objects)

    pictures = b" ".join(
        b"/%s %d 0 R" % (label.encode(), add(stream(
            b"/Type /XObject /Subtype /Image /Width %d /Height %d /ColorSpace /DeviceRGB /BitsPerComponent 8" % (w, h), data)))
        for label, w, h, data in images)
    refs = []
    for entries, appearance in annotations:
        form = add(stream(b"/Type /XObject /Subtype /Form /BBox [0 0 120 30]", appearance)) if appearance else None
        refs.append(add(b"<< /Type /Annot " + entries + (b" /AP << /N %d 0 R >>" % form if form else b"") + b" >>"))
    box = b"[%g %g %g %g]" % (x0, y0, x0 + width, y0 + height)
    boxes = (b"/MediaBox " + box if margin is None else
             b"/MediaBox [%g %g %g %g] /CropBox " % (x0 - margin, y0 - margin, x0 + width + margin, y0 + height + margin) + box)
    turn = b" /Rotate %d" % rot
    objects[0] = b"<< /Type /Catalog /Pages 2 0 R >>"
    objects[1] = b"<< /Type /Pages /Kids [3 0 R] /Count 1" + (turn if tree else b"") + b" >>"
    objects[2] = (b"<< /Type /Page /Parent 2 0 R " + boxes + (b"" if tree else turn) + b" /Contents 4 0 R /Annots ["
                  + b" ".join(b"%d 0 R" % ref for ref in refs) + b"] /Resources << /Font << /F1 5 0 R >> /XObject << "
                  + pictures + b" >> >> >>")
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, data in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + data + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))


def scene(width=48, height=48):
    """Four blocks of colour and a diagonal: a picture that no turn leaves as it is."""
    colours = ((220, 30, 30), (30, 200, 40), (30, 50, 220), (230, 210, 40))
    data = bytearray()
    for y in range(height):
        for x in range(width):
            colour = colours[(y >= height // 2) * 2 + (x >= width // 2)]
            data += bytes((0, 0, 0) if abs(x - y) < 3 else colour)
    return bytes(data)


PHOTO = ("Im1", 48, 48, scene())
BARS = "0.2 0.4 0.7 rg 120 400 24 90 re f 0.8 0.4 0.1 rg 160 400 24 150 re f 0.2 0.6 0.3 rg 200 400 24 60 re f"
TEXT = "BT 0 g /F1 12 Tf 30 560 Td (Evening watch at the harbour) Tj ET"


def photograph(box):
    return "q %g 0 0 %g %g %g cm /Im1 Do Q" % (box[2] - box[0], box[3] - box[1], box[0], box[1])


def admission(data):
    return SimpleNamespace(wire=data, facts=office.pdf_geometry(data))


def slot(box, route="mixed"):
    left, bottom, right, top = box
    return {"page": 1, "route": route, "bbox": {"l": left, "b": bottom, "r": right, "t": top, "coord_origin": "BOTTOMLEFT"}}


def crop(data, box, route="mixed"):
    png = office._source_pdf_crop(admission(data), slot(box, route))
    return None if png is None else Image.open(io.BytesIO(png)).convert("L")


def same(found, expected):
    """The same picture, but for one pixel at the edges."""
    assert found is not None and expected is not None
    assert abs(found.width - expected.width) <= 1 and abs(found.height - expected.height) <= 1
    w, h = min(found.width, expected.width) - 1, min(found.height, expected.height) - 1
    difference = ImageChops.difference(found.crop((0, 0, w, h)), expected.crop((0, 0, w, h)))
    assert ImageStat.Stat(difference).mean[0] < 8


SCAN = Image.new("RGB", (200, 300), (235, 235, 225))
SCAN.paste(Image.frombytes("RGB", (48, 48), scene()), (110, 120))
SCAN_IMAGE = ("Im1", 200, 300, SCAN.tobytes())
SCAN_PAGE = "q 400 0 0 600 0 0 cm /Im1 Do Q"
SCAN_SECOND = (215, 330, 315, 430)  # the small picture inside the scan, as it is seen

# What a page is made of, where it is asked for, and the route it is asked for on.
PAGES = {
    "photograph": (f"{TEXT}\n{photograph((200, 300, 300, 400))}", [PHOTO], [(197, 297, 303, 403)], "mixed"),
    "chart": (f"{TEXT}\n{BARS}", [], [(110, 390, 240, 560)], "mixed"),
    "scan": (SCAN_PAGE, [SCAN_IMAGE], [(0, 0, 400, 600), SCAN_SECOND], "scan"),
}


@pytest.mark.parametrize("kind", KINDS, ids=name)
@pytest.mark.parametrize("which", PAGES)
def test_a_picture_of_a_turned_or_shifted_page_is_cut_as_that_of_the_upright_page(kind, which):
    content, images, places, route = PAGES[which]
    expected = [crop(build(content, UPRIGHT, images=images), place, route) for place in places]
    assert all(found is not None for found in expected)
    data = build(content, kind, images=images)
    for place, wanted in zip(places, expected):
        same(crop(data, place, route), wanted)


@pytest.mark.parametrize("kind", KINDS, ids=name)
def test_the_place_is_turned_into_where_the_file_has_its_picture(kind):
    """The file's own objects as PDFium reports them stand where `_own_box` says the seen place is."""
    import pypdfium2

    seen = (200, 300, 300, 400)
    data = build(photograph(seen), kind, images=[PHOTO])
    with pypdfium2.PdfDocument(data) as pdf:
        [(_, own)] = page_objects(pdf[0]).images
    wanted = office._own_box(office.pdf_geometry(data)["pages"][0], seen)
    assert wanted == pytest.approx(own, abs=0.01)
    assert wanted == pytest.approx(stored_box(kind, seen), abs=0.01)


def test_an_upright_page_at_the_origin_is_asked_as_it_was():
    page = {"box": [0, 0, 400, 600], "rotation": 0}
    assert office._own_box(page, (12.5, 30, 160.25, 411)) == (12.5, 30, 160.25, 411)


@pytest.mark.parametrize("kind", KINDS, ids=name)
def test_a_wrong_place_is_refused_and_the_photograph_is_not(kind):
    """A photograph in the corner that the turn and the shift carry farthest from where it is seen. An empty place
    and the file's own place of the photograph, taken as if it were seen, are refused."""
    side = 80
    corners = [(x, y, x + side, y + side) for x in (10, 310) for y in (10, 510)]

    def overlap(box):
        own = stored_box(kind, box)
        wide, high = min(box[2], own[2]) - max(box[0], own[0]), min(box[3], own[3]) - max(box[1], own[1])
        return max(0, wide) * max(0, high) / side**2

    seen = min(corners, key=overlap)
    data = build(f"{TEXT}\n{photograph(seen)}", kind, images=[PHOTO])
    assert crop(data, seen) is not None
    assert crop(data, (150, 250, 250, 350)) is None
    if overlap(seen) < 0.5:  # after a small shift the unturned place still covers most of the photograph
        assert crop(data, stored_box(kind, seen)) is None
    else:
        assert kind[0] == 0 and max(abs(kind[1][0]), abs(kind[1][1])) <= 70


# The twin tests of the repository, with every page stored turned, shifted or cropped: the same assertions hold.
TWIN_KINDS = [
    (90, (0, 0), None, False),
    (180, (50, 70), None, False),
    (270, (-120, -200), None, False),
    (90, (50, 70), None, False),
    (270, (40, 60), 30, False),
    (180, (0, 24.7), None, True),
]
RECT = (200, 105, 240, 118)  # where the twin's annotations lie, as seen


@pytest.fixture(params=TWIN_KINDS, ids=name)
def turned(request, monkeypatch):
    kind = request.param

    def page_pdf(texts, paint, annotations):
        drawn = [f"BT 0 g /F1 8 Tf {box[0] + 4} {box[1] + 6} Td ({text}) Tj ET" for text, box in texts]
        rect = b"%g %g %g %g" % stored_box(kind, RECT, twin.PAGE)
        return build("\n".join([*paint, *drawn]), kind, size=twin.PAGE,
                     annotations=[(b"/Subtype /%s /F %d /Rect [%s]" % (subtype, flags, rect), None)
                                  for subtype, flags in annotations])

    monkeypatch.setattr(twin, "page_pdf", page_pdf)
    return kind


def test_a_table_given_twice_is_in_the_note_once_on_a_turned_page(tmp_path, monkeypatch, turned):
    twin.test_a_table_given_twice_is_in_the_note_once_and_its_picture_is_left_out(tmp_path, monkeypatch)


@pytest.mark.parametrize(("extra", "stay"), [
    ({"paint": [twin.IMAGE]}, []),
    ({"paint": [twin.shade((110, 164, 150, 172))]}, []),
    ({"paint": [twin.shade(twin.cell(3, 1))]}, []),  # a coloured cell without text, alone in its row
    ({"annotations": [(b"Stamp", 4)]}, []),
    ({"pictures": [(20, 100, 280, 235)], "loose": [("Sales", (120, 220, 180, 232))]}, ["Sales"]),
], ids=["image", "bar", "coloured-cell", "stamp", "text-outside"])
def test_a_picture_that_is_more_than_the_table_stays_on_a_turned_page(tmp_path, monkeypatch, turned, extra, stay):
    twin.test_a_picture_that_is_more_than_the_table_stays_and_the_text_is_still_written_once(
        tmp_path, monkeypatch, extra, stay)


@pytest.mark.parametrize("extra", [
    {"paint": [twin.shade(twin.cell(3, c)) for c in range(3)]},
    {"paint": [twin.shade((20, 104, 280, 107))]},
    {"annotations": [(b"Link", 4), (b"Popup", 4), (b"Stamp", 2), (b"Stamp", 32)]},
], ids=["shaded-row", "rule", "not-seen"])
def test_what_belongs_to_the_table_does_not_keep_its_picture_on_a_turned_page(tmp_path, monkeypatch, turned, extra):
    receipt, left, events = twin.convert(tmp_path, monkeypatch, **extra)
    assert left == [] and receipt["office"]["slots"] == [] and events[0]["pictures"] == 1


@pytest.mark.parametrize("flags", [4, 20], ids=["turns-with-the-page", "no-rotate"])
@pytest.mark.parametrize("rot", [0, 90, 180, 270])
def test_a_stamp_that_stays_upright_keeps_the_picture_it_covers(tmp_path, monkeypatch, rot, flags):
    """A stamp with the flag NoRotate is painted turned about the upper left corner of its /Rect, so it lies over the
    table's edge on a turned page while its /Rect lies outside the table."""
    kind = (rot, (0, 0), None, False)
    width, height = 120, 30
    place = (15, 102, 15 + width, 102 + height) if rot != 270 else (100, 180, 100 + width, 180 + height)
    own = stored_box(kind, place, twin.PAGE)
    rect = {
        (4, rot): own, (20, 0): own,
        (20, 90): (own[0], own[1] - height, own[0] + width, own[1]),
        (20, 180): (own[2], own[1] - height, own[2] + width, own[1]),
        (20, 270): (own[2], own[3] - height, own[2] + width, own[3]),
    }[flags, rot]
    appearance = b"1 0 0 rg 0 0 120 30 re f"

    def page_pdf(texts, paint, annotations):
        drawn = [f"BT 0 g /F1 8 Tf {box[0] + 4} {box[1] + 6} Td ({text}) Tj ET" for text, box in texts]
        return build("\n".join([*paint, *drawn]), kind, size=twin.PAGE, annotations=[(
            b"/Subtype /Stamp /F %d /Rect [%g %g %g %g]" % (flags, *rect), appearance)])

    monkeypatch.setattr(twin, "page_pdf", page_pdf)
    receipt, left, events = twin.convert(tmp_path, monkeypatch)
    import pypdfium2

    seen = pypdfium2.PdfDocument((tmp_path / "source.pdf").read_bytes())[0].render(scale=1).to_pil().convert("RGB")
    red = sum(seen.getpixel((x, twin.PAGE[1] - 1 - y)) == (255, 0, 0) for x in range(20, 280) for y in range(100, 200))
    assert red > 2000  # the stamp really lies over the table
    assert events[0]["kept"] == 1 and events[0]["pictures"] == 0 and len(receipt["office"]["slots"]) == 1


def stored_turned(data, rot):
    """The same page that looks upright, stored turned by `rot`: its content under a matrix, and /Rotate."""
    import pypdfium2

    source = pypdfium2.PdfDocument(data)
    width, height = source[0].get_size()
    target = pypdfium2.PdfDocument.new()
    drawing = source.page_as_xobject(0, target).as_pageobject()
    stored = (height, width) if rot in (90, 270) else (width, height)
    drawing.set_matrix(pypdfium2.PdfMatrix(*{
        90: (0, 1, -1, 0, stored[0], 0),
        180: (-1, 0, 0, -1, stored[0], stored[1]),
        270: (0, -1, 1, 0, 0, stored[1]),
    }[rot]))
    page = target.new_page(*stored)
    page.insert_obj(drawing)
    page.gen_content()
    page.set_rotation(rot)
    out = io.BytesIO()
    target.save(out)
    return out.getvalue()


@a10.needs_worker
@pytest.mark.parametrize("rot", [90, 180, 270])
def test_the_real_worker_gives_a_turned_table_once_as_it_does_the_upright_one(tmp_path, monkeypatch, rot):
    original = (Path(__file__).parent / "fixtures/twin.pdf").read_bytes()
    turned_file = stored_turned(original, rot)
    _, upright, _ = a10.convert(tmp_path / "upright", "pdf", original, monkeypatch=monkeypatch)
    markdown, receipt, events = a10.convert(tmp_path / "turned", "pdf", turned_file, monkeypatch=monkeypatch)
    assert receipt["office"]["preflight"]["pages"][0]["rotation"] == rot
    assert receipt["status"] == "ready" and receipt["office"]["slots"] == [] and receipt["office"]["unread"] == {}
    assert markdown.count("фильтр") == 1
    assert [(item["kind"], item.get("text")) for item in receipt["items"]] == [
        (item["kind"], item.get("text")) for item in upright["items"]]
    assert events.of("PDF_TABLE_READ_ONCE") == [{"pages": 1, "lines": 126, "pictures": 1, "kept": 0}]
