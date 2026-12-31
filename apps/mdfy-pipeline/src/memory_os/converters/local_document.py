"""Read local HTML and EPUB over a bounded, resource-free Pandoc boundary (SPEC-053)."""

import base64
import binascii
import hashlib
from html import escape
from html.parser import HTMLParser
import io
import os
import posixpath
import re
import selectors
import stat
import subprocess
from dataclasses import dataclass
from time import monotonic
from urllib.parse import unquote, unquote_to_bytes
from uuid import uuid4
from xml.etree import ElementTree
import zipfile
import zlib

from .. import visual_input as visual
from ..language import language_hint
from ..not_run import note_not_run
from ..notes import MAX_MARKDOWN_BYTES, render_note
from ..page_gate import OUTAGE
from ..reader import SourceError, _confirm_source, _identity, _regular_file, check_source_identity
from .docx import shown_media_type
from .docx_archive import DocxRefusal
from .docx_render import PICTURE_PREFIX, Node, Rendered, Renderer, assemble, hint_text, parse_html


KINDS = frozenset({"html", "epub"})
READER = "pandoc_local_document"
SETTING = "MEMORY_OS_LOCAL_DOCUMENT_PANDOC"
MEDIA_TYPES = {"html": "text/html", "epub": "application/epub+zip"}
TABLE_PROFILE_KEY = "table_profile"
TABLE_PROFILE = "merged_cells_v1"
CELL_ROLE_ATTRIBUTE = "data-mdfy-cell"
MAX_SOURCE = 32 * 1024 * 1024
MAX_PACKAGE = 96 * 1024 * 1024
MAX_MEMBERS = 2048
MAX_MEMBER = 24 * 1024 * 1024
MAX_PACKAGE_XML = 1024 * 1024
MAX_HTML = 12 * 1024 * 1024
MAX_ELEMENTS = 100_000
MAX_DEPTH = 96
MAX_PICTURES = 2048
MAX_RASTER = 12 * 1024 * 1024
PANDOC_SECONDS = 30

VOID = frozenset("area base br col embed hr img input link meta param source track wbr".split())
SKIP = frozenset("head script style template noscript iframe object embed svg math".split())
HEAD_ELEMENTS = frozenset("base link meta noframes noscript script style template title".split())
HTML_SPACE = " \t\n\r\f"
HTML_INERT_SCOPES = SKIP | {"title", "noframes"}
HTML_LISTS = frozenset({"ul", "ol", "menu"})
HTML_TABLE_SECTIONS = frozenset({"thead", "tbody", "tfoot"})
HTML_CELLS = frozenset({"td", "th"})
HTML_ROW_TAGS = HTML_CELLS | {"tr"}
HTML_TABLE_TAGS = HTML_ROW_TAGS | HTML_TABLE_SECTIONS
HTML_CLOSES_PARAGRAPH = frozenset(
    "address article aside blockquote details dialog div dl dt dd fieldset figcaption figure footer form "
    "h1 h2 h3 h4 h5 h6 header hgroup hr li main menu nav ol p pre search section table td th tr ul".split()
)
HTML_PARAGRAPH_SCOPE = frozenset({"applet", "button", "table", "td", "th", "marquee", "object"})
SAFE = frozenset(
    "p h1 h2 h3 h4 h5 h6 ul ol li table caption colgroup col thead tbody tfoot tr th td "
    "figure figcaption blockquote a strong b em i u s del ins sub sup span code pre br hr "
    "div main article section header footer aside nav details summary".split()
)
WRAPPERS = frozenset("div main article section header footer aside nav details summary".split())
DATA_IMAGE = re.compile(r"data:(image/[a-zA-Z0-9.+-]+)(;base64)?,(.*)", re.I | re.S)
CHARSET = re.compile(rb"<meta\b[^>]*?charset\s*=\s*[\"']?\s*([a-zA-Z0-9_-]+)", re.I)
LEGACY_CHARSETS = {"windows-1251": "cp1251", "windows-1252": "cp1252", "iso-8859-1": "cp1252"}
VISUALLY_HIDDEN = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\s*(?:!important\s*)?(?:;|$)", re.I)
PANDOC_GENERATOR = re.compile(r"""<meta\s+name=["']generator["']\s+content=["']pandoc["']\s*/?>""", re.I)
CONTAINER = "{urn:oasis:names:tc:opendocument:xmlns:container}"
OPF = "{http://www.idpf.org/2007/opf}"
DC_TITLE = "{http://purl.org/dc/elements/1.1/}title"
ZIP_ERRORS = (zipfile.BadZipFile, OSError, ValueError, EOFError, RuntimeError, NotImplementedError, zlib.error)

