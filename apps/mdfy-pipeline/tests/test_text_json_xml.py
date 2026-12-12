"""JSON and XML are text (SPEC-007, amendment of 2026-12-12); an HTML or XHTML document is still refused."""

import pytest

from memory_os.converters.text import TextConversionError, convert_text

DIGEST = "0" * 64


@pytest.mark.parametrize("raw", [
    b'{"name": "invented chat", "messages": [{"from": "A", "text": "hello"}]}',
    b"[1, 2, 3]\n",
    b'<?xml version="1.0" encoding="UTF-8"?>\n<catalog><item id="1">box</item></catalog>\n',
    b"<catalog><item>no declaration</item></catalog>",
    b'<?xml version="1.0"?>\n<?xml-stylesheet href="a.xsl"?>\n<!-- lead -->\n<feed><title>t</title></feed>\n',
    b"<!-- never closed <html><body>x</body></html>",
    b'<?xml version="1.0"\n',
    b"<!DOCTYPE note SYSTEM \"note.dtd\">\n<note>n</note>\n",
])
def test_json_and_xml_in_utf8_with_lf_are_kept_as_they_are(raw):
    assert convert_text(raw, DIGEST).body.encode("utf-8") == raw


def test_json_and_xml_are_normalized_like_any_text():
    # A leading BOM is removed and CRLF becomes LF, as for TXT and Markdown.
    raw = b'\xef\xbb\xbf<?xml version="1.0"?>\r\n<a>\xd0\xb4\xd0\xb0</a>\r\n'
    assert convert_text(raw, DIGEST).body == '<?xml version="1.0"?>\n<a>да</a>\n'
    assert convert_text(b'{"a": 1}\r\n', DIGEST).body == '{"a": 1}\n'


@pytest.mark.parametrize("raw", [
    b"<!DOCTYPE html><html><body>page</body></html>",
    b"<!-- lead -->\n<html lang=\"en\"><body>page</body></html>",
    b'<?xml version="1.0"?>\n<!DOCTYPE html>\n<html xmlns="http://www.w3.org/1999/xhtml"><body>x</body></html>',
    b'<?xml version="1.0"?>\n<!-- c -->\n<html><body>x</body></html>',
    b"\xef\xbb\xbf<?XML version='1.0'?><HTML><BODY>x</BODY></HTML>",
    b"<!--><html><body>x</body></html>",
    b"<!---><html><body>x</body></html>",
    b"<? bogus comment ><html><body>x</body></html>",
])
def test_an_html_or_xhtml_document_is_still_refused(raw):
    with pytest.raises(TextConversionError) as refused:
        convert_text(raw, DIGEST)
    assert refused.value.args[0] == "unsupported_format"
