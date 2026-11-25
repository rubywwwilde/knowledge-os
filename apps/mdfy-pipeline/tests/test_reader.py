import hashlib
import logging
import os
from pathlib import Path

import pytest
import yaml

from memory_os import read_host_pdf
from memory_os import reader


SENTENCE = "The fictional archive opens at nine."


def pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 25 100 Td ({text}) Tj ET".encode("ascii")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200]"
        b" /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    data = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for number, obj in enumerate(objects, 1):
        offsets.append(len(data))
        data.extend(f"{number} 0 obj\n".encode("ascii") + obj + b"\nendobj\n")
    xref = len(data)
    data.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets[1:]:
        data.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    data.extend(f"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n{xref}\n%%EOF\n".encode("ascii"))
    return bytes(data)


def put_source(tmp_path, content):
    digest = hashlib.sha256(content).hexdigest()
    source = tmp_path / digest
    source.write_bytes(content)
    return source, digest


def test_extensionless_pdf_is_read_in_place(tmp_path, caplog):
    source, digest = put_source(tmp_path, pdf(SENTENCE))
    before = source.stat()
    with caplog.at_level(logging.INFO):
        result = read_host_pdf(source, digest)
    assert result.reason is None
    assert result.sha256 == digest
    assert result.reader == "pdfium"
    _, header, body = result.markdown.split("---\n", 2)
    assert yaml.safe_load(header) == {
        "kind": "pdf",
        "media_type": "application/pdf",
        "sha256": digest,
        "size_bytes": before.st_size,
        "converter": "pdfium",
    }
    assert body == f"\n{SENTENCE}\n"
    assert source.read_bytes() == pdf(SENTENCE)
    assert source.stat().st_ino == before.st_ino
    assert list(tmp_path.iterdir()) == [source]
    assert [record.message.split("]")[2][1:] for record in caplog.records] == [
        "STARTED", "VALIDATED", "SOURCE_OPENED", "SOURCE_READ", "IDENTITY_VERIFIED",
        "ROUTE_SELECTED", "EXTRACTION_STARTED", "DOCUMENT_OPENED", "PAGE_READ", "TEXT_EXTRACTED",
        "NOTE_RENDERED", "SOURCE_CONFIRMED",
        "FINISHED",
    ]
    assert all(result.operation_id in record.message for record in caplog.records)
    assert SENTENCE not in caplog.text
    assert str(source) not in caplog.text
    assert "[IMP:10]" not in caplog.text


@pytest.mark.parametrize("hidden", [False, True])
def test_wrapped_pdf_word_keeps_its_visible_hyphen_and_native_evidence(tmp_path, hidden):
    from memory_os.reader import read_eligible_text

    # The second Tj starts on the next line. Invisible trailing ink forces the glyph-by-glyph path.
    text = "work-) Tj 0 -16 Td (shop" + (") Tj 3 Tr (hidden" if hidden else "")
    path, digest = put_source(tmp_path, pdf(text))
    converted = read_host_pdf(path, digest)
    layer = read_eligible_text(path, digest)
    assert converted.reason is layer.reason is None
    body = converted.markdown.split("\n---\n\n", 1)[1]
    assert body == "work-shop\n" and layer.eligible_text == "work-shop"
    assert layer.native_pages == converted.native_pages
    assert converted.spans == [
        {"start_byte": 0, "end_byte": 9, "page": 1, "eligible": True},
        {"start_byte": 9, "end_byte": 10, "page": 1, "eligible": False},
    ]


def test_pdfium_hyphen_is_distinguished_from_literal_control_codes(tmp_path):
    # The octal escapes are source character codes. Only the line-ending hyphen is flagged by PDFium.
    path, digest = put_source(tmp_path, pdf(r"A\002B work-) Tj 0 -16 Td (shop\002end"))
    result = read_host_pdf(path, digest)
    assert result.reason is None
    body = result.markdown.split("\n---\n\n", 1)[1]
    assert body == "A\x02B work-shop\x02end\n"
    assert [body[s["start_byte"]:s["end_byte"]] for s in result.spans if s["eligible"]] == [
        "A", "B work-shop", "end",
    ]


@pytest.mark.parametrize(
    ("content", "reason", "stage"),
    [
        (b"%PDF-1.4\nINVALID", "malformed_pdf", "extract"),
        (b"Secret-like source text", "unsupported_format", "route"),
        (b"", "empty_source", "route"),
        (pdf(""), "no_text", "extract"),
    ],
)
def test_refusals_are_correlated_and_safe(tmp_path, caplog, content, reason, stage):
    source, digest = put_source(tmp_path, content)
    with caplog.at_level(logging.INFO):
        result = read_host_pdf(source, digest)
    assert result.reason == reason
    assert result.markdown is None
    failures = [record.message for record in caplog.records if "[IMP:10]" in record.message]
    assert len(failures) == 1
    assert f"stage={stage} reason={reason}" in failures[0]
    assert result.operation_id in failures[0]
    assert str(source) not in caplog.text
    assert "Secret-like source text" not in caplog.text
    assert "outcome=failed" in caplog.records[-1].message