PICTURE_WORDS = {
    "picture_missing": "the embedded picture is missing",
    "picture_external": "the picture refers to a resource outside the file",
    "picture_beside": "the picture is a separate file beside the page and is not read",
    "picture_unsupported": "the embedded picture format is unsupported",
    "picture_limit": "the picture exceeds the reading limits",
    "picture_malformed": "the embedded picture is damaged",
    "model_not_configured": "no picture model is configured",
    "source_not_authorized": "the source is not approved for the picture model",
    "model_abstained": "the model found no readable content",
    "model_refused": "the model refused the picture",
    "model_budget": "the picture reading budget was reached",
}


class LocalDocumentError(Exception):
    """An anticipated failure with a stable reason and its boundary."""

    def __init__(self, reason: str, stage: str):
        super().__init__(reason)
        self.stage = stage


@dataclass(frozen=True)
class Picture:
    data: bytes = b""
    media_type: str | None = None
    reason: str | None = None


@dataclass(frozen=True)
class Document:
    rendered: Rendered
    pictures: dict[str, Picture]
    identity: tuple[int, int, int, int, int]
    table_profile: str | None


@dataclass(frozen=True)
class Conversion:
    markdown: str
    body: str
    spans: list[dict]
    outcomes: list[dict]
    readings: int


def _package_path(base: str, reference: str) -> str | None:
    """Resolve a relative package IRI without consulting the host or URL handlers."""
    raw = reference.split("#", 1)[0].split("?", 1)[0]
    try:
        target = unquote(raw, errors="strict")
    except UnicodeError:
        return None
    if not target or target.startswith("/") or "\\" in target or ":" in target or any(ord(c) < 32 for c in target):
        return None
    name = posixpath.normpath(posixpath.join(base, target))
    return name if name != ".." and not name.startswith("../") else None


class _NoDTD(ElementTree.TreeBuilder):
    def doctype(self, name, public, system):
        raise LocalDocumentError("epub_unsafe_archive", "archive")


def _archive_index(archive: zipfile.ZipFile, trace) -> dict[str, zipfile.ZipInfo]:
    infos = archive.infolist()
    total = sum(info.file_size for info in infos)
    trace(8, "ARCHIVE_CHECKED", entries=len(infos), uncompressed_bytes=total)
    if len(infos) > MAX_MEMBERS or total > MAX_PACKAGE or any(info.file_size > MAX_MEMBER for info in infos):
        raise LocalDocumentError("epub_archive_limit", "archive")
    seen = {}
    for info in infos:
        name = info.orig_filename.rstrip("/")
        mode = stat.S_IFMT(info.external_attr >> 16)
        if (not name or len(name) > 1024 or "\\" in name or ":" in name or
                any(ord(c) < 32 for c in name) or any(part in {"", ".", ".."} for part in name.split("/")) or
                name in seen or mode not in {0, stat.S_IFREG, stat.S_IFDIR} or
                bool(info.flag_bits & 1) or info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}):
            raise LocalDocumentError("epub_unsafe_archive", "archive")
        seen[name] = info
    return {name: info for name, info in seen.items() if not info.is_dir() and
            stat.S_IFMT(info.external_attr >> 16) != stat.S_IFDIR}


def _read_member(archive, info):
    # Limit the real read as well as the declared total. ZIP CRC and header checks run on this read.
    with archive.open(info) as member:
        data = member.read(info.file_size + 1)
    if len(data) != info.file_size:
        raise LocalDocumentError("epub_malformed", "archive")
    return data


def _package_xml(archive, index, name):
    info = index.get(name)
    if info is None:
        raise LocalDocumentError("epub_malformed", "archive")
    if info.file_size > MAX_PACKAGE_XML:
        raise LocalDocumentError("epub_archive_limit", "archive")
    parser = ElementTree.XMLParser(target=_NoDTD())
    return ElementTree.fromstring(_read_member(archive, info), parser=parser)


def _data_picture(source: str) -> Picture:
    match = DATA_IMAGE.fullmatch(source)
    if not match:
        return Picture(reason="picture_unsupported")
    media_type, encoding, payload = match.groups()
    if media_type.lower() == "image/svg+xml":
        return Picture(reason="picture_unsupported")
    if len(payload) > MAX_RASTER * 4:
        return Picture(reason="picture_limit")
    try:
        raw = unquote_to_bytes(payload)
        data = base64.b64decode(raw.translate(None, b" \t\r\n\f\v"), validate=True) if encoding else raw
    except (binascii.Error, ValueError):
        return Picture(reason="picture_malformed")
    if len(data) > MAX_RASTER:
        return Picture(reason="picture_limit")
    return _raster(data, media_type.lower())


