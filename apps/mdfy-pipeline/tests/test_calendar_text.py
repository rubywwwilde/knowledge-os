"""Passive event readings stay in the ordinary text evidence and size contract."""

from hashlib import sha256

import pytest

from memory_os.converters import text
from memory_os.notes import split_note
from memory_os.reader import read_host_text
from test_door import running


def invitation(fields):
    return f"BEGIN:VCALENDAR\nBEGIN:VEVENT\n{fields}\nEND:VEVENT\nEND:VCALENDAR\n\n".encode()


def test_calendar_source_and_reading_share_eligible_bytes(tmp_path):
    source = invitation(
        'SUMMARY;X-REF="a:b;c":Мас\n тер\n\tская\\, зал\\; 4\n'
        'LOCATION:Étage 2\nDESCRIPTION:one\\ntwo\\\\three\n'
        'DTSTART;TZID="Asia/Kathmandu":20320229T111201\nDTEND:20320229T071000Z\n'
        'END:VEVENT\nBEGIN:VEVENT\nSUMMARY:Break\nDTSTART;VALUE=DATE:20320301\nDTEND:20320302'
    )
    raw = b"\xef\xbb\xbf" + source.replace(b"\n", b"\r\n")
    path = tmp_path / "opaque"
    path.write_bytes(raw)
    digest = sha256(raw).hexdigest()
    result = read_host_text(path, digest)
    header, body = split_note(result.markdown)
    assert (header["size_bytes"], header["sha256"]) == (len(raw), digest)
    assert body.encode().startswith(source)
    assert result.spans == [{"start_byte": 0, "end_byte": len(body.encode()), "eligible": True}]
    first, second = body.removeprefix(source.decode()).split("### Event 2")
    assert "### Event 1" in first and "Мастерская, зал; 4" in first and "Étage 2" in first
    assert "one\n  two\\three" in first and "Break" not in first
    assert "2032-02-29 11:12:01 Asia/Kathmandu" in first and "2032-02-29 07:10:00 UTC" in first
    assert "Break" in second and "2032-03-01\n" in second and "2032-03-02 (exclusive)" in second
    instance = tmp_path / "instance"
    instance.mkdir()
    with running(instance) as door:
        prior = door.submit(str(path), 5, "unknown")
        assert prior["kind"] == "unknown"
        for label in ("promotion", "repeat"):
            reply = door.submit(str(path), 5, label, format="text", expected_sha256=digest)
            assert reply["item_id"] == prior["item_id"]
            assert reply["note"]["markdown"] == result.markdown
            assert reply["stages"]["describe"]["reason"] == "model_not_configured"


def test_recurrence_qualifiers_without_expansion_or_nested_fields():
    raw = invitation(
        'ATTENDEE;MEMBER="mailto:a@example.invalid","mailto:b@example.invalid":mailto:c@example.invalid\n'
        "STATUS:CANCELLED\nRRULE:FREQ=SECONDLY;COUNT=999999999\n"
        "RECURRENCE-ID;RANGE=THISANDFUTURE:20330801T080000\n"
        "EXDATE:20330802T080000,20330803T080000\nDTSTART:20330229T054501\nDTEND:20330801T240000\n"
        "ATTACH:https://example.invalid/x\nATTACH;ENCODING=BASE64;VALUE=BINARY:QQ==\n"
        "BEGIN:VALARM\nDESCRIPTION:hidden\nEND:VALARM"
    ).replace(b"BEGIN:VEVENT", b"METHOD:CANCEL\nBEGIN:VEVENT")
    events = []
    reading = text.convert_text(raw, "0" * 64, lambda *a, **k: events.append((a, k))).body[len(raw):]
    assert "METHOD: CANCEL" in reading and "STATUS: CANCELLED" in reading
    assert "FREQ=SECONDLY;COUNT=999999999" in reading and reading.count("### Event") == 1
    assert "2033-08-01 08:00:00 RANGE=THISANDFUTURE" in reading
    assert "2033-08-02 08:00:00\n" in reading and "2033-08-03 08:00:00\n" in reading
    assert all(field not in reading for field in ("DTSTART", "DTEND", "hidden", "ATTACH", "QQ==", "https"))
    assert events[-1] == ((9, "CALENDAR_READING"), {"outcome": "rendered", "events": 1})


def test_calendar_budget_preserves_every_literal_byte(monkeypatch):
    raw = invitation("SUMMARY:Лес")
    full = text.convert_text(raw, "0" * 64)
    monkeypatch.setattr(text, "MAX_MARKDOWN_BYTES", len(full.markdown.encode()) - 1)
    events = []
    literal = text.convert_text(raw, "0" * 64, lambda *a, **k: events.append(k))
    assert events[-1]["outcome"] == "omitted_limit"
    assert literal.body.encode() == raw
    monkeypatch.setattr(text, "MAX_MARKDOWN_BYTES", len(literal.markdown.encode()) - 1)
    with pytest.raises(text.TextConversionError, match="markdown_limit"):
        text.convert_text(raw, "0" * 64)


@pytest.mark.parametrize("raw", [
    invitation("SUMMARY:missing end").split(b"END:VEVENT")[0],
    invitation("BEGIN:VALARM\nSUMMARY:unclosed"),
    invitation("SUMMARY:closed") + b"unrelated",
    b"Notes\n" + invitation("SUMMARY:quoted"),
])
def test_broken_or_embedded_calendar_is_literal(raw):
    assert text.convert_text(raw, "0" * 64).body.encode() == raw
