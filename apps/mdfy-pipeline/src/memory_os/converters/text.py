"""Recognize literal UTF-8 text and separate its local-only opening metadata."""

import re
from dataclasses import dataclass

from ..notes import MAX_MARKDOWN_BYTES, render_note
from .calendar_text import calendar_reading
from .text_decoding import NOT_TEXT, DecodeRefusal, SettingInvalid, decode_text, weighing_facts


READER = "utf8"
_BINARY_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8", b"GIF87a", b"GIF89a",
                      b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\x1f\x8b", b"\x7fELF")
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
# Only an HTML document, XHTML included, is refused: it is read only under an `.html` or `.htm` name. JSON and XML are text since the owner's
# word of 2026-12-12 (SPEC-007, amendment of that date): they reach the note like any text and the Harness describes them.
_HTML_DOCUMENT = re.compile(
    r"(?:<!doctype[ \t\r\n]+html|<(?:html|head|body))(?=[ \t\r\n/>]|$)",
    re.IGNORECASE | re.ASCII,
)
_MAPPING = re.compile(r"""(?:[^\W\d][\w .-]*:(?=\s|$)|"(?:[^"\\]|\\.)*":|'(?:[^']|'')*':)""")
_DIRECTIVE = re.compile(r"%(?:YAML|TAG)(?=[ \t]|$)")
_DELIMITERS = {"---", "..."}


class TextConversionError(ValueError):
    """A text conversion refusal with a stable reason code; `check` says why a decoding step refused."""

    def __init__(self, reason: str, check: str | None = None):
        super().__init__(reason)
        self.check = check


@dataclass(frozen=True)
class TextConversion:
    markdown: str
    body: str
    eligible_start_byte: int
    frontmatter_unclosed: bool
    encoding: str = "utf-8"
    basis: str = "valid_utf8"


def _html_document(text: str) -> bool:
    # Leading comments, an XML declaration and processing instructions are skipped before the HTML signature check,
    # so an XHTML page is refused like an HTML one while any other XML document stays text. As an HTML parser does,
    # `<!-->` is an empty comment and `<?...>` ends at its first `>`; an unterminated one hides the rest, so no root.
    start = 0
    while True:
        while start < len(text) and text[start].isspace():
            start += 1
        if text.startswith("<!--", start):
            end, closing = text.find("-->", start + 2), 3
        elif text.startswith("<?", start):
            end, closing = text.find(">", start + 2), 1
        else:
            return bool(_HTML_DOCUMENT.match(text, start))
        if end == -1:
            return False
        start = end + closing


def _decode(raw: bytes, event=None):
    """The shared decoding of SPEC-023 with this route's reasons; `event` reports the weighing."""
    if raw.startswith(_BINARY_SIGNATURES, 3 if raw.startswith(b"\xef\xbb\xbf") else 0):
        raise TextConversionError("unsupported_format")
    try:
        decoded = decode_text(raw)
    except DecodeRefusal as error:
        if event is not None and error.weighed is not None:
            event(9, "ENCODING_WEIGHED", **weighing_facts(error.weighed))
        if error.args[0] == NOT_TEXT:
            raise TextConversionError("unsupported_format", error.check) from error
        raise TextConversionError("invalid_text_encoding", error.check) from error
    except SettingInvalid as error:
        raise TextConversionError("text_setting_invalid") from error
    if event is not None and decoded.weighed is not None:
        event(9, "ENCODING_WEIGHED", **weighing_facts(decoded.weighed, decoded))
    return decoded


def _normalize(raw: bytes, event=None):
    decoded = _decode(raw, event)
    text = decoded.text
    if _CONTROLS.search(text) or _html_document(text):
        raise TextConversionError("unsupported_format")
    if not text.strip():
        raise TextConversionError("empty_source")
    return text.replace("\r\n", "\n").replace("\r", "\n"), decoded


def normalize_text(raw: bytes, event=None) -> str:
    return _normalize(raw, event)[0]


def _frontmatter_end(body: str) -> int | None:
    """Return the eligible character start, or None for an unclosed candidate."""
    if not body.startswith("---\n"):
        return None if body == "---" else 0
    position = 4

    def lines():
        cursor = position
        while cursor < len(body):
            end = body.find("\n", cursor)
            end = len(body) if end == -1 else end + 1
            yield body[cursor:end].removesuffix("\n"), end
            cursor = end

    remainder = lines()
    for line, end in remainder:
        candidate = line.lstrip()
        if not candidate or candidate.startswith("#"):
            continue
        if line in _DELIMITERS:
            return end
        if _DIRECTIVE.match(candidate):
            # The directive preamble owns its following YAML start marker.
            for line, _ in remainder:
                part = line.lstrip()
                if line == "---":
                    break
                if part and not part.startswith("#") and not _DIRECTIVE.match(part):
                    return None
            else:
                return None
        elif not (_MAPPING.match(candidate) or candidate.startswith(("{", "["))):
            return 0
        break
    else:
        return None
    return next((end for line, end in remainder if line in _DELIMITERS), None)


def convert_text(raw: bytes, sha256: str, event=None) -> TextConversion:
    """Build the complete local note using the already verified source bytes."""
    body, decoded = _normalize(raw, event)
    extra = None
    if decoded.encoding not in ("utf-8", "utf-8-bom"):
        extra = {"source_encoding": decoded.encoding, "source_encoding_basis": decoded.basis}
    markdown = render_note(body, sha256, len(raw), READER, kind="text", extra=extra)
    remaining = MAX_MARKDOWN_BYTES - len(markdown.encode("utf-8"))
    if remaining < 0:
        raise TextConversionError("markdown_limit")
    supplement = calendar_reading(body, remaining, event)
    body += supplement
    markdown += supplement
    boundary = _frontmatter_end(body)
    eligible_start_byte = len(body[:boundary].encode("utf-8"))
    return TextConversion(markdown, body, eligible_start_byte, boundary is None, decoded.encoding, decoded.basis)