def _raster(data: bytes, media_type: str | None) -> Picture:
    malformed = not data or media_type == "image/png" and not data.startswith(visual.PNG_SIGNATURE)
    return Picture(data, media_type, "picture_malformed" if malformed else None)


def _html_picture(source: str) -> Picture:
    source = source.strip()
    if source.lower().startswith("data:"):
        return _data_picture(source)
    if not source:
        return Picture(reason="picture_missing")
    if not source.startswith("/") and ":" not in source:
        # A relative path names a separate file beside the page; nothing is opened to see whether it exists (SPEC-110).
        return Picture(reason="picture_beside")
    return Picture(reason="picture_external")


class _Sanitizer(HTMLParser):
    """Replace picture references with private slots and emit only inert document markup."""

    def __init__(self, pictures, resolve, *, epub=False, generated_title="", project_spans=False,
                 omit_aria_hidden=False):
        super().__init__(convert_charrefs=True)
        self.pictures = pictures
        self.resolve = resolve
        self.epub = epub
        self.generated_title = generated_title
        self.project_spans = project_spans
        self.html_head_rules = project_spans and not epub
        self.omit_aria_hidden = omit_aria_hidden
        self.titlepage_depth = 0
        self.heading_start: int | None = None
        self.parts: list[str] = []
        self.suppressed: list[str] = []
        self.open_table_tags: list[list[str]] = []
        self.elements = 0

    def handle_decl(self, decl):
        if self.epub and decl.lower().strip() != "doctype html":
            raise LocalDocumentError("epub_unsafe_archive", "archive")

    def _close_implied(self, tags, barriers):
        """Close optional tags within the innermost applicable suppression scope."""
        end = len(self.suppressed)
        for index in range(end - 1, -1, -1):
            ancestor = self.suppressed[index]
            if ancestor in barriers or ancestor in HTML_INERT_SCOPES:
                break
            if ancestor in tags:
                end = index
        del self.suppressed[end:]

    def _close_optional(self, tag, *, ending=False):
        if tag in HTML_CLOSES_PARAGRAPH or ending and tag in {"body", "html"}:
            self._close_implied({"p"}, HTML_PARAGRAPH_SCOPE)
        if tag == "li" or ending and tag in HTML_LISTS:
            self._close_implied({"li"}, HTML_LISTS | HTML_CELLS | {"table"})
        elif tag in HTML_CELLS and not ending:
            self._close_implied(HTML_CELLS, HTML_TABLE_SECTIONS | {"tr", "table"})
        elif tag == "tr":
            self._close_implied(HTML_ROW_TAGS, HTML_TABLE_SECTIONS | {"table"})
        elif tag in HTML_TABLE_SECTIONS or ending and tag == "table":
            self._close_implied(HTML_TABLE_TAGS, {"table"})

    def _close_emitted_tags(self, tags):
        if self.open_table_tags:
            opened = self.open_table_tags[-1]
            while opened and opened[-1] in tags:
                self.parts.append(f"</{opened.pop()}>")

    def _before_table_start(self, tag):
        # Pandoc needs explicit end tags for optional cells and rows even after hidden content is removed.
        if tag in HTML_CELLS:
            self._close_emitted_tags(HTML_CELLS)
        elif tag == "tr":
            self._close_emitted_tags(HTML_ROW_TAGS)
        elif tag in HTML_TABLE_SECTIONS:
            self._close_emitted_tags(HTML_TABLE_TAGS)

    def _after_table_start(self, tag):
        if tag == "table":
            self.open_table_tags.append([])
        elif tag in HTML_TABLE_TAGS and self.open_table_tags:
            self.open_table_tags[-1].append(tag)

    def _end_table_scope(self, tag):
        if not self.open_table_tags:
            return False
        if tag == "table":
            self._close_emitted_tags(HTML_TABLE_TAGS)
            self.open_table_tags.pop()
            return False  # the actual </table> still needs emitting
        if tag in HTML_TABLE_TAGS:
            if tag in self.open_table_tags[-1]:
                tags = HTML_CELLS if tag in HTML_CELLS else HTML_ROW_TAGS if tag == "tr" else HTML_TABLE_TAGS
                self._close_emitted_tags(tags)
            return True
        return False

    def handle_starttag(self, tag, raw_attrs):
        self._start(tag, raw_attrs, tag in VOID)

    def handle_startendtag(self, tag, raw_attrs):
        self._start(tag, raw_attrs, True)

    def _start(self, tag, raw_attrs, closed):
        self.elements += 1
        if self.elements > MAX_ELEMENTS or len(self.suppressed) > MAX_DEPTH:
            raise LocalDocumentError("local_document_limit", "sanitize")
        if self.html_head_rules and self.suppressed:
            if self.suppressed[-1] == "title":
                return
            if self.suppressed == ["head"]:
                if tag in {"html", "head", "basefont", "bgsound"}:
                    return
                if tag not in HEAD_ELEMENTS:
                    self.suppressed.clear()
            if self.suppressed:
                self._close_optional(tag)
        if self.suppressed:
            if not closed:
                self.suppressed.append(tag)
            return
        if self.html_head_rules:
            self._before_table_start(tag)
        attrs = dict(raw_attrs)
        if (tag in SKIP or self.html_head_rules and tag == "title" or
                self.omit_aria_hidden and (attrs.get("aria-hidden") or "").lower() == "true" or
                "hidden" in attrs or VISUALLY_HIDDEN.search(attrs.get("style") or "")):
            if not closed:
                self.suppressed.append(tag)
            return
        if tag == "img":
            if len(self.pictures) >= MAX_PICTURES:
                raise LocalDocumentError("local_document_limit", "sanitize")
            key = f"picture-slot-{len(self.pictures) + 1}.png"
            self.pictures[key] = self.resolve((attrs.get("src") or "").strip())
            alt = escape((attrs.get("alt") or "")[:500], quote=True)
            self.parts.append(f'<img src="{key}" alt="{alt}">')
        elif tag in SAFE:
            if self.generated_title and not closed:
                if tag == "section" and (self.titlepage_depth or attrs.get("epub:type") == "titlepage"):
                    self.titlepage_depth += 1
                elif tag == "h1" and self.titlepage_depth and "title" in (attrs.get("class") or "").split():
                    self.heading_start = len(self.parts)
            attributes = ""
            if tag in {"td", "th"}:
                attributes = "".join(f' {key}="{attrs[key]}"' for key in ("colspan", "rowspan")
                                     if re.fullmatch(r"[0-9]{1,4}", attrs.get(key) or ""))
                if self.project_spans:
                    attributes += f' {CELL_ROLE_ATTRIBUTE}="{tag}"'
            output_tag = "div" if tag in WRAPPERS else tag
            self.parts.append(f"<{output_tag}{attributes}>")
            if closed and tag not in VOID:
                self.parts.append(f"</{output_tag}>")
            elif self.html_head_rules:
                self._after_table_start(tag)

    def handle_endtag(self, tag):
        if self.suppressed:
            if self.html_head_rules:
                if self.suppressed[-1] == "title" and tag != "title":
                    return
                if tag == "head" and self.suppressed != ["head"]:
                    return
            for index in range(len(self.suppressed) - 1, -1, -1):
                ancestor = self.suppressed[index]
                if ancestor == tag:
                    del self.suppressed[index:]
                    return
                if self.html_head_rules and ancestor in HTML_INERT_SCOPES:
                    return
            if not self.html_head_rules:
                return
            self._close_optional(tag, ending=True)
            if self.suppressed:
                return
        if self.html_head_rules and self._end_table_scope(tag):
            return
        if tag in SAFE and tag not in VOID:
            output_tag = "div" if tag in WRAPPERS else tag
            self.parts.append(f"</{output_tag}>")
            if tag == "h1" and self.heading_start is not None:
                generated_text = escape(self.generated_title, quote=False)
                if "".join(self.parts[self.heading_start + 1:-1]).strip() == generated_text:
                    del self.parts[self.heading_start:]
                self.heading_start = None
            elif tag == "section" and self.titlepage_depth:
                self.titlepage_depth -= 1

    def handle_data(self, data):
        if self.html_head_rules and self.suppressed == ["head"] and data.strip(HTML_SPACE):
            self.suppressed.clear()
        if not self.suppressed:
            self.parts.append(escape(data, quote=False))

    def output(self, content):
        self.feed(content)
        self.close()
        return "".join(self.parts).encode("utf-8")


