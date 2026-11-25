"""Recognize literal UTF-8 text and separate its local-only opening metadata."""

import json
import re
from dataclasses import dataclass

from ..notes import MAX_MARKDOWN_BYTES, render_note
from .text_decoding import NOT_TEXT, DecodeRefusal, SettingInvalid, decode_text, weighing_facts


READER = "utf8"
_BINARY_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8", b"GIF87a", b"GIF89a",
                      b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\x1f\x8b", b"\x7fELF")
_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")
_STRUCTURED = re.compile(
    r"(?:<!doctype[ \t\r\n]+html|<(?:html|head|body))(?=[ \t\r\n/>]|$)"
    r"|<\?xml(?=[ \t\r\n?]|$)",
    re.IGNORECASE | re.ASCII,
)
_MAPPING = re.compile(r"""(?:[^\W\d][\w .-]*:(?=\s|$)|"(?:[^"\\]|\\.)*":|'(?:[^']|'')*':)""")
_DIRECTIVE = re.compile(r"%(?:YAML|TAG)(?=[ \t]|$)")
_DELIMITERS = {"---", "..."}
_JSON_TOKEN = re.compile(r'[ \t\r\n]*(?:"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"'
                         r'|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?'
                         r'|true|false|null|[{}\[\]:,])')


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


def _nested_json(value: str) -> bool:
    """Recognize JSON with nesting beyond the standard decoder's recursion limit."""
    position = 0
    expected = ["end", "value"]
    while expected:
        state = expected.pop()
        if state == "end":
            return not value[position:].strip(" \t\r\n")
        match = _JSON_TOKEN.match(value, position)
        if match is None:
            return False
        token = match[0].lstrip(" \t\r\n")
        position = match.end()
        if state in {"value", "array_first"}:
            if state == "array_first":
                if token == "]":
                    continue
                expected.append("array_rest")
            if token == "{":
                expected.append("object_first")
            elif token == "[":
                expected.append("array_first")
            elif token in {"]", "}", ":", ","}:
                return False
        elif state in {"object_first", "object_key"}:
            if token == "}" and state == "object_first":
                continue
            if not token.startswith('"'):
                return False
            expected.extend(("object_rest", "value", ":"))
        elif state in {"array_rest", "object_rest"}:
            if token == ",":
                expected.extend(("array_rest", "value") if state == "array_rest" else ("object_key",))
            elif token != ("]" if state == "array_rest" else "}"):
                return False
        elif token != state:
            return False
    return False


def _invalid_constant(_):
    raise ValueError("invalid JSON constant")


def _structured(text: str) -> bool:
    # JSON is checked against the actual source. Leading HTML comments apply
    # only to the HTML/XML document signature check.
    if text.lstrip(" \t\r\n").startswith(("{", "[")):
        try:
            json.loads(text, parse_int=lambda _: None, parse_float=lambda _: None,
                       parse_constant=_invalid_constant)
        except ValueError:
            pass
        except RecursionError:
            if _nested_json(text):
                return True
        else:
            return True

    start = 0
    while True:
        while start < len(text) and text[start].isspace():
            start += 1
        if not text.startswith("<!--", start):
            return bool(_STRUCTURED.match(text, start))
        end = text.find("-->", start + 4)
        if end == -1:
            return False
        start = end + 3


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
    if _CONTROLS.search(text) or _structured(text):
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
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise TextConversionError("markdown_limit")
    boundary = _frontmatter_end(body)
    eligible_start_byte = len(body[:boundary].encode("utf-8"))
    return TextConversion(markdown, body, eligible_start_byte, boundary is None, decoded.encoding, decoded.basis)
