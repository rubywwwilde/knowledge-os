"""The layout model can call lines of text a picture, above all on a page with little on it. Their words are in the note, so
the file must not say that a picture was not read; whatever else is painted there must still be reported. The worker's
reply is invented, on small PDFs built here; no model is called."""

import hashlib

import pypdfium2
import pytest

import test_docling_holds_a10 as a10
from memory_os import not_run, visual_input
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from test_docling_turned_pages import UPRIGHT, stored_box, where

SIZE = (400, 400)
LINE = "The harbour keeps 42 spare ropes for the evening watch"
PLACE = (4, 130, 330, 215)      # left, bottom, right, top: what the layout model calls a picture
TEXT = f"BT 0 g /F1 9 Tf 8 140 Td ({LINE}) Tj ET"
BOX = "0.9 0.95 1 rg 6 131 320 82 re f"      # a ground that fills most of the place
TICKS = "\n".join(f"{20 + 60 * k} 152 m {20 + 60 * k} 160 l S" for k in range(5))
TILE = (b"<< /Type /Pattern /PatternType 1 /PaintType 1 /TilingType 1 /BBox [0 0 20 20] /XStep 20 /YStep 20 /Resources << >>"
        b" /Length 45 >>\nstream\n1 0 0 rg 0 0 9 9 re f 0 0 1 rg 9 9 9 9 re f  \nendstream")
SHADING = (b"<< /ShadingType 2 /ColorSpace /DeviceRGB /Coords [8 0 300 0] /Function << /FunctionType 2 /Domain [0 1]"
           b" /C0 [1 0 0] /C1 [0 0 1] /N 1 >> >>")
GLYPH = b"<< /Length 88 >>\nstream\n1000 0 0 0 1000 1000 d1 100 100 200 700 re f 400 100 200 400 re f 700 100 200 800 re f     \nendstream"
DRAWN = (b"<< /Type /Font /Subtype /Type3 /FontBBox [0 0 1000 1000] /FontMatrix [.001 0 0 .001 0 0] /CharProcs << /pic 7 0 R >>"
         b" /Encoding << /Type /Encoding /Differences [65 /pic] >> /FirstChar 65 /LastChar 65 /Widths [1000] /Resources << >> >>")
CMAP = b"""/CIDInit /ProcSet findresource begin 12 dict begin begincmap /CMapType 2 def
1 begincodespacerange <00> <FF> endcodespacerange 1 beginbfchar <41> <E001> endbfchar endcmap end end"""
ICONS = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 12 0 R >>"      # its letter A is a sign of private use
FORM = b"<< /Type /XObject /Subtype /Form /BBox [0 0 400 400] /Length 45 >>\nstream\n0 G 2 w 20 160 m 90 200 l 160 165 l S        \nendstream"


def page_pdf(content, annotations=b"", kind=UPRIGHT):
    matrix, stored = where(kind, SIZE)
    x, y = kind[1]
    data = (f"q {' '.join(map(str, matrix))} cm\n{content}\nQ").encode("latin-1")
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
               b"<< /Type /Page /Parent 2 0 R /MediaBox [%g %g %g %g] /Rotate %d /Contents 4 0 R /Annots [%s] /Resources <<"
               b" /Font << /F1 5 0 R /T3 6 0 R /F2 11 0 R >> /Pattern << /P1 8 0 R >> /Shading << /S1 9 0 R >> /XObject << /X1 10 0 R >> >> >>"
               % (x, y, x + stored[0], y + stored[1], kind[0], annotations),
               b"<< /Length %d >>\nstream\n" % len(data) + data + b"\nendstream",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>", DRAWN, GLYPH, TILE, SHADING, FORM, ICONS,
               b"<< /Length %d >>\nstream\n" % len(CMAP) + CMAP + b"\nendstream"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    start = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return bytes(out + b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, start))