def _markup_encoding(data, kind):
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        encoding = "utf-16"
    else:
        encoding = "utf-8-sig"
        if kind == "html" and (declared := CHARSET.search(data[:1024])):
            encoding = LEGACY_CHARSETS.get(declared[1].decode("ascii").lower(), encoding)
    return encoding


def _decode_markup(data, kind):
    try:
        return data.decode(_markup_encoding(data, kind)).replace("\x00", "\ufffd")
    except UnicodeError as error:
        raise LocalDocumentError(f"{kind}_malformed", "sanitize") from error


def html_fallback_resources(content, image_keys, caption_keys):
    """Read requested embedded images and figure captions from the original saved HTML."""
    slots, images, captions = {}, {}, {}

    def resolve(source):
        key = hashlib.sha256(source.encode()).hexdigest()
        if key in image_keys and key not in images:
            images[key] = _html_picture(source)
        return key

    sanitized = _Sanitizer(slots, resolve, project_spans=True, omit_aria_hidden=True).output(
        _decode_markup(content, "html"))

    def figure_content(node, *, root=False):
        for child in node.children:
            if isinstance(child, str) or child.tag == "figure":
                continue
            if child.tag == "img" or root and child.tag == "figcaption":
                yield child
            else:
                yield from figure_content(child)

    def text_content(node):
        for child in node.children:
            if isinstance(child, str):
                yield child
            elif child.tag == "br":
                yield "\n"
            else:
                yield from text_content(child)

    if caption_keys:
        root = parse_html(sanitized.decode())
        stack = [(root, 0)]
        figures = []
        while stack:
            node, depth = stack.pop()
            if depth > MAX_DEPTH:
                raise LocalDocumentError("local_document_limit", "sanitize")
            if node.tag == "figure":
                figures.append(node)
            stack.extend((child, depth + 1) for child in node.children if isinstance(child, Node))
        for figure in figures:
            items = list(figure_content(figure, root=True))
            pictures = [item for item in items if item.tag == "img"]
            texts = [item for item in items if item.tag == "figcaption"]
            if len(pictures) == len(texts) == 1:
                source_key = slots[pictures[0].attrs["src"]]
                text = " ".join("".join(text_content(texts[0])).split())
                key = (source_key, hashlib.sha256(text.encode()).hexdigest())
                if key in caption_keys:
                    captions[key] = text
    return images, captions


