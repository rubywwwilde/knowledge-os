"""Fictional PDF coverage for the visible layer, page routes and partial results."""

from hashlib import sha256
import struct

from memory_os.converters import pdf_geometry, pdf_text
from memory_os.model_roles import ModelError
from memory_os.reader import read_eligible_text, read_host_pdf


VISIBLE = b"The fictional archive opens promptly at nine every weekday."
HIDDEN = b"This hidden sentence must never reach a description."
IMAGE = b"q 100 0 0 95 20 80 cm /Im Do Q"


def text(value, *, x=25, y=140, mode=0):
    return f"BT /F1 12 Tf {x} {y} Td {mode} Tr (".encode() + value + b") Tj ET"


def stream(data, options=b""):
    return b"<< " + options + f" /Length {len(data)} >>\nstream\n".encode() + data + b"\nendstream"


def fixture_pdf(contents, to_unicode=None):
    """`to_unicode`: bytes of a ToUnicode map for the font, so native text can be in any script."""
    tail = f" /ToUnicode {8 + 2*len(contents)} 0 R" if to_unicode else ""
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        (f"<< /Type /Pages /Count {len(contents)} /Kids ["
         + " ".join(f"{8 + 2*i} 0 R" for i in range(len(contents))) + "] >>").encode(),
        f"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica{tail} >>".encode(),
        stream(b"\xff\x80\x00\x40", b"/Type /XObject /Subtype /Image /Width 2 /Height 2"
               b" /ColorSpace /DeviceGray /BitsPerComponent 8"),
        b"<< /ca 0 /CA 0 >>",
        stream(b"0 0 20 20 re f", b"/Type /XObject /Subtype /Form /BBox [0 0 20 20]"
               b" /Resources << >>"),
        stream(b"q 3 0 0 3 0 0 cm /Inner Do Q", b"/Type /XObject /Subtype /Form /BBox [0 0 60 60]"
               b" /Resources << /XObject << /Inner 6 0 R >> >>"),
    ]
    for i, content in enumerate(contents):
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /CropBox [0 0 400 400]"
            b" /Resources << /Font << /F1 3 0 R >> /XObject << /Im 4 0 R /Fm 7 0 R >>"
            b" /ExtGState << /Clear 5 0 R >> >> /Contents " + f"{9 + 2*i} 0 R >>".encode())
        objects.append(stream(content))
    if to_unicode:
        objects.append(stream(to_unicode))
    data = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for offset in offsets:
        data.extend(f"{offset:010d} 00000 n \n".encode())
    data.extend(f"trailer\n<< /Root 1 0 R /Size {len(objects)+1} >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(data)


def put(tmp_path, contents):
    source = tmp_path / "fiction.pdf"
    data = fixture_pdf(contents)
    source.write_bytes(data)
    return source, sha256(data).hexdigest()


def body(result):
    return result.markdown.split("---\n", 2)[2].strip()


def test_mixed_and_scan_appear_in_source_order_with_native_text(tmp_path):
    source = put(tmp_path, [
        text(VISIBLE),
        text(b"Figure introduction", y=250) + b" " + IMAGE,
        text(b"Covered", x=35, y=110) + b" " + text(HIDDEN, mode=3, y=200) + b" " + IMAGE,
        b"",
        b"q 1 0 0 1 200 200 cm /Fm Do Q " + text(b"Table introduction"),
        text(b"End of document"),
    ])
    calls = []

    def page_reader(number, png, mode):
        assert pdf_text._pdfium_lock.acquire(blocking=False)
        pdf_text._pdfium_lock.release()
        assert png.startswith(b"\x89PNG\r\n\x1a\n")
        width, height = struct.unpack(">II", png[16:24])
        assert max(width, height) <= 2048 and width * height <= 4_000_000
        assert len(png) <= 4 * 1024 * 1024
        calls.append((number, mode))
        return f"Fictional visual {number}"

    result = read_host_pdf(*source, page_reader=page_reader)
    assert result.reason is None
    assert calls == [(2, "mixed"), (3, "scan"), (5, "mixed")]
    assert result.pages == dict(text=2, mixed=2, scan=1, blank=1, unread=0,
                                model_read=3, visual_unread=0)
    assert body(result) == "\n\n".join((
        VISIBLE.decode(), "Figure introduction", "### Visual content (page 2)", "Fictional visual 2",
        "Fictional visual 3", "Table introduction", "### Visual content (page 5)", "Fictional visual 5",
        "End of document",
    ))
    described = read_eligible_text(*source)
    assert described.reason is None and described.markdown is None
    assert described.eligible_text == "\n\n".join((VISIBLE.decode(), "Figure introduction",
                                                      "Table introduction", "End of document"))
    assert result.eligible_text == described.eligible_text


def test_hidden_opacity_clip_and_no_text(tmp_path):
    source = put(tmp_path, [
        text(HIDDEN, mode=3),
        b"/Clear gs " + text(HIDDEN),
        b"q 0 0 20 20 re W n " + text(HIDDEN) + b" Q",
        text(HIDDEN, x=410),
    ])
    result = read_host_pdf(*source)
    assert result.reason == "visual_unread"
    assert result.pages["unread"] == 4
    described = read_eligible_text(*source)
    assert described.reason is None
    assert described.eligible_text == ""


def test_rules_and_overlapping_paint_do_not_inflate_coverage(tmp_path):
    source = put(tmp_path, [
        text(VISIBLE) + b" 5 80 350 1 re f 100 20 1 210 re f",
        text(VISIBLE) + b" 45 80 18 18 re f" * 7,
        text(VISIBLE) + b" 5 80 90 40 re n q 0 0 2 2 re W n 30 70 90 40 re f Q",
    ])
    result = read_host_pdf(*source)
    assert result.reason is None
    assert result.pages["text"] == 3


def test_page_model_failures_retain_native_markdown(tmp_path, caplog):
    source = put(tmp_path, [text(VISIBLE) + b" " + IMAGE, IMAGE, text(VISIBLE) + b" " + IMAGE])
    base = read_host_pdf(*source)

    def read(number, _png, _mode):
        if number == 1:
            return VISIBLE.decode().upper().replace(" ", "  ")
        if number == 2:
            raise ModelError("model_timeout")
        return " \t\n "

    result = read_host_pdf(*source, page_reader=read)
    assert result.reason is None
    assert result.markdown == base.markdown
    assert result.pages["visual_unread"] == 3
    assert result.pages["model_read"] == 0
    assert VISIBLE.decode() not in caplog.text


def test_object_limit_withholds_page_from_description(tmp_path, monkeypatch):
    source = put(tmp_path, [
        text(HIDDEN) + b" 20 20 40 40 re f 100 100 40 40 re f",
        text(VISIBLE),
    ])
    monkeypatch.setattr(pdf_geometry, "MAX_OBJECTS", 2)
    result = read_host_pdf(*source)
    assert result.reason is None
    assert result.pages["unread"] == 1
    assert body(result) == VISIBLE.decode()
    assert read_eligible_text(*source).eligible_text == VISIBLE.decode()


def test_rendered_utf8_spans_cover_native_and_visual_text_at_correct_offsets(tmp_path):
    from memory_os.notes import split_note
    from memory_os.provenance import assemble_body

    source = put(tmp_path, [
        text(b"First visible line", y=220) + b" " + text(b"Second visible line", y=200) + b" " + IMAGE,
        text(HIDDEN, mode=3) + b" " + IMAGE,
        text(b"Visible conclusion"),
    ])
    result = read_host_pdf(*source, page_reader=lambda *_: "Échelle visuelle\r\nSeconde ligne.")
    assert result.reason is None
    _, physical = split_note(result.markdown)
    raw = physical.encode()
    spans = result.spans
    assert spans[0]["start_byte"] == 0 and spans[-1]["end_byte"] == len(raw)
    assert all(left["end_byte"] == right["start_byte"] for left, right in zip(spans, spans[1:]))
    source_parts = [
        (span["page"], raw[span["start_byte"]:span["end_byte"]].decode())
        for span in spans if span["eligible"]
    ]
    assert source_parts == [(1, "First visible line\nSecond visible line"), (3, "Visible conclusion")]
    assert raw.count("Échelle visuelle\nSeconde ligne.".encode()) == 2
    reread = read_eligible_text(*source)
    assert assemble_body(reread.native_pages, result.visual_answers) == (physical, spans)


def test_hidden_glyph_without_rendered_width_breaks_keyword_evidence():
    from memory_os.provenance import NativePage, assemble_body, native_fragments

    # Bounded rendering consists of two approved fragments whose original adjacency was interrupted.
    inspected = [("A", True, False), ("B", True, True)]
    page = NativePage("text", native_fragments("AB", inspected))
    physical, spans = assemble_body((page,), {})
    assert physical == "AB\n"
    assert spans == [
        {"start_byte": 0, "end_byte": 1, "page": 1, "eligible": True},
        {"start_byte": 1, "end_byte": 2, "page": 1, "eligible": True, "gap_before": True},
        {"start_byte": 2, "end_byte": 3, "page": 1, "eligible": False},
    ]


def test_structured_page_reader_retains_scan_evidence_and_mixed_failure_is_partial(tmp_path):
    source = put(tmp_path, [text(VISIBLE, y=250) + b" " + IMAGE, IMAGE])
    scan = {"text": "Carte fluviale\r\nPar Éva", "claims": [],
            "credits": [{"role": "author", "value": "Éva", "quote": "Par Éva"}]}
    calls = []

    def read(number, png, mode):
        calls.append((number, mode))
        return scan if mode == "scan" else {"text": "discard this malformed visual answer", "claims": {}}

    result = read_host_pdf(*source, page_reader=read)
    assert calls == [(1, "mixed"), (2, "scan")]
    assert result.reason is None
    assert result.pages["visual_unread"] == result.pages["model_read"] == 1
    assert result.eligible_text == VISIBLE.decode()
    assert result.visual_answers == {2: "Carte fluviale\nPar Éva"}
    assert result.visual_evidence == {2: {"claims": [], "credits": scan["credits"]}}
    assert body(result) == VISIBLE.decode() + "\n\nCarte fluviale\nPar Éva"


def test_page_provider_keeps_rejected_credit_in_count_only(tmp_path, monkeypatch, caplog):
    from memory_os.model_roles import ModelRoles, Role

    source = put(tmp_path, [IMAGE])
    caption = "Figure: Asha inspects the sluice."
    answer = {"text": caption + "\nBy 李静", "claims": [],
              "credits": [{"role": "author", "value": "Asha", "quote": caption},
                          {"role": "author", "value": "李静", "quote": "By 李静"}]}
    monkeypatch.setattr(Role, "ask", lambda *args, **_: answer)
    roles = ModelRoles(page_role=Role("fixture", "http://127.0.0.1", ""))
    with caplog.at_level("INFO"):
        result = read_host_pdf(*source, page_reader=roles.page_reader(source[1]))
    assert result.visual_evidence == {1: {"claims": [], "credits": answer["credits"][1:]}}
    assert "credits=1 dropped_claims=0 dropped_credits=1" in caplog.text
    assert caption not in caplog.text and "李静" not in caplog.text