def convert(tmp_path, monkeypatch, paint="", *, over="", note=LINE, annotations=b"", kind=UPRIGHT, refusal="model_refused",
            place=PLACE, elsewhere=()):
    """The pictures counted as unread, by reason, for a page with LINE, `paint` under it and `over` over it, when the layout model
    calls `place` a picture, and the text it reads there is `note` and in the upper part of the page `elsewhere`. The page model
    refuses what it is asked for."""
    data = page_pdf(f"{paint}\n{TEXT}\n{over}", annotations, kind)
    where_it_is = lambda box: {"page": 1, "bbox": {"l": box[0], "b": box[1], "r": box[2], "t": box[3], "coord_origin": "BOTTOMLEFT"}}
    items = [{"id": "#/pictures/0", "kind": "picture", "location": where_it_is(place)},
             {"id": "#/texts/0", "kind": "paragraph", "text": note, "location": where_it_is((8, 138, 320, 150)) | {"picture": "#/pictures/0"}},
             *({"id": f"#/texts/{n}", "kind": "paragraph", "text": text, "location": where_it_is((8, 298, 320, 310))}
               for n, text in enumerate(elsewhere, 1))]

    def worker(trial, kind, wire, **options):
        return {"items": items, "chunks": [[item["id"] for item in items]],
                "versions": {"docling": "2.99.0", "docling-core": "2.82.0",
                             "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"},
                "metrics": {"transport_sha256": office.sha(wire), "losses": []}}

    def refuse(*args, **options):
        return visual_input.VisualRefusal(refusal)

    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    monkeypatch.setattr(cmp, "read_worker", worker)
    monkeypatch.setattr(visual_input, "read_visual", refuse)
    source = tmp_path / "source.pdf"
    source.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    trial = cmp.Trial(tmp_path, source, source, office.MODE, default=True)
    with not_run.collecting() as ledger:
        markdown, _, provenance = cmp.prepare_office(trial, str(source), "pdf", digest, "e1", "unit-line", a10.PAGE, a10.Events())
    receipt = cmp.read_office_receipt(tmp_path, digest, "e1", "unit-line", markdown, provenance)
    assert receipt["status"] == "ready", receipt["reason"]
    assert sorted(item["id"] for item in receipt["items"]) == sorted(item["id"] for item in items)      # the picture itself always stays
    # What was asked and answered stays in the receipt, by which two conversions of a file are compared.
    [slot] = receipt["office"]["slots"]
    assert receipt["office"]["unread"] == {"1": slot["outcome"]} and slot["outcome"] in (refusal, "region_geometry_unsupported")
    return dict(ledger)


@pytest.mark.parametrize("kind", [UPRIGHT, (90, (0, 0), None, False), (180, (50, 70), None, False), (270, (-120, -200), None, False)],
                         ids=["upright", "90", "180-shifted", "270-shifted"])
def test_a_line_of_text_called_a_picture_does_not_make_the_file_partly_read(tmp_path, monkeypatch, kind):
    assert convert(tmp_path, monkeypatch, kind=kind) == {}


@pytest.mark.parametrize("paint", [
    "1 g 0 0 400 400 re f",                          # the white ground some programs paint under every page
    "0.9 0.95 1 rg 0 0 400 400 re f",
    "0.1 0.3 0.7 rg 8 160 39 4 re f",                # a short bar over a heading
    "0 G 0.5 w 8 135 m 305 135 l S",
    "1 g 0 0 400 400 re f 0.1 0.3 0.7 rg 8 160 39 4 re f",
], ids=["white-ground", "tinted-ground", "bar", "rule", "ground-and-bar"])
def test_a_plain_ground_or_one_plain_bar_beside_the_text_is_no_picture(tmp_path, monkeypatch, paint):
    assert convert(tmp_path, monkeypatch, paint) == {}


@pytest.mark.parametrize("wide, high", [(310, 50), (310, 60), (320, 70), (320, 82)])
def test_a_plain_box_that_fills_most_of_the_place_is_a_ground_too(tmp_path, monkeypatch, wide, high):
    assert .55 < wide * high / (326 * 85) < .96
    assert convert(tmp_path, monkeypatch, f"0.9 0.95 1 rg 6 131 {wide} {high} re f") == {}


@pytest.mark.parametrize("form", ["the evening lamps", "the eve- ning lamps", "the eve-ning lamps"], ids=["joined", "two-parts", "hyphen-kept"])
def test_a_word_split_at_the_end_of_a_line_is_found_in_the_note(tmp_path, monkeypatch, form):
    over = "BT /F1 9 Tf 8 185 Td (the eve-) Tj ET BT /F1 9 Tf 8 174 Td (ning lamps) Tj ET"
    with pypdfium2.PdfDocument(page_pdf(over)) as pdf:
        assert "eve\x02ning" in pdf[0].get_textpage().get_text_bounded()       # what makes it one word that no note has
    assert convert(tmp_path, monkeypatch, over=over, note=f"{LINE} {form}") == {}


def test_a_place_too_thin_to_be_drawn_is_counted_and_does_not_stop_the_conversion(tmp_path, monkeypatch):
    assert sum(convert(tmp_path, monkeypatch, place=(8, 142, 320, 142.1)).values()) == 1


def test_a_photograph_elsewhere_on_the_page_does_not_make_the_text_a_picture(tmp_path, monkeypatch):
    assert convert(tmp_path, monkeypatch, "q 200 0 0 100 100 280 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q") == {}


@pytest.mark.parametrize("reason", ["model_unreachable", "model_not_configured"])
def test_while_the_page_model_is_away_or_not_set_up_the_picture_waits_as_any_other(tmp_path, monkeypatch, reason):
    assert convert(tmp_path, monkeypatch, "1 g 0 0 400 400 re f", refusal=reason) == {reason: 1}