def _epub_markup(content, pictures, trace, *, project_spans, chapter_reader=None):
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            index = _archive_index(archive, trace)
            if "mimetype" not in index or index["mimetype"].file_size != len(MEDIA_TYPES["epub"]) or (
                    _read_member(archive, index["mimetype"]) != MEDIA_TYPES["epub"].encode("ascii")):
                raise LocalDocumentError("epub_malformed", "archive")
            root = _package_xml(archive, index, "META-INF/container.xml")
            rootfile = root.find(f"{CONTAINER}rootfiles/{CONTAINER}rootfile")
            name = _package_path("", rootfile.get("full-path", "")) if rootfile is not None else None
            package = _package_xml(archive, index, name)
            if package.tag != f"{OPF}package":
                raise LocalDocumentError("epub_malformed", "archive")
            base = posixpath.dirname(name)
            title = package.findtext(f"{OPF}metadata/{DC_TITLE}", "").strip()
            manifest = {}
            types = {}
            for item in package.findall(f"{OPF}manifest/{OPF}item"):
                identifier, media = item.get("id"), item.get("media-type", "").lower()
                if not identifier or identifier in manifest:
                    raise LocalDocumentError("epub_malformed", "archive")
                path = _package_path(base, item.get("href", ""))
                manifest[identifier] = path, media
                if path:
                    types[path] = media

            spine = package.findall(f"{OPF}spine/{OPF}itemref")
            if not spine:
                raise LocalDocumentError("epub_malformed", "archive")
            if len(spine) > MAX_MEMBERS:
                raise LocalDocumentError("epub_archive_limit", "archive")
            trace(8, "SPINE_SELECTED", chapters=len(spine))
            chapters = []
            source_bytes = markup_bytes = elements = 0
            image_cache = {}

            for ordinal, entry in enumerate(spine, 1):
                path, media = manifest.get(entry.get("idref"), (None, None))
                if path not in index or media not in {"application/xhtml+xml", "text/html"}:
                    raise LocalDocumentError("epub_malformed", "archive")
                source_bytes += index[path].file_size
                if source_bytes > MAX_HTML:
                    raise LocalDocumentError("local_document_limit", "sanitize")

                def picture(source):
                    if source.lower().startswith("data:"):
                        return _data_picture(source)
                    target = _package_path(posixpath.dirname(path), source)
                    if target is None:
                        return Picture(reason="picture_external" if source else "picture_missing")
                    if target not in index:
                        return Picture(reason="picture_missing")
                    declared = types.get(target)
                    if declared and (not declared.startswith("image/") or declared == "image/svg+xml"):
                        return Picture(reason="picture_unsupported")
                    if index[target].file_size > MAX_RASTER:
                        return Picture(reason="picture_limit")
                    if target not in image_cache:
                        try:
                            data = _read_member(archive, index[target])
                            image_cache[target] = _raster(data, declared)
                        except (*ZIP_ERRORS, LocalDocumentError):
                            image_cache[target] = Picture(reason="picture_malformed")
                    return image_cache[target]

                raw = _read_member(archive, index[path])
                chapter = _decode_markup(raw, "epub")
                generated_title = (title if posixpath.basename(path) == "title_page.xhtml"
                                   and PANDOC_GENERATOR.search(chapter) else "")
                if chapter_reader is None:
                    sanitizer = _Sanitizer(pictures, picture, epub=True, generated_title=generated_title,
                                           project_spans=project_spans)
                    markup = sanitizer.output(chapter)
                    chapters.append(markup)
                    chapter_size, chapter_elements = len(markup), sanitizer.elements
                else:
                    chapter_size, chapter_elements = chapter_reader(
                        ordinal, entry.get("idref"), path, raw, chapter, generated_title, picture)
                markup_bytes += chapter_size
                elements += chapter_elements
                if markup_bytes > MAX_HTML or elements > MAX_ELEMENTS:
                    raise LocalDocumentError("local_document_limit", "sanitize")
            return b"\n".join(chapters)
    except (*ZIP_ERRORS, ElementTree.ParseError) as error:
        raise LocalDocumentError("epub_malformed", "archive") from error


