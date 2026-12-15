"""SPEC-117 parts 1 and 6 (AC-2, AC-3 without the worker, AC-6): the factor, the first pass and the reading copy.

PDFium only: no worker, no model. Every PDF is invented and built here at run time (a raw writer for the structures
the library cannot write, Pillow for scans); nothing is read from disk but the system font of a scan."""

import io
import math
import re
from pathlib import Path

import pypdfium2
import pytest
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageStat

from memory_os.converters import docling_office_trial as office

FONT = Path("/System/Library/Fonts/Supplemental/Arial.ttf")
needs_font = pytest.mark.skipif(not FONT.is_file(), reason="the font of the invented scan is not on this Mac")

A3 = (842, 1191)
A4 = (595, 842)
DOUBLE_LETTER = (1224, 1584)
A2 = (1191, 1684)
LEGAL = (612, 1008)
RECEIPT = (227, 2400)

LINES = [
    "Harbour ledger entry forty one",
    "Orchard gate opens at dawn",
    "Dauren Alzhanov signs the copper quarry list",
    "Lantern stock counted twice on Friday",
    "Cobalt lane closed for timber carts",
]


def raw_pdf(size=A3, *, media=True, pages_extra=b"", page_extra=b"", objects=(), catalog_extra=b"", pages=1,
            text="Harbour ledger entry cobalt lane"):
    """A PDF written by hand: a text page (Helvetica) of `size`, `pages` times, with the extra entries of the catalog,
    the page tree and each page, and extra objects numbered from 6."""
    w, h = size
    first_page = 5 + len(objects) + 1
    page_numbers = [first_page + 2 * index for index in range(pages)]
    objs = {
        1: b"<< /Type /Catalog /Pages 2 0 R " + catalog_extra + b" >>",
        2: b"<< /Type /Pages /Kids [" + b" ".join(b"%d 0 R" % n for n in page_numbers) + b"] /Count %d " % pages
        + pages_extra + b" >>",
        5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    for number, body in enumerate(objects, 6):
        objs[number] = body
    for number in page_numbers:
        content = b"BT /F1 24 Tf 72 %d Td (%s) Tj ET" % (h - 100, text.encode())
        box = (b"/MediaBox [0 0 %d %d] " % (w, h)) if media else b""
        objs[number] = (b"<< /Type /Page /Parent 2 0 R " + box + page_extra
                        + b" /Resources << /Font << /F1 5 0 R >> >> /Contents %d 0 R >>" % (number + 1))
        objs[number + 1] = b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"
    out, offsets = bytearray(b"%PDF-1.4\n"), {}
    for number in sorted(objs):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objs[number] + b"\nendobj\n"
    xref, size = len(out), max(objs) + 1
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for number in range(1, size):
        out += (b"%010d 00000 n \n" % offsets[number]) if number in offsets else b"0000000000 65535 f \n"
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
    return bytes(out)


def scan_pdf(size, lines=LINES, *, dpi=150, pages=1, blank=False, font_points=14):
    """A scanned page: one picture over the whole page, with the invented lines drawn on it (none when `blank`)."""
    width, height = round(size[0] * dpi / 72), round(size[1] * dpi / 72)
    images = []
    for _ in range(pages):
        page = Image.new("L", (width, height), 250)
        if not blank:
            draw = ImageDraw.Draw(page)
            font = ImageFont.truetype(str(FONT), round(font_points * dpi / 72))
            for number, line in enumerate(lines):
                draw.text((round(width * 0.08), round(height * 0.08) + round(font_points * dpi / 72 * 2.4) * number),
                          line, font=font, fill=25)
        images.append(page)
    data = io.BytesIO()
    images[0].save(data, "PDF", resolution=dpi, save_all=True, append_images=images[1:])
    return data.getvalue()


def blank_pdf(*sizes):
    document = pypdfium2.PdfDocument.new()
    for size in sizes:
        document.new_page(*size)
    data = io.BytesIO()
    document.save(data)
    return data.getvalue()


def render(data, page=0, scale=0.5):
    return pypdfium2.PdfDocument(data)[page].render(scale=scale).to_pil().convert("L")


def mean_difference(original, copy, factor, page=0):
    """The mean pixel difference of the original rendered at 0.5 x factor and the copy rendered at 0.5."""
    left, right = render(original, page, 0.5 * factor), render(copy, page, 0.5)
    if left.size != right.size:
        right = right.resize(left.size)
    return ImageStat.Stat(ImageChops.difference(left, right)).mean[0]


def dark_pixels(data, scale):
    image = render(data, 0, scale)
    return sum(count for value, count in enumerate(image.histogram()) if value < 128)


def one_page_of(size):
    return office.pdf_geometry(blank_pdf(size))["pages"][0]


# ---- AC-2: the factor ----

@pytest.mark.parametrize("size,expected", [(A3, 0.764), (DOUBLE_LETTER, 0.552), (A2, 0.540), (LEGAL, 0.902),
                                           (RECEIPT, 0.379)])
def test_the_factor_is_the_largest_of_three_decimals_whose_renders_pass_the_raster_limit(size, expected):
    factor = office.reading_factor(*size)
    assert factor == expected
    office.pdf_geometry(blank_pdf((size[0] * factor, size[1] * factor)))
    with pytest.raises(office.Held, match="pdf_raster_limit"):
        office.pdf_geometry(blank_pdf((size[0] * (factor + 0.001), size[1] * (factor + 0.001))))


def test_a_page_within_the_limit_has_no_factor_and_is_not_oversized():
    assert office.pdf_oversized(blank_pdf(A4, (612, 792), (908, 400))) == []


def test_a_page_the_limit_allows_only_just_is_not_scaled_and_one_scale_over_is():
    assert office.pdf_oversized(blank_pdf((910, 500))) == []
    [over] = office.pdf_oversized(blank_pdf((911, 500)))
    assert over["page"] == 1 and over["factor"] == 0.999


# ---- AC-2: the first pass sees every page ----

def test_the_first_pass_reports_every_oversized_page_and_only_those():
    data = blank_pdf(A4, A3, A4, DOUBLE_LETTER, LEGAL)
    found = office.pdf_oversized(data)
    assert [(e["page"], e["factor"]) for e in found] == [(2, 0.764), (4, 0.552), (5, 0.902)]
    assert found[0]["width"] == 842 and found[0]["height"] == 1191 and found[0]["rotation"] == 0
    # pdf_geometry itself still holds at the first of them, with that page's facts.
    with pytest.raises(office.Held, match="pdf_raster_limit") as held:
        office.pdf_geometry(data)
    assert held.value.facts["page"] == 2


def test_a_file_with_mixed_page_sizes_scales_only_its_oversized_pages():
    data = blank_pdf(A4, A3, A4, DOUBLE_LETTER)
    wire, facts, scaled = office.pdf_reading(data)
    sizes = [(round(p["width"], 1), round(p["height"], 1)) for p in facts["pages"]]
    assert sizes[0] == A4 and sizes[2] == A4
    assert sizes[1] == (643.4, 909.9) or abs(sizes[1][1] - 910) < 1
    assert [e["page"] for e in scaled] == [2, 4]
    assert [e["factor"] for e in scaled] == [0.764, 0.552]
    assert (scaled[0]["width"], scaled[0]["height"]) == A3 and (scaled[1]["width"], scaled[1]["height"]) == DOUBLE_LETTER
    assert scaled[0]["copy_width"] == facts["pages"][1]["width"] and scaled[1]["copy_height"] == facts["pages"][3]["height"]
    assert len(facts["pages"]) == 4


def test_a_pdf_with_no_oversized_page_is_the_wire_byte_for_byte_with_the_facts_of_today():
    data = raw_pdf(A4, pages=3)
    wire, facts, scaled = office.pdf_reading(data)
    assert wire is data and scaled == [] and facts == office.pdf_geometry(data)
    admission = office.admit(data, "pdf", lambda *a, **k: None)
    assert admission.wire == data and admission.scaled == []


def test_admit_makes_the_copy_the_wire_and_its_facts_the_guard():
    data = raw_pdf(A3, pages=2)
    admission = office.admit(data, "pdf", lambda *a, **k: None)
    assert admission.wire != data and [e["page"] for e in admission.scaled] == [1, 2]
    assert office.pdf_geometry(admission.wire) == admission.facts
    assert admission.facts["pages"][0]["width"] < 700 and "scaled" not in admission.facts


def test_the_text_of_an_a3_page_is_read_the_same_before_and_after():
    data = raw_pdf(A3)
    wire = office.pdf_reading(data)[0]

    def text(source):
        with pypdfium2.PdfDocument(source) as document:
            return document[0].get_textpage().get_text_range()

    assert text(wire) == text(data) and "Harbour ledger" in text(wire)


# ---- AC-3: the page keeps what it shows ----

CASES = {
    "plain": dict(),
    "rotated": dict(page_extra=b"/Rotate 90"),
    "offset_crop": dict(page_extra=b"/CropBox [50 60 842 1191]"),
    "inherited_media": dict(media=False, pages_extra=b"/MediaBox [0 0 842 1191]"),
    "inherited_crop": dict(pages_extra=b"/CropBox [50 60 842 1191]"),
    "all_boxes": dict(page_extra=b"/CropBox [50 60 842 1191] /BleedBox [40 50 842 1191] /TrimBox [60 70 800 1100] "
                                 b"/ArtBox [70 80 790 1000]"),
}


@pytest.mark.parametrize("name", list(CASES))
def test_a_scaled_page_renders_as_the_original_and_passes_pdf_geometry(name):
    data = raw_pdf(A3, **CASES[name])
    original = pypdfium2.PdfDocument(data)[0]
    effective = original.get_size()
    wire, facts, scaled = office.pdf_reading(data)
    [entry] = scaled
    assert (entry["width"], entry["height"]) == effective and entry["factor"] < 1
    page = pypdfium2.PdfDocument(wire)[0]
    assert page.get_rotation() == original.get_rotation()
    box = page.get_bbox()
    assert page.get_mediabox() == pytest.approx(page.get_cropbox())
    assert [round(box[i + 2] - box[i], 2) for i in (0, 1)] == pytest.approx(
        [round(v * entry["factor"], 2) for v in (original.get_bbox()[2] - original.get_bbox()[0],
                                                  original.get_bbox()[3] - original.get_bbox()[1])], abs=0.02)
    assert mean_difference(data, wire, entry["factor"]) <= 1


def test_an_unscaled_page_of_a_file_with_a_scaled_page_renders_identically():
    document = pypdfium2.PdfDocument(raw_pdf(A4))
    document.import_pages(pypdfium2.PdfDocument(raw_pdf(A3)))
    out = io.BytesIO()
    document.save(out)
    original = out.getvalue()
    wire, facts, [entry] = office.pdf_reading(original)
    assert entry["page"] == 2 and facts["pages"][0]["width"] == A4[0]
    assert dark_pixels(original, 1.0) > 0
    assert mean_difference(original, wire, 1.0, page=0) == 0
    assert mean_difference(original, wire, entry["factor"], page=1) <= 1


def annotated(kind):
    """An A3 page with one annotation: a highlight drawn from its QuadPoints alone, or a square with an appearance."""
    if kind == "highlight":
        annotation = (b"<< /Type /Annot /Subtype /Highlight /Rect [100 1000 500 1040] "
                      b"/QuadPoints [100 1040 500 1040 100 1000 500 1000] /C [0 0 0] /F 4 >>")
        return raw_pdf(A3, page_extra=b"/Annots [6 0 R]", objects=[annotation])
    stream = b"0 0 0 rg 0 0 400 300 re f"
    appearance = b"<< /Type /XObject /Subtype /Form /BBox [0 0 400 300] /Length %d >>\nstream\n" % len(stream) \
        + stream + b"\nendstream"
    annotation = b"<< /Type /Annot /Subtype /Square /Rect [200 300 600 600] /AP << /N 7 0 R >> /F 4 >>"
    return raw_pdf(A3, page_extra=b"/Annots [6 0 R]", objects=[annotation, appearance])


@pytest.mark.parametrize("kind", ["highlight", "appearance"])
def test_an_annotation_is_drawn_where_the_original_draws_it(kind):
    data = annotated(kind)
    wire, _, [entry] = office.pdf_reading(data)
    factor = entry["factor"]
    before = dark_pixels(data, 0.5 * factor)
    assert before > dark_pixels(raw_pdf(A3), 0.5 * factor) + 1000     # it is drawn at all, over the line of text
    assert abs(dark_pixels(wire, 0.5) - before) <= 0.005 * before
    assert mean_difference(data, wire, factor) <= 1


def test_a_highlight_without_an_appearance_stays_on_its_text_only_when_its_quadpoints_are_scaled(monkeypatch):
    data = annotated("highlight")
    factor = office.pdf_reading(data)[2][0]["factor"]
    wire = office.pdf_reading(data)[0]
    with pypdfium2.PdfDocument(wire) as document:
        page = document[0]
        annotation = pypdfium2.raw.FPDFPage_GetAnnot(page, 0)
        quad = pypdfium2.raw.FS_QUADPOINTSF()
        assert pypdfium2.raw.FPDFAnnot_GetAttachmentPoints(annotation, 0, quad)
        pypdfium2.raw.FPDFPage_CloseAnnot(annotation)
    assert (quad.x1, quad.y1, quad.x4, quad.y4) == pytest.approx((100 * factor, 1040 * factor, 500 * factor, 1000 * factor),
                                                                  abs=0.01)


def test_the_outline_and_a_form_field_are_the_originals():
    outline = b"<< /Type /Outlines /First 7 0 R /Last 7 0 R /Count 1 >>"
    item = b"<< /Title (Harbour chapter) /Parent 6 0 R /Dest [10 0 R /Fit] >>"
    field = (b"<< /Type /Annot /Subtype /Widget /FT /Tx /T (dauren_name) /Rect [100 100 300 130] /F 4 /P 10 0 R >>")
    data = raw_pdf(A3, page_extra=b"/Annots [8 0 R]", objects=[outline, item, field],
                   catalog_extra=b"/Outlines 6 0 R /AcroForm << /Fields [8 0 R] >>")
    wire, _, [entry] = office.pdf_reading(data)
    assert entry["page"] == 1

    def titles(source):
        with pypdfium2.PdfDocument(source) as document:
            return [item.get_title() for item in document.get_toc()]

    assert titles(wire) == titles(data) == ["Harbour chapter"]
    assert re.search(rb"/T\s*\(dauren_name\)", wire) and b"/AcroForm" in wire


def test_a_box_beyond_the_effective_box_is_not_left_behind():
    data = raw_pdf(A3, page_extra=b"/CropBox [50 60 842 1191] /BleedBox [0 0 842 1191]")
    wire = office.pdf_reading(data)[0]
    page = pypdfium2.PdfDocument(wire)[0]
    crop = page.get_cropbox()
    assert page.get_bleedbox(fallback_ok=False) == pytest.approx(crop)


# ---- AC-6: what still holds says why ----

def held(data):
    with pytest.raises(office.Held) as error:
        office.admit(data, "pdf", lambda *a, **k: None)
    return error.value


def test_a_pdf_over_128_pages_a_userunit_page_and_an_invalid_box_hold_as_before_with_no_copy_fact(monkeypatch):
    long = held(blank_pdf(*([A3] * 129)))
    assert long.args[0] == "comparison_office_pdf_page_limit" and "copy" not in long.facts
    unit = held(raw_pdf(A3, page_extra=b"/UserUnit 2"))
    assert unit.args[0] == "comparison_office_pdf_geometry_unsupported" and "copy" not in unit.facts
    monkeypatch.setattr(pypdfium2.PdfPage, "get_rotation", lambda self: 45)
    invalid = held(raw_pdf(A3))
    assert invalid.args[0] == "comparison_office_pdf_geometry_invalid" and "copy" not in invalid.facts
    with pytest.raises(office.Held, match="pdf_geometry_invalid"):
        office.pdf_oversized(raw_pdf(A3))


def test_the_first_pass_holds_where_pdf_geometry_holds():
    for data, reason in ((blank_pdf(*([A4] * 129)), "pdf_page_limit"),
                         (raw_pdf(A3, page_extra=b"/User#55nit 2"), "pdf_geometry_unsupported")):
        with pytest.raises(office.Held, match=reason):
            office.pdf_oversized(data)
        with pytest.raises(office.Held, match=reason):
            office.pdf_geometry(data)


@pytest.mark.parametrize("reason,builder", [
    ("unbuilt", lambda source, oversized: (_ for _ in ()).throw(pypdfium2.PdfiumError("could not save"))),
    ("over_limit", lambda source, oversized: source),
    ("over_input", lambda source, oversized: source + b"\0" * (office.WORKER_INPUT_LIMIT + 1)),
])
def test_a_copy_that_cannot_be_admitted_holds_the_raster_limit_with_the_facts_of_the_first_page_and_why(
        monkeypatch, reason, builder):
    monkeypatch.setattr(office, "reading_copy", builder)
    error = held(blank_pdf(A4, DOUBLE_LETTER, A3))
    assert error.args[0] == "comparison_office_pdf_raster_limit"
    assert error.facts["copy"] == reason
    assert error.facts["page"] == 2 and error.facts["edge_limit"] == office.EDGE and error.facts["area_limit"] == office.AREA


def test_a_password_pdf_is_held_encrypted_as_before_and_never_copied(monkeypatch):
    from memory_os.converters import pdf_text

    def password(source, *args, **kwargs):
        raise pypdfium2.PdfiumError("password", pypdfium2.raw.FPDF_ERR_PASSWORD)

    monkeypatch.setattr(office, "pdf_reading", password)
    with pytest.raises(pdf_text.PdfReadError, match="encrypted_pdf"):
        office.admit(raw_pdf(A3), "pdf", lambda *a, **k: None)


@pytest.mark.parametrize("error,name", [(pypdfium2.PdfiumError("no"), "PdfiumError"), (ValueError("no"), "ValueError"),
                                         (OSError("no"), "OSError")])
def test_an_unbuilt_copy_names_the_class_of_the_error_and_never_its_message(monkeypatch, error, name):
    monkeypatch.setattr(office, "reading_copy", lambda source, oversized: (_ for _ in ()).throw(error))
    held_copy = held(blank_pdf(A3))
    assert held_copy.facts["copy"] == "unbuilt" and held_copy.facts["error_class"] == name
    assert "no" not in repr({k: v for k, v in held_copy.facts.items() if k == "error_class"}).replace(name, "")


def test_an_error_the_copy_cannot_raise_is_not_swallowed_as_a_hold(monkeypatch):
    monkeypatch.setattr(office, "reading_copy", lambda source, oversized: (_ for _ in ()).throw(AttributeError("api")))
    with pytest.raises(AttributeError):
        office.admit(blank_pdf(A3), "pdf", lambda *a, **k: None)


def test_a_copy_that_saves_but_cannot_be_opened_is_unbuilt_and_not_a_malformed_pdf(monkeypatch):
    monkeypatch.setattr(office, "reading_copy", lambda source, oversized: b"%PDF-1.4 not a pdf")
    held_copy = held(blank_pdf(A3))
    assert held_copy.args[0] == "comparison_office_pdf_raster_limit"
    assert held_copy.facts["copy"] == "unbuilt" and held_copy.facts["error_class"] == "PdfiumError"


def test_a_known_limit_of_spec_117_a_tiling_pattern_on_resources_shared_with_another_page_is_not_kept_exact():
    """Pins what PDFium does, not what SPEC-117 would like: `FPDFPage_TransFormWithClip` also transforms the patterns of
    the page's resources, which a second page may share (or the page tree may supply). The copy is admitted and the text
    layers of both pages still read; the pattern fill's drawing is not asserted."""
    pattern = b"0 0 0 rg 0 0 10 10 re f"
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 20 20] /XStep 20 /YStep 20 /Resources << >> /Length %d >>\nstream\n"
        % len(pattern) + pattern + b"\nendstream",
        4: b"<< /Pattern << /P1 3 0 R >> /Font << /F1 5 0 R >> >>",
        5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    kids, number = [], 10
    for width, height, text in ((595, 842, b"Orchard gate"), (842, 1191, b"Harbour ledger")):
        content = b"/Pattern cs /P1 scn 50 50 300 300 re f BT /F1 24 Tf 72 %d Td (%s) Tj ET" % (height - 100, text)
        objects[number] = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Resources 4 0 R /Contents %d 0 R >>"
                           % (width, height, number + 1))
        objects[number + 1] = b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream"
        kids.append(number)
        number += 3
    objects[2] = b"<< /Type /Pages /Kids [%s] /Count 2 >>" % b" ".join(b"%d 0 R" % k for k in kids)
    out, offsets = bytearray(b"%PDF-1.4\n"), {}
    for key in sorted(objects):
        offsets[key] = len(out)
        out += b"%d 0 obj\n" % key + objects[key] + b"\nendobj\n"
    size = max(objects) + 1
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % size
    for key in range(1, size):
        out += (b"%010d 00000 n \n" % offsets[key]) if key in offsets else b"0000000000 65535 f \n"
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (size, xref)
    wire, facts, scaled = office.pdf_reading(bytes(out))
    assert [e["page"] for e in scaled] == [2] and office.pdf_geometry(wire) == facts
    with pypdfium2.PdfDocument(wire) as document:
        assert "Orchard gate" in document[0].get_textpage().get_text_range()
        assert "Harbour ledger" in document[1].get_textpage().get_text_range()