@pytest.mark.parametrize("drawn", [
    {"paint": "0 g " + " ".join(f"{8 + 4 * n} 160 {1 + n % 3} 28 re f" for n in range(30))},
    {"paint": "0 g " + " ".join(f"{10 + 9 * n} {160 + n * 7 % 40} 1.5 1.5 re f" for n in range(30))},
    {"paint": f"0 G 1 w 8 156 m 300 156 l S\n{TICKS}"},
    {"paint": f"0 G 0 w 8 156 m 300 156 l S\n{TICKS}"},
    {"paint": "0.2 g 20 160 8 20 re f 40 160 8 35 re f"},
    {"paint": "0 G 1 w 20 160 60 30 re S"},
    {"paint": "0 g 20 160 m 28 190 l 36 160 l f"},
    {"paint": "q 8 160 296 9 re W n /S1 sh Q"},
    {"paint": "/Pattern cs /P1 scn 8 160 200 9 re f"},
    {"paint": "q 9 0 0 9 200 160 cm BI /W 1 /H 1 /CS /G /BPC 8 ID \x80 EI Q"},
    {"paint": "/X1 Do"},
    {"paint": f"{BOX} 0 g " + " ".join(f"{10 + 5 * n} 160 {3 + n % 2} 28 re f" for n in range(55))},
    {"paint": f"{BOX} 0.2 g 20 160 40 20 re f 80 160 40 35 re f"},
    {"paint": f"{BOX} 0 0 1 RG 1 w 20 165 m 40 190 l 55 160 l 70 185 l 90 170 l S"},
    {"paint": f"{BOX} 1 0 0 RG 2 w 60 180 m 60 200 100 200 100 180 c 100 160 60 160 60 180 c S"},
    {"paint": "0 G 0.5 w " + " ".join(f"8 {y} m 300 {y} l S" for y in (156, 172, 188))},
    {"over": "BT /T3 40 Tf 8 160 Td (A) Tj ET", "note": f"{LINE} A"},
    {"over": "BT /F2 40 Tf 8 160 Td (A) Tj ET", "note": f"{LINE} \ue001"},
    {"annotations": b"<< /Type /Annot /Subtype /Square /F 4 /Rect [100 150 180 175] /C [1 0 0] /IC [1 .8 .8] >>"},
], ids=["barcode", "scatter", "timeline", "timeline-of-hairlines", "bars", "frame", "triangle", "gradient", "pattern", "tiny-image",
        "form", "barcode-on-a-box", "chart-on-a-box", "signature-on-a-box", "stamp-on-a-box", "ruled-lines", "drawn-letter", "icon", "annotation"])
def test_what_is_painted_beside_the_text_is_still_reported(tmp_path, monkeypatch, drawn):
    assert convert(tmp_path, monkeypatch, **drawn) in ({"region_geometry_unsupported": 1}, {"model_refused": 1})


@pytest.mark.parametrize("kind", [(90, (0, 0), None, False), (180, (50, 70), None, False), (270, (-120, -200), None, False)],
                         ids=["90", "180-shifted", "270-shifted"])
def test_a_drawing_beside_the_text_is_still_reported_on_a_turned_page(tmp_path, monkeypatch, kind):
    """Two bars in the upper right corner of the place, which nothing else of the page is like."""
    paint = "0 g 300 190 6 20 re f 312 190 6 12 re f"
    assert sum(convert(tmp_path, monkeypatch, paint, kind=kind).values()) == 1


@pytest.mark.parametrize("over, note", [
    ("", "The harbour keeps spare ropes for the evening watch"),                              # the 42 is not in the note
    ("BT /F1 9 Tf 8 170 Td (spare ropes) Tj ET", LINE),                                       # printed twice, once in the note
], ids=["word-missing", "word-once-too-few"])
def test_a_picture_whose_words_are_not_all_in_the_note_is_still_reported(tmp_path, monkeypatch, over, note):
    assert convert(tmp_path, monkeypatch, over=over, note=note) == {"region_geometry_unsupported": 1}


def test_a_word_that_the_note_has_only_elsewhere_on_the_page_is_not_taken_for_the_one_in_the_picture(tmp_path, monkeypatch):
    over = "BT /F1 9 Tf 8 170 Td (Lamp 42) Tj ET BT /F1 9 Tf 8 300 Td (Lamp 42) Tj ET"
    assert convert(tmp_path, monkeypatch, over=over, elsewhere=["Lamp 42"]) == {"region_geometry_unsupported": 1}
    (tmp_path / "read").mkdir()
    assert convert(tmp_path / "read", monkeypatch, over=over, note=f"{LINE} Lamp 42", elsewhere=["Lamp 42"]) == {}