def test_symlink_fifo_and_invalid_path_are_refused(tmp_path):
    source, digest = put_source(tmp_path, pdf(SENTENCE))
    link = tmp_path / "link"
    link.symlink_to(source)
    fifo = tmp_path / "fifo"
    os.mkfifo(fifo)
    assert read_host_pdf(link, digest).reason == "unsupported_source"
    assert read_host_pdf(fifo, digest).reason == "unsupported_source"
    assert read_host_pdf(source.name, digest).reason == "invalid_path"
    assert read_host_pdf(tmp_path / "missing", digest).reason == "source_missing"
    assert read_host_pdf(source, "private invalid digest").reason == "invalid_digest"
    assert read_host_pdf(source, "0" * 64).reason == "source_changed"


@pytest.mark.parametrize("action", ["replace", "modify"])
def test_change_while_processing_refuses_success(tmp_path, monkeypatch, action):
    source, digest = put_source(tmp_path, pdf(SENTENCE))
    original = reader.extract_text
    changed = pdf("The fictional archive opens at four.")

    def mutate(content, event):
        if action == "replace":
            replacement = tmp_path / "replacement"
            replacement.write_bytes(changed)
            replacement.replace(source)
        else:
            source.write_bytes(changed)
        return original(content, event)

    monkeypatch.setattr(reader, "extract_text", mutate)
    result = read_host_pdf(source, digest)
    assert result.reason == "source_changed"
    assert result.markdown is None
    assert source.read_bytes() == changed


def test_exception_messages_do_not_enter_log(tmp_path, monkeypatch, caplog):
    source, digest = put_source(tmp_path, pdf(SENTENCE))

    def fail(*_args):
        raise ValueError(str(source))

    monkeypatch.setattr(reader, "render_note", fail)
    result = read_host_pdf(source, digest)
    assert result.reason == "unexpected_error"
    assert "stage=render reason=unexpected_error error_class=ValueError" in caplog.text
    assert str(source) not in caplog.text


def test_info_trace_counts_one_page_without_logging_its_text(tmp_path, caplog):
    source, digest = put_source(tmp_path, pdf(SENTENCE))
    with caplog.at_level(logging.INFO, logger="memory_os.reader"):
        result = read_host_pdf(source, digest)
    assert result.reason is None
    page_events = [record.message for record in caplog.records if "[PAGE_READ]" in record.message]
    assert len(page_events) == 1
    assert "[IMP:8][extract_text]" in page_events[0]
    assert f"operation_id={result.operation_id}" in page_events[0]
    assert f"page=1 layer_characters={len(SENTENCE)} extracted_characters={len(SENTENCE)}" in page_events[0]
    assert SENTENCE not in caplog.text


def test_registered_format_owns_both_durable_reads(tmp_path, monkeypatch):
    from memory_os import routes
    from memory_os.door import Door
    from memory_os.reader import ReadResult

    contents = b"Fictional format signature\nOriginal source"
    source, digest = put_source(tmp_path, contents)
    instance = tmp_path / "instance"
    instance.mkdir()
    reads = []

    def convert(path, expected, _roles):
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected == digest
        reads.append("convert")
        return ReadResult("op", digest, "fictional", "---\nkind: fictional\n---\n\nBody\n", None), None

    def layer(path, expected):
        assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == expected == digest
        reads.append("layer")
        return ReadResult("op", digest, "fictional", None, None, eligible_text="Original source")

    class Roles:
        text = "fictional model"
        page = None

        def describe(self, expected, eligible):
            assert expected == digest and eligible == "Original source"
            return {"topic": "Fictional archive"}

    monkeypatch.setitem(routes._ROUTES, "fictional",
                        routes.FormatRoute(b"Fictional format signature\n", convert, layer))
    door = Door(instance, roles=Roles())
    door.start()
    try:
        door.submit(str(source), 0, "submit")
        result = door.get(digest, 5, "result")
        assert result["kind"] == "fictional"
        assert result["stages"]["convert"]["state"] == "done"
        assert result["stages"]["describe"]["state"] == "done"
        assert result["note"]["header"]["topic"] == "Fictional archive"
        assert reads == ["convert", "layer"]
    finally:
        door.close()