def _pandoc(executable: str, source: bytes) -> str:
    """Pump bounded stdin and stdout concurrently. Discard diagnostic text from the file."""
    args = [executable, "--sandbox", "--from=html", "--to=html", "--wrap=none"]
    try:
        child = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 env={"PATH": os.defpath, "LANG": "C.UTF-8"}, cwd="/")
    except (OSError, ValueError) as error:
        raise LocalDocumentError("pandoc_unavailable", "converter") from error
    with child, selectors.DefaultSelector() as selector:
        deadline = monotonic() + PANDOC_SECONDS
        pending = memoryview(source)
        output = bytearray()
        for stream, event in ((child.stdin, selectors.EVENT_WRITE), (child.stdout, selectors.EVENT_READ)):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, event)
        try:
            while selector.get_map():
                remaining = deadline - monotonic()
                if remaining <= 0 or not (ready := selector.select(remaining)):
                    raise LocalDocumentError("pandoc_timeout", "converter")
                for key, mode in ready:
                    stream = key.fileobj
                    if mode == selectors.EVENT_READ:
                        chunk = os.read(key.fd, 65_536)
                        if chunk:
                            output.extend(chunk)
                            if len(output) > MAX_HTML:
                                raise LocalDocumentError("local_document_limit", "converter")
                            continue
                    elif pending:
                        try:
                            pending = pending[os.write(key.fd, pending[:65_536]):]
                            if pending:
                                continue
                        except BrokenPipeError:
                            pass
                    selector.unregister(stream)
                    stream.close()
            if child.wait(timeout=max(deadline - monotonic(), 0)) != 0:
                raise LocalDocumentError("pandoc_failed", "converter")
            return output.decode("utf-8")
        except subprocess.TimeoutExpired as error:
            raise LocalDocumentError("pandoc_timeout", "converter") from error
        except (OSError, UnicodeError) as error:
            raise LocalDocumentError("pandoc_failed", "converter") from error
        finally:
            if child.poll() is None:
                child.kill()


def _inline_segments(children):
    """Yield native runs and image nodes in order, carrying inline emphasis across the split."""
    run = []
    for child in children:
        if isinstance(child, str):
            run.append(child)
            continue
        if child.tag == "img":
            if run:
                yield run
                run = []
            yield child
            continue
        for part in _inline_segments(child.children):
            if isinstance(part, Node):
                if run:
                    yield run
                    run = []
                yield part
            else:
                wrapper = Node(child.tag, child.attrs)
                wrapper.children = part
                run.append(wrapper)
        if not child.children:
            run.append(child)
    if run:
        yield run


def _picture_paragraphs(node):
    for part in _inline_segments(node.children):
        paragraph = Node("p", node.attrs)
        paragraph.children = [part] if isinstance(part, Node) else part
        yield paragraph