def owner_password_only_pdf():
    """An A3 page encrypted with RC4 (revision 2) under an owner password and an empty user password: it opens without
    one. The keys are derived here, as the PDF specification gives, from invented passwords."""
    import hashlib
    import struct

    pad_bytes = bytes.fromhex("28BF4E5E4E758A4164004E56FFFA01082E2E00B6D0683E802F0CA9FE6453697A")

    def rc4(key, data):
        state, j = list(range(256)), 0
        for i in range(256):
            j = (j + state[i] + key[i % len(key)]) % 256
            state[i], state[j] = state[j], state[i]
        i = j = 0
        out = bytearray()
        for byte in data:
            i = (i + 1) % 256
            j = (j + state[i]) % 256
            state[i], state[j] = state[j], state[i]
            out.append(byte ^ state[(state[i] + state[j]) % 256])
        return bytes(out)

    def padded(password):
        return (password + pad_bytes)[:32]

    ident, permissions = b"0123456789abcdef", -44
    owner = rc4(hashlib.md5(padded(b"owner")).digest()[:5], padded(b""))
    key = hashlib.md5(padded(b"") + owner + struct.pack("<i", permissions) + ident).digest()[:5]
    user = rc4(key, pad_bytes)
    content = rc4(hashlib.md5(key + struct.pack("<i", 4)[:3] + b"\0\0").digest()[:10],
                  b"BT /F1 24 Tf 72 1000 Td (Harbour ledger cobalt) Tj ET")
    objects = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 842 1191] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        4: b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        5: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        6: b"<< /Filter /Standard /V 1 /R 2 /O <%s> /U <%s> /P %d >>" % (owner.hex().encode(), user.hex().encode(), permissions),
    }
    out, offsets = bytearray(b"%PDF-1.4\n"), {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += b"%d 0 obj\n" % number + objects[number] + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 7\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % offsets[n] for n in range(1, 7))
    out += (b"trailer\n<< /Size 7 /Root 1 0 R /Encrypt 6 0 R /ID [<%s> <%s>] >>\nstartxref\n%d\n%%%%EOF\n"
            % (ident.hex().encode(), ident.hex().encode(), xref))
    return bytes(out)


def test_a_pdf_with_an_owner_password_only_opens_without_one_and_is_copied_and_read():
    data = owner_password_only_pdf()
    with pypdfium2.PdfDocument(data) as document:
        assert "Harbour ledger cobalt" in document[0].get_textpage().get_text_range()
    wire, facts, [entry] = office.pdf_reading(data)
    assert entry["page"] == 1 and entry["factor"] == 0.764
    with pypdfium2.PdfDocument(wire) as document:
        assert "Harbour ledger cobalt" in document[0].get_textpage().get_text_range()
