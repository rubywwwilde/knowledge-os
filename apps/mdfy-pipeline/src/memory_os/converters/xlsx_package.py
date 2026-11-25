"""A streaming reader for the large parts of an XLSX package, and the translation of PPTX's refusals.

`Package` (imported from the PPTX converter) checks the central directory and reads the small parts. The parts
that can be large (worksheets, shared strings, styles, comments) are fed to an expat parser in chunks of 64 KiB
and never held whole. Every chunk is checked as PPTX checks a whole part.
"""

import re
import zipfile
import zlib
from xml.parsers import expat

from .pptx_package import MAX_RATIO, RATIO_FLOOR, Package, PptxError

CHUNK = 64 * 1024
MAX_DEPTH = 64
MAX_SHEET_PART = 256 * 1024 * 1024
MAX_OTHER_PART = 64 * 1024 * 1024
MAX_STREAMED = 1024 * 1024 * 1024
MAX_ELEMENTS = 30_000_000
OVERLAP = 8

_ENCODING = re.compile(rb"^<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']*)[\"']")
_TRANSLATION = {"pptx_malformed": "xlsx_malformed", "pptx_limit": "xlsx_limit", "pptx_encrypted": "xlsx_encrypted",
                "pptx_not_presentation": "xlsx_not_workbook"}


class XlsxError(Exception):
    """An anticipated refusal: args[0] is the stable reason."""

    def __init__(self, reason: str, *, check: str | None = None, limit: str | None = None):
        super().__init__(reason)
        self.check = check
        self.limit = limit


def malformed(check: str) -> XlsxError:
    return XlsxError("xlsx_malformed", check=check)


def over_limit(limit: str) -> XlsxError:
    return XlsxError("xlsx_limit", limit=limit)


def translate(error: PptxError) -> XlsxError:
    """Keep the `check` or `limit` of a PPTX refusal; any other PPTX reason is a defect."""
    reason = _TRANSLATION.get(error.args[0])
    if reason is None:
        raise error
    return XlsxError(reason, check=error.check, limit=error.limit)


class Budget:
    """The elements of all the streamed parts of one workbook, each counted once at its start tag (SPEC-019)."""

    __slots__ = ("used", "limit")

    def __init__(self, limit: int | None = None):
        self.used = 0
        self.limit = MAX_ELEMENTS if limit is None else limit


def check_streamed(package: Package, names: list[tuple[str, int]]) -> int:
    """Apply the declared-size and ratio limits to the parts that will be streamed, before any is read.

    `names` pairs a member name with the number of passes over it. Returns the declared bytes of one pass.
    """
    total = streamed = 0
    for name, passes in names:
        info = package.info(name)
        limit = MAX_SHEET_PART if passes > 1 else MAX_OTHER_PART
        if info.file_size > limit:
            raise over_limit("declared_size")
        if info.file_size > RATIO_FLOOR and info.file_size > MAX_RATIO * max(info.compress_size, 1):
            raise over_limit("ratio")
        total += info.file_size
        streamed += info.file_size * passes
    if streamed > MAX_STREAMED:
        raise over_limit("stream_bytes")
    return total


class Stream:
    """One streamed part: handlers receive (name, attributes) for each start, name for each end and text.

    Names are `namespace local` (or `local` without a namespace). A handler that raises stops the parse with that
    exception.
    """

    def __init__(self, package: Package, name: str, start, end, text=None, *, tracks_depth: bool = False,
                 budget: Budget | None = None):
        self.package = package
        self.budget = budget  # charged here unless the handlers charge it themselves (`tracks_depth`)
        self.name = name
        self.start = start
        self.end = end
        self.text = text
        self.tracks_depth = tracks_depth  # the handlers count the depth and refuse it themselves, saving a call

    def run(self) -> None:
        info = self.package.info(self.name)
        parser = expat.ParserCreate(namespace_separator=" ")
        parser.buffer_text = True
        parser.ordered_attributes = False
        depth = 0
        start, end, text = self.start, self.end, self.text
        budget = self.budget

        def on_start(name, attributes):
            nonlocal depth
            depth += 1
            if depth > MAX_DEPTH:
                raise over_limit("depth")
            if budget is not None:
                budget.used += 1
                if budget.used > budget.limit:
                    raise over_limit("elements")
            start(name, attributes)

        def on_end(name):
            nonlocal depth
            depth -= 1
            end(name)

        def on_doctype(*_):
            raise malformed("doctype")

        parser.StartElementHandler = start if self.tracks_depth else on_start
        parser.EndElementHandler = end if self.tracks_depth else on_end
        parser.StartDoctypeDeclHandler = on_doctype
        if text is not None:
            parser.CharacterDataHandler = text
        archive = self.package._zip
        read = 0
        tail = b""
        first = True
        try:
            with archive.open(info) as member:
                while True:
                    chunk = member.read(min(CHUNK, info.file_size + 1 - read))
                    if not chunk:
                        break
                    read += len(chunk)
                    if read > info.file_size:
                        raise malformed("zip")
                    if first:
                        if chunk.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
                            raise malformed("encoding")
                        head = chunk[3:] if chunk.startswith(b"\xef\xbb\xbf") else chunk
                        declared = _ENCODING.match(head[:512])
                        if declared and declared.group(1).decode("ascii", "replace").lower() not in {"utf-8", "utf8"}:
                            raise malformed("encoding")
                        first = False
                    if b"\x00" in chunk:
                        raise malformed("encoding")
                    if b"<!DOCTYPE" in tail + chunk[:OVERLAP + 8]:
                        raise malformed("doctype")
                    if b"<!DOCTYPE" in chunk:
                        raise malformed("doctype")
                    tail = chunk[-OVERLAP - 8:]
                    try:
                        parser.Parse(chunk, False)
                    except expat.ExpatError:
                        raise malformed("xml") from None
                if read != info.file_size:
                    raise malformed("zip")
            try:
                parser.Parse(b"", True)
            except expat.ExpatError:
                raise malformed("xml") from None
        except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error, RuntimeError, ValueError, OSError):
            raise malformed("zip") from None
        except RecursionError:
            raise malformed("xml") from None