def _renderer_tree(html, pictures, *, project_spans):
    """Adapt normalized HTML to the shared renderer's block and picture vocabulary."""
    root = parse_html(html)

    def project(node, depth, *, keep_contiguous=False):
        if depth > MAX_DEPTH:
            raise LocalDocumentError("local_document_limit", "render")
        children = []
        for child in node.children:
            if isinstance(child, str):
                children.append(child)
                continue
            projected = project(child, depth + 1,
                                keep_contiguous=keep_contiguous or child.tag in {"ul", "ol", "table"})
            if child.tag in WRAPPERS or child.tag in {"figure", "blockquote"}:
                children.extend(projected.children)
                continue
            if project_spans and child.tag in {"td", "th"}:
                original = child.attrs.pop(CELL_ROLE_ATTRIBUTE, None)
                if original in {"td", "th"}:
                    child.tag = original
            if child.tag == "img":
                source = child.attrs.get("src")
                if source not in pictures:
                    raise LocalDocumentError("pandoc_failed", "converter")
                child.attrs["src"] = PICTURE_PREFIX + source
            if child.tag in {"caption", "figcaption"}:
                child.tag = "p"
                child.attrs["data-picture-caption"] = ""
            if child.tag == "table":
                captions = [item for item in child.children if isinstance(item, Node) and
                            "data-picture-caption" in item.attrs]
                children.extend(captions)
                child.children = [item for item in child.children if item not in captions]
            if child.tag == "p" and not keep_contiguous and "data-picture-caption" not in child.attrs:
                children.extend(_picture_paragraphs(projected))
            else:
                children.append(projected)
        node.children = children
        return node

    return project(root, 0)


def operation(trace, kind, *, reader=READER):
    reader_operation = uuid4().hex

    def event(importance, block, *, function=None, **facts):
        trace(importance, block, reader_operation=reader_operation, route=reader, **facts)

    event(7, "LOCAL_DOCUMENT_STARTED", kind=kind)
    return event


def extract(path, digest, kind, trace, *, table_profile=TABLE_PROFILE):
    project_spans = table_profile == TABLE_PROFILE
    executable = os.environ.get(SETTING)
    if not executable:
        raise LocalDocumentError("pandoc_not_configured", "converter")
    if not os.path.isabs(executable):
        raise LocalDocumentError("pandoc_unavailable", "converter")
    try:
        named = os.stat(path, follow_symlinks=False)
        _regular_file(named)
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            fd = source.fileno()
            initial = os.fstat(fd)
            _regular_file(initial)
            identity = _identity(initial)
            if _identity(named) != identity:
                raise SourceError("source_changed")
            if initial.st_size > MAX_SOURCE:
                raise SourceError("source_limit")
            trace(8, "SOURCE_OPENED", size_bytes=initial.st_size)
            content = source.read(initial.st_size + 1)
            _confirm_source(path, fd, initial)
            if len(content) != initial.st_size or hashlib.sha256(content).hexdigest() != digest:
                raise SourceError("source_changed")
    except FileNotFoundError as error:
        raise SourceError("source_missing") from error
    except OSError as error:
        raise SourceError("source_unreadable") from error
    trace(8, "IDENTITY_VERIFIED", bytes_read=len(content), kind=kind)
    if not content:
        raise LocalDocumentError("empty_source", "sanitize")
    pictures: dict[str, Picture] = {}
    if kind == "epub":
        source = _epub_markup(content, pictures, trace, project_spans=project_spans)
    else:
        sanitizer = _Sanitizer(pictures, _html_picture, project_spans=project_spans)
        source = sanitizer.output(_decode_markup(content, kind))
    if len(source) > MAX_HTML:
        raise LocalDocumentError("local_document_limit", "sanitize")
    trace(8, "PANDOC_STARTED", kind=kind, bytes=len(source), pictures=len(pictures))
    started = monotonic()
    html = _pandoc(executable, source)
    trace(9, "PANDOC_FINISHED", bytes=len(html.encode("utf-8")), duration_ms=int((monotonic() - started) * 1000))
    try:
        rendered = Renderer(project_spans=project_spans).render_tree(
            _renderer_tree(html, pictures, project_spans=project_spans))
    except DocxRefusal as error:
        reason = "markdown_limit" if project_spans and error.reason == "markdown_limit" else "local_document_limit"
        raise LocalDocumentError(reason, "render") from error
    if set(rendered.order) != pictures.keys() or any(count != 1 for count in rendered.placements.values()):
        raise LocalDocumentError("pandoc_failed", "render")
    check_source_identity(path, identity)
    trace(9, "READER_RETURNED", outcome="verified", blocks=len(rendered.blocks), pictures=len(rendered.order))
    return Document(rendered, pictures, identity, table_profile)


def _contexts(rendered):
    """Find the nearest authored paragraph on each side of every placement."""
    before = ""
    previous = {}
    for block in rendered.blocks:
        for number in block.pictures:
            previous[number] = before
        if block.source_tag == "p" and (current := hint_text([block], MAX_MARKDOWN_BYTES).strip()):
            before = current[-1023:]
    after = ""
    around = {}
    for block in reversed(rendered.blocks):
        for number in block.pictures:
            parts = [part for part in (previous[number], after) if part]
            around[number] = "\n\n".join(parts)
        if block.source_tag == "p" and (current := hint_text([block], 1023).strip()):
            after = current
    return around


def read_pictures(document, roles, path, digest, trace, *, normalized_slots=None):
    rendered = document.rendered
    session = visual.open_visual_session(roles, digest)
    language = language_hint(hint_text(rendered.blocks)) or roles.visual_language
    contexts = _contexts(rendered)
    outcomes = []

    for number, key in enumerate(rendered.order, 1):
        picture = document.pictures[key]
        trace(8, "PICTURE_FOUND", picture=number, bytes=len(picture.data), media_type=shown_media_type(picture.media_type),
              placements=rendered.placements[number])
        reason = picture.reason
        if reason is None and roles.allowed_digest is not None and roles.policy is None:
            reason = "source_not_authorized"
        if reason is None:
            refusal = session.admit("picture", number, "mixed")
            if refusal is not None:
                reason = refusal.reason
        if reason is None:
            if normalized_slots is None:
                normalized = visual.normalize_picture(picture.data, picture.media_type, session=session)
            else:
                normalized = normalized_slots[key]
            if isinstance(normalized, visual.PictureRefusal):
                reason = normalized.reason
        if reason is None:
            trace(9, "PICTURE_NORMALIZED", picture=number, width=normalized.width, height=normalized.height,
                  bytes_count=len(normalized.data))
            check_source_identity(path, document.identity)
            reading = visual.read_visual("picture", number, normalized, contexts[number], session, trace,
                                         mode="mixed", language=language, send_native_context=True,
                                         strict_reading=True)
            if isinstance(reading, visual.VisualRefusal):
                if reading.reason == "native_text_repeated":
                    trace(8, "PICTURE_RETRY", picture=number, reason=reading.reason, mode="mixed")
                    check_source_identity(path, document.identity)
                    reading = visual.read_visual("picture", number, normalized, contexts[number], session, trace,
                                                 mode="mixed", language=language, strict_reading=True,
                                                 diagram_retry=True)
                elif reading.reason == "model_abstained":
                    check_source_identity(path, document.identity)
                    reading = visual.read_visual("picture", number, normalized, "", session, trace,
                                                 mode="scan", language=language, strict_reading=True)
            if isinstance(reading, visual.VisualReading):
                outcomes.append({"text": reading.text})
                continue
            reason = reading.reason
        trace(9, "PICTURE_UNREAD", picture=number, reason=reason)
        outcomes.append({"reason": reason})
    session.summarize(trace)
    return outcomes


def note_unread(outcomes):
    """Note every picture slot of a conversion that was left unread, once per slot (SPEC-110); `not_run.NOT_DUE`
    keeps the reasons that were never due out of the count."""
    for result in outcomes:
        if type(result) is dict and result.keys() == {"reason"}:
            note_not_run(result["reason"])


def finish(document, outcomes, kind, digest, trace):
    rendered = document.rendered
    if type(outcomes) is not list or len(outcomes) != len(rendered.order):
        raise LocalDocumentError("local_document_note_invalid", "provenance")
    readings, unread = {}, {}
    for number, result in enumerate(outcomes, 1):
        if type(result) is dict and result.keys() == {"text"} and (
                type(text := result["text"]) is str and 0 < len(text) <= 32_000 and text == text.strip() and "\r" not in text):
            readings[number] = text
        elif type(result) is dict and result.keys() == {"reason"} and (
                type(reason := result["reason"]) is str and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason)):
            unread[number] = PICTURE_WORDS.get(reason, f"the picture could not be read ({reason})")
        else:
            raise LocalDocumentError("local_document_note_invalid", "provenance")
    note_unread(outcomes)
    if not rendered.has_native_text and not readings and not any(result["reason"] in OUTAGE for result in outcomes):
        raise LocalDocumentError("visual_unread" if rendered.order else "empty_source", "render")

    assembled = assemble(rendered.blocks, readings, unread=unread)
    for number, (start, end) in assembled.readings.items():
        trace(9, "PICTURE_PLACED", picture=number, start_byte=start, end_byte=end)
    extra = {"media_type": MEDIA_TYPES[kind]}
    if document.table_profile is not None:
        extra[TABLE_PROFILE_KEY] = document.table_profile
    markdown = render_note(assembled.body, digest, document.identity[2], READER, kind=kind, extra=extra)
    size = len(markdown.encode("utf-8"))
    if size > MAX_MARKDOWN_BYTES:
        raise LocalDocumentError("markdown_limit", "render")
    trace(9, "NOTE_RENDERED", markdown_bytes=size, spans=len(assembled.spans),
          pictures_read=len(readings), pictures_unread=len(unread))
    return Conversion(markdown, assembled.body, assembled.spans, outcomes, len(readings))


