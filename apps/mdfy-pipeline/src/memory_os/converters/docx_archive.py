"""Admit a DOCX package: archive guard, package check, XML guard, census and field edits (SPEC-015)."""

import io
import posixpath
import re
import unicodedata
import xml.parsers.expat as expat
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

MAX_ENTRIES = 2000
MAX_TOTAL_UNCOMPRESSED = 256 * 1024 * 1024
MAX_ENTRY_UNCOMPRESSED = 64 * 1024 * 1024
RATIO_FLOOR = 1024 * 1024
MAX_RATIO = 200
MAX_PART_XML = 16 * 1024 * 1024
MAX_TOTAL_XML = 24 * 1024 * 1024
MAX_DEPTH = 100
MAX_PICTURE_REFERENCES = 10_000

CFB_SIGNATURE = bytes.fromhex("D0CF11E0A1B11AE1")
ZIP_SIGNATURE = b"PK\x03\x04"

REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
REL_STRICT = "http://purl.oclc.org/ooxml/officeDocument/relationships/"
NS_RELATIONSHIPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
NS_PACKAGE_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS_CONTENT_TYPES = "http://schemas.openxmlformats.org/package/2006/content-types"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
STRICT_W_NS = "http://purl.oclc.org/ooxml/wordprocessingml/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
V_NS = "urn:schemas-microsoft-com:vml"
DC_NS = "http://purl.org/dc/elements/1.1/"
DCTERMS_NS = "http://purl.org/dc/terms/"
CHART_URIS = {"http://schemas.openxmlformats.org/drawingml/2006/chart",
              "http://schemas.microsoft.com/office/drawing/2014/chartex"}
DIAGRAM_URI = "http://schemas.openxmlformats.org/drawingml/2006/diagram"

MAIN_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
VARIANT_TYPES = {
    "application/vnd.ms-word.document.macroEnabled.main+xml",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.template.main+xml",
    "application/vnd.ms-word.template.macroEnabledTemplate.main+xml",
}

CENSUS_KEYS = (
    "pictures", "pictures_read", "pictures_unread", "pictures_remote", "pictures_missing",
    "comments_omitted", "tracked_insertions", "tracked_deletions", "header_footer_parts_omitted",
    "hidden_runs", "embedded_objects_omitted", "alt_chunks_omitted", "charts_omitted",
    "diagrams_omitted", "equations_omitted", "numbered_paragraphs", "external_relationships",
    "converter_warnings",
)


class DocxRefusal(Exception):
    """A stable refusal. The class of the underlying error is kept for the trace only."""

    def __init__(self, reason: str, *, stage: str = "inspect", check: str | None = None,
                 error_class: str | None = None):
        super().__init__(reason)
        self.reason = reason
        self.stage = stage
        self.check = check
        self.error_class = error_class or "DocxRefusal"


def _w(name: str) -> str:
    return f"{W_NS} {name}"


W_P, W_PPR, W_PSTYLE, W_NUMPR, W_NUMID, W_ILVL = (_w(n) for n in ("p", "pPr", "pStyle", "numPr", "numId", "ilvl"))
W_R, W_RPR, W_VANISH, W_VAL = _w("r"), _w("rPr"), _w("vanish"), f"{W_NS} val"
W_INS, W_MOVETO, W_DEL, W_MOVEFROM = (_w(n) for n in ("ins", "moveTo", "del", "moveFrom"))
W_OBJECT, W_ALTCHUNK, W_FLDSIMPLE, W_T, W_COMMENT = (_w(n) for n in ("object", "altChunk", "fldSimple", "t", "comment"))
W_STYLE, W_BASEDON, W_STYLEID = _w("style"), _w("basedOn"), f"{W_NS} styleId"
W_NAME, W_OUTLINELVL, W_STYLETYPE = _w("name"), _w("outlineLvl"), f"{W_NS} type"
W_ABSTRACTNUM, W_ABSTRACTNUMID, W_LVL, W_NUMFMT = (_w(n) for n in ("abstractNum", "abstractNumId", "lvl", "numFmt"))
W_NUM, W_LVLOVERRIDE, W_NUMIDATTR = _w("num"), _w("lvlOverride"), f"{W_NS} numId"
W_ILVLATTR = f"{W_NS} ilvl"
A_BLIP, A_GRAPHICDATA = f"{A_NS} blip", f"{A_NS} graphicData"
M_OMATH = f"{M_NS} oMath"
V_IMAGEDATA = f"{V_NS} imagedata"
R_EMBED, R_LINK, R_ID = (f"{NS_RELATIONSHIPS} {n}" for n in ("embed", "link", "id"))
REL_ELEMENT = f"{NS_PACKAGE_RELS} Relationship"
CT_DEFAULT, CT_OVERRIDE = f"{NS_CONTENT_TYPES} Default", f"{NS_CONTENT_TYPES} Override"
DC_TITLE, DCT_CREATED, DCT_MODIFIED = f"{DC_NS} title", f"{DCTERMS_NS} created", f"{DCTERMS_NS} modified"


class _Stop(Exception):
    """Raised inside an expat handler to carry a refusal out of the parser."""

    def __init__(self, refusal: DocxRefusal):
        self.refusal = refusal


@dataclass
class Relationship:
    id: str
    type: str
    target: str
    external: bool


class PartScan:
    """One streaming pass over one XML part: the guard, plus whatever its roles collect."""

    def __init__(self, data: bytes, roles: frozenset[str]):
        self.data = data
        self.roles = roles
        self.depth = 0
        self.max_depth = 0
        self.stack: list[str] = []
        # collected data
        self.relationships: list[Relationship] = []
        self.defaults: dict[str, str] = {}
        self.overrides: dict[str, str] = {}
        self.counts = dict.fromkeys(
            ("insertions", "deletions", "hidden_runs", "objects", "alt_chunks", "charts", "diagrams",
             "equations", "comments", "fields"), 0)
        self.blips: list[tuple[str | None, str | None]] = []
        self.imagedata: list[str | None] = []
        self.paragraphs: list[tuple[str | None, bool, str | None, str | None]] = []
        self.text_found = False
        self.field_edits: list[tuple[int, int]] = []
        self.styles: dict[str, dict] = {}
        self.abstract: dict[str, dict[str, str]] = {}
        self.nums: dict[str, dict] = {}
        self.core: dict[str, str] = {}
        self._flags: list[bool] = []
        self._paras: list[list] = []
        self._omath = 0
        self._in_t = False
        self._style: str | None = None
        self._abstract: str | None = None
        self._num: str | None = None
        self._lvl: str | None = None
        self._override: str | None = None
        self._text: list[str] = []
        self._field_starts: list[tuple[int, int, bool]] = []
        self.root_namespace: str | None = None

    # -- expat handlers ------------------------------------------------------------------------

    def _start(self, name: str, attrs: dict) -> None:
        stack = self.stack
        stack.append(name)
        self.depth = depth = len(stack)
        if depth > self.max_depth:
            if depth > MAX_DEPTH:
                raise _Stop(DocxRefusal("docx_xml_limit", check="depth"))
            self.max_depth = depth
        if depth == 1:
            self.root_namespace = name.partition(" ")[0]
        roles = self.roles
        if "ct" in roles:
            if name == CT_DEFAULT:
                self.defaults[attrs.get("Extension", "").lower()] = attrs.get("ContentType", "")
            elif name == CT_OVERRIDE:
                self.overrides[attrs.get("PartName", "")] = attrs.get("ContentType", "")
        if "rels" in roles and name == REL_ELEMENT:
            self.relationships.append(Relationship(
                attrs.get("Id", ""), attrs.get("Type", ""), attrs.get("Target", ""),
                attrs.get("TargetMode") == "External"))
        if "core" in roles:
            if name in (DC_TITLE, DCT_CREATED, DCT_MODIFIED):
                self._text = []
        if "body" in roles:
            self._body_start(name, attrs, stack)
        if "comments" in roles and name == W_COMMENT:
            self.counts["comments"] += 1
        if "header" in roles and name == W_T:
            self._in_t = True
        if "styles" in roles:
            self._styles_start(name, attrs, stack)
        if "numbering" in roles:
            self._numbering_start(name, attrs, stack)

    def _end(self, name: str) -> None:
        stack = self.stack
        if "body" in self.roles:
            if name == W_R:
                if self._flags.pop():
                    self.counts["hidden_runs"] += 1
            elif name == W_P:
                self.paragraphs.append(tuple(self._paras.pop()))
            elif name == M_OMATH:
                self._omath -= 1
            elif name == W_FLDSIMPLE:
                self._end_field()
        if "header" in self.roles and name == W_T:
            self._in_t = False
        if "core" in self.roles and name in (DC_TITLE, DCT_CREATED, DCT_MODIFIED):
            self.core[name] = "".join(self._text)
        if "styles" in self.roles and name == W_STYLE:
            self._style = None
        if "numbering" in self.roles:
            if name == W_ABSTRACTNUM:
                self._abstract = None
            elif name == W_NUM:
                self._num = None
            elif name == W_LVL:
                self._lvl = None
            elif name == W_LVLOVERRIDE:
                self._override = None
        stack.pop()

    def _chars(self, text: str) -> None:
        if self._in_t and not self.text_found and text.strip("\t\n\r "):
            self.text_found = True
        if "core" in self.roles:
            self._text.append(text)

    def _body_start(self, name: str, attrs: dict, stack: list[str]) -> None:
        counts = self.counts
        if name == W_INS or name == W_MOVETO:
            counts["insertions"] += 1
        elif name == W_DEL or name == W_MOVEFROM:
            counts["deletions"] += 1
        elif name == W_R:
            self._flags.append(False)
        elif name == W_VANISH:
            if len(stack) >= 3 and stack[-2] == W_RPR and stack[-3] == W_R and self._flags:
                if attrs.get(W_VAL) not in ("0", "false", "off"):
                    self._flags[-1] = True
        elif name == W_P:
            self._paras.append([None, False, None, None])
        elif name == W_PSTYLE:
            if len(stack) >= 3 and stack[-2] == W_PPR and stack[-3] == W_P and self._paras:
                self._paras[-1][0] = attrs.get(W_VAL)
        elif name == W_NUMPR:
            if len(stack) >= 3 and stack[-2] == W_PPR and stack[-3] == W_P and self._paras:
                self._paras[-1][1] = True
        elif name == W_NUMID or name == W_ILVL:
            if (len(stack) >= 4 and stack[-2] == W_NUMPR and stack[-3] == W_PPR and stack[-4] == W_P
                    and self._paras):
                self._paras[-1][2 if name == W_NUMID else 3] = attrs.get(W_VAL)
        elif name == W_OBJECT:
            counts["objects"] += 1
        elif name == W_ALTCHUNK:
            counts["alt_chunks"] += 1
        elif name == A_GRAPHICDATA:
            uri = attrs.get("uri")
            if uri in CHART_URIS:
                counts["charts"] += 1
            elif uri == DIAGRAM_URI:
                counts["diagrams"] += 1
        elif name == M_OMATH:
            if self._omath == 0:
                counts["equations"] += 1
            self._omath += 1
        elif name == A_BLIP:
            self.blips.append((attrs.get(R_EMBED), attrs.get(R_LINK)))
        elif name == V_IMAGEDATA:
            self.imagedata.append(attrs.get(R_ID))
        elif name == W_FLDSIMPLE:
            self._start_field()

    # -- simple fields: byte ranges of tags to remove --------------------------------------------

    def _start_field(self) -> None:
        """Note where the field's start tag lies and whether that tag itself ends in `/>`."""
        self.counts["fields"] += 1
        start = self._parser.CurrentByteIndex
        tag_end = _tag_end(self.data, start)
        self._field_starts.append((start, tag_end, self.data[tag_end - 2:tag_end] == b"/>"))

    def _end_field(self) -> None:
        start, tag_end, self_closing = self._field_starts.pop()
        if self_closing:
            # No result to keep: remove the whole element. The judgment is made on the field's own start
            # tag, never on the bytes that follow it (a paragraph's end tag may follow).
            self.field_edits.append((start, tag_end))
            return
        index = self._parser.CurrentByteIndex
        data = self.data
        self.field_edits.append((index, data.index(b">", index) + 1))
        self.field_edits.append((start, tag_end))

    def _styles_start(self, name: str, attrs: dict, stack: list[str]) -> None:
        if name == W_STYLE:
            self._style = attrs.get(W_STYLEID)
            if self._style is not None:
                self.styles.setdefault(self._style, {"based": None, "numpr": None, "name": None,
                                                     "outline": None, "type": attrs.get(W_STYLETYPE)})
        elif self._style is not None:
            entry = self.styles[self._style]
            if name == W_BASEDON and stack[-2] == W_STYLE:
                entry["based"] = attrs.get(W_VAL)
            elif name == W_NAME and stack[-2] == W_STYLE:
                entry["name"] = attrs.get(W_VAL)
            elif name == W_OUTLINELVL and len(stack) >= 3 and stack[-2] == W_PPR and stack[-3] == W_STYLE:
                entry["outline"] = attrs.get(W_VAL)
            elif name == W_NUMPR and len(stack) >= 3 and stack[-2] == W_PPR and stack[-3] == W_STYLE:
                entry["numpr"] = [None, None]
            elif (name in (W_NUMID, W_ILVL) and len(stack) >= 4 and stack[-2] == W_NUMPR
                  and stack[-3] == W_PPR and stack[-4] == W_STYLE and entry["numpr"] is not None):
                entry["numpr"][0 if name == W_NUMID else 1] = attrs.get(W_VAL)

    def _numbering_start(self, name: str, attrs: dict, stack: list[str]) -> None:
        if name == W_ABSTRACTNUM:
            self._abstract = attrs.get(f"{W_NS} abstractNumId")
            self.abstract.setdefault(self._abstract, {})
        elif name == W_NUM:
            self._num = attrs.get(W_NUMIDATTR)
            self.nums.setdefault(self._num, {"abstract": None, "overrides": {}})
        elif name == W_ABSTRACTNUMID and self._num is not None and stack[-2] == W_NUM:
            self.nums[self._num]["abstract"] = attrs.get(W_VAL)
        elif name == W_LVLOVERRIDE and self._num is not None:
            self._override = attrs.get(W_ILVLATTR)
        elif name == W_LVL:
            if self._abstract is not None and stack[-2] == W_ABSTRACTNUM:
                self._lvl = attrs.get(W_ILVLATTR)
            elif self._override is not None and stack[-2] == W_LVLOVERRIDE:
                self._lvl = self._override
        elif name == W_NUMFMT and self._lvl is not None and stack[-2] == W_LVL:
            if self._override is not None and self._num is not None and stack[-3] == W_LVLOVERRIDE:
                self.nums[self._num]["overrides"][self._lvl] = attrs.get(W_VAL)
            elif self._abstract is not None and stack[-3] == W_ABSTRACTNUM:
                self.abstract[self._abstract][self._lvl] = attrs.get(W_VAL)

    # -- driver ------------------------------------------------------------------------------------

    def run(self) -> "PartScan":
        parser = expat.ParserCreate(None, " ")
        self._parser = parser
        parser.StartElementHandler = self._start
        parser.EndElementHandler = self._end
        if "header" in self.roles or "core" in self.roles:
            parser.buffer_text = True
            parser.CharacterDataHandler = self._chars
        parser.StartDoctypeDeclHandler = self._doctype
        try:
            parser.Parse(self.data, True)
        except _Stop as stop:
            raise stop.refusal from None
        except expat.ExpatError as error:
            raise DocxRefusal("docx_malformed", check="xml", error_class=type(error).__name__) from None
        except (ValueError, UnicodeError) as error:
            raise DocxRefusal("docx_malformed", check="xml", error_class=type(error).__name__) from None
        self._parser = None
        return self

    @staticmethod
    def _doctype(*_args) -> None:
        raise _Stop(DocxRefusal("docx_malformed", check="dtd"))


_DECLARATION = re.compile(rb"^(<\?xml[^>]*?encoding\s*=\s*)([\"'])[^\"']*\2", re.DOTALL)


def utf8_part(data: bytes) -> tuple[bytes, bool]:
    """A UTF-16 part (either byte order, with or without a BOM) as UTF-8 with its declaration updated."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")) and not data.startswith(b"\xff\xfe\x00\x00"):
        codec = "utf-16"
    elif data[:2] == b"<\x00" and data[2:4] != b"\x00\x00":
        codec = "utf-16-le"
    elif data[:2] == b"\x00<" and data[2:4] != b"\x00\x00":
        codec = "utf-16-be"
    else:
        return data, False
    try:
        text = data.decode(codec)
    except UnicodeError:
        raise DocxRefusal("docx_malformed", check="xml", error_class="UnicodeDecodeError") from None
    encoded = text.lstrip("\ufeff").encode("utf-8")
    return _DECLARATION.sub(lambda m: m.group(1) + m.group(2) + b"UTF-8" + m.group(2), encoded, count=1), True


def _tag_end(data: bytes, start: int) -> int:
    """The index just after the '>' closing the start tag at `start`, skipping quoted values."""
    quote = None
    index = start
    while True:
        byte = data[index:index + 1]
        if not byte:
            raise DocxRefusal("docx_malformed", check="xml")
        if quote:
            if byte == quote:
                quote = None
        elif byte in (b'"', b"'"):
            quote = byte
        elif byte == b">":
            return index + 1
        index += 1


@dataclass
class Inspected:
    """What the admission found; the zip stays open on the verified in-memory bytes."""

    content: bytes
    zip_file: zipfile.ZipFile
    main: str
    entries: int
    uncompressed_bytes: int
    xml_parts: int
    xml_bytes: int
    max_depth: int
    census: dict[str, int]
    properties: dict[str, str]
    field_edits: dict[str, list[tuple[int, int]]]
    fields: int
    body_parts: tuple[str, ...]
    scans: dict[str, PartScan] = field(default_factory=dict)
    styles: dict[str, dict] = field(default_factory=dict)
    transcoded: dict[str, bytes] = field(default_factory=dict)


def _resolve(base: str, target: str) -> str:
    """Mammoth's rule for a part target: join, drop a leading slash."""
    if target.startswith("/"):
        return target[1:]
    return f"{base}/{target}" if base else target


def _rels_path(part: str) -> str:
    directory, _, base = part.rpartition("/")
    return f"{directory}/_rels/{base}.rels" if directory else f"_rels/{base}.rels"


def _source_dir_of_rels(rels_name: str) -> str:
    directory = rels_name.rsplit("/", 1)[0] if "/" in rels_name else ""
    return directory[: -len("_rels")].rstrip("/") if directory.endswith("_rels") else directory


def _check_compound_file(content: bytes) -> None:
    if "EncryptedPackage".encode("utf-16-le") in content:
        raise DocxRefusal("docx_encrypted")
    if "WordDocument".encode("utf-16-le") in content:
        raise DocxRefusal("docx_legacy_binary")
    raise DocxRefusal("not_docx")


def inspect_docx(content: bytes, event) -> Inspected:
    """Run admission steps 1 to 6 on the verified bytes; raise DocxRefusal on the first failure."""
    if not content:
        raise DocxRefusal("empty_source")
    if content.startswith(CFB_SIGNATURE):
        _check_compound_file(content)
    if not content.startswith(ZIP_SIGNATURE):
        raise DocxRefusal("not_docx")
    try:
        archive = zipfile.ZipFile(io.BytesIO(content))
    except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError) as error:
        raise DocxRefusal("docx_malformed", check="zip", error_class=type(error).__name__) from None
    infos = archive.infolist()
    names: dict[str, zipfile.ZipInfo] = {}
    for info in infos:
        if info.flag_bits & 0x1:
            raise DocxRefusal("docx_malformed", check="zip")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise DocxRefusal("docx_malformed", check="compression")
        if info.filename in names:
            raise DocxRefusal("docx_malformed", check="zip")
        names[info.filename] = info

    # Step 4: archive guard, from the central directory only.
    total = 0
    limited = len(infos) > MAX_ENTRIES
    for info in infos:
        total += info.file_size
        if info.file_size > MAX_ENTRY_UNCOMPRESSED:
            limited = True
        elif info.file_size > RATIO_FLOOR and info.file_size > MAX_RATIO * info.compress_size:
            limited = True
    if limited or total > MAX_TOTAL_UNCOMPRESSED:
        raise DocxRefusal("docx_archive_limit")
    event(9, "ARCHIVE_CHECKED", entries=len(infos), uncompressed_bytes=total)

    def read(name: str) -> bytes:
        try:
            return archive.read(name)
        except (zipfile.BadZipFile, OSError, ValueError, NotImplementedError, EOFError) as error:
            raise DocxRefusal("docx_malformed", check="zip", error_class=type(error).__name__) from None

    # Step 5: package.
    if "[Content_Types].xml" not in names or "_rels/.rels" not in names:
        raise DocxRefusal("not_docx")
    xml_total = 0
    transcoded: dict[str, bytes] = {}

    def guarded(name: str, roles: set[str]) -> PartScan:
        nonlocal xml_total
        size = names[name].file_size
        if size > MAX_PART_XML:
            raise DocxRefusal("docx_xml_limit", check="size")
        xml_total += size
        if xml_total > MAX_TOTAL_XML:
            raise DocxRefusal("docx_xml_limit", check="size")
        data, changed = utf8_part(read(name))
        if len(data) > MAX_PART_XML:
            raise DocxRefusal("docx_xml_limit", check="size")
        if changed:
            transcoded[name] = data
        return PartScan(data, frozenset(roles)).run()

    scans: dict[str, PartScan] = {}
    scans["[Content_Types].xml"] = content_types = guarded("[Content_Types].xml", {"ct"})
    scans["_rels/.rels"] = root_rels = guarded("_rels/.rels", {"rels"})
    main = None
    for relationship in root_rels.relationships:
        if relationship.external or relationship.type not in (REL + "officeDocument", REL_STRICT + "officeDocument"):
            continue
        candidate = _resolve("", relationship.target)
        if candidate in names:
            main = candidate
            break
    if main is None:
        raise DocxRefusal("not_docx")

    def content_type(name: str) -> str | None:
        found = content_types.overrides.get("/" + name)
        if found is None:
            extension = name.rpartition(".")[2].lower() if "." in name.rsplit("/", 1)[-1] else ""
            found = content_types.defaults.get(extension)
        return found

    main_type = content_type(main)
    if main_type in VARIANT_TYPES:
        raise DocxRefusal("docx_variant_unsupported")
    if main_type != MAIN_TYPE:
        raise DocxRefusal("not_docx")
    event(9, "PACKAGE_INSPECTED")

    # Step 6: every relationships part first, then the rest of the guarded set.
    rels_entries = [name for name in names if name.endswith(".rels") and name not in scans]
    for name in rels_entries:
        scans[name] = guarded(name, {"rels"})
    image_targets: set[str] = set()
    other_targets: set[str] = set()
    external = 0
    for name, scan in scans.items():
        if name == "[Content_Types].xml":
            continue
        base = _source_dir_of_rels(name)
        for relationship in scan.relationships:
            if relationship.external:
                external += 1
                continue
            target = relationship.target
            path = posixpath.normpath(target[1:] if target.startswith("/") else posixpath.join(base, target))
            (image_targets if relationship.type.endswith("/image") else other_targets).add(path)

    main_rels = scans.get(_rels_path(main))
    base = main.rpartition("/")[0]

    def find(kind: str) -> str:
        targets = []
        if main_rels is not None:
            targets = [_resolve(base, r.target) for r in main_rels.relationships
                       if r.type == REL + kind and not r.external]
        for target in targets:
            if target in names:
                return target
        return f"word/{kind}.xml"

    roles: dict[str, set[str]] = {main: {"body"}}
    for kind, role in (("footnotes", "body"), ("endnotes", "body"), ("comments", "comments"),
                       ("numbering", "numbering"), ("styles", "styles")):
        path = find(kind)
        if path in names:
            roles.setdefault(path, set()).add(role)
    header_footer_names: list[str] = []
    if main_rels is not None:
        for relationship in main_rels.relationships:
            if relationship.external:
                continue
            path = _resolve(base, relationship.target)
            if path not in names:
                continue
            if relationship.type in (REL + "header", REL + "footer"):
                roles.setdefault(path, set()).add("header")
                if path not in header_footer_names:
                    header_footer_names.append(path)
            elif relationship.type == REL + "settings":
                roles.setdefault(path, set())
    if "docProps/core.xml" in names:
        roles.setdefault("docProps/core.xml", set()).add("core")

    for name, info in names.items():
        if name in scans or name.endswith("/") or name in roles:
            continue
        kind = content_type(name) or ""
        if name in image_targets and name not in other_targets or kind.startswith("image/"):
            continue
        if name.endswith(".xml") or kind.endswith("xml"):
            roles[name] = set()
    # A relationship may name a main-type part that is a picture part by type but is resolved above.
    ordered = sorted(roles, key=lambda part: (part != main, part))
    for name in ordered:
        scans[name] = guarded(name, roles[name])
    main_scan = scans[main]
    if main_scan.root_namespace == STRICT_W_NS:
        raise DocxRefusal("docx_variant_unsupported")

    guarded_names = [n for n in scans if n != "[Content_Types].xml"]
    xml_bytes = sum(names[n].file_size for n in scans)
    max_depth = max(scan.max_depth for scan in scans.values())
    event(9, "XML_GUARDED", parts=len(scans), xml_bytes=xml_bytes, max_depth=max_depth)

    # Census.
    body_names = [main] + [n for n in ordered if "body" in roles[n] and n != main]
    census = dict.fromkeys(CENSUS_KEYS, 0)
    census["external_relationships"] = external
    paragraphs = []
    for name in body_names:
        scan = scans[name]
        census["tracked_insertions"] += scan.counts["insertions"]
        census["tracked_deletions"] += scan.counts["deletions"]
        census["hidden_runs"] += scan.counts["hidden_runs"]
        census["embedded_objects_omitted"] += scan.counts["objects"]
        census["alt_chunks_omitted"] += scan.counts["alt_chunks"]
        census["charts_omitted"] += scan.counts["charts"]
        census["diagrams_omitted"] += scan.counts["diagrams"]
        census["equations_omitted"] += scan.counts["equations"]
        paragraphs.extend(scan.paragraphs)
        rels = scans.get(_rels_path(name))
        by_id = {r.id: r for r in rels.relationships} if rels else {}
        for embed, link in scan.blips:
            if embed is not None:
                bucket = _picture_bucket(by_id.get(embed), names)
                if bucket:
                    census[bucket] += 1
            elif link is not None:
                census["pictures_remote"] += 1
        for rid in scan.imagedata:
            if rid is None:
                continue
            bucket = _picture_bucket(by_id.get(rid), names)
            if bucket:
                census[bucket] += 1
    for name, scan in scans.items():
        if "comments" in roles.get(name, ()):
            census["comments_omitted"] += scan.counts["comments"]
    census["header_footer_parts_omitted"] = sum(1 for n in header_footer_names if scans[n].text_found)
    census["numbered_paragraphs"] = _count_numbered(paragraphs, scans, roles)
    event(9, "CENSUS_COUNTED", **{k: v for k, v in census.items()
                                  if k not in ("pictures", "pictures_read", "pictures_unread", "converter_warnings")})

    # Every placement mammoth makes comes from one picture reference, so this cap bounds the placements.
    # It is checked once the guard pass and the census are complete, before any field is unwrapped.
    if sum(len(scans[n].blips) + len(scans[n].imagedata) for n in body_names) > MAX_PICTURE_REFERENCES:
        raise DocxRefusal("docx_xml_limit", check="pictures")

    field_edits = {n: scans[n].field_edits for n in body_names if scans[n].field_edits}
    fields = sum(scans[n].counts["fields"] for n in body_names)
    return Inspected(content, archive, main, len(infos), total, len(scans), xml_bytes, max_depth, census,
                     _properties(scans.get("docProps/core.xml")), field_edits, fields, tuple(body_names), scans,
                     {k: v for n, scan in scans.items() if "styles" in roles.get(n, ()) for k, v in scan.styles.items()},
                     transcoded)


def _picture_bucket(relationship: Relationship | None, names: dict) -> str | None:
    """Which census count a picture reference belongs to, mirroring how mammoth finds its bytes."""
    if relationship is None:
        return "pictures_missing"
    if relationship.external:
        return "pictures_remote"
    target = relationship.target
    path = target[1:] if target.startswith("/") else f"word/{target}"
    return None if path in names else "pictures_missing"


def _numbering_format(numbering: dict, number_id: str, level: str) -> str | None:
    for scan in numbering.values():
        entry = scan.nums.get(number_id)
        if entry is None:
            continue
        if level in entry["overrides"]:
            return entry["overrides"][level]
        return scan.abstract.get(entry["abstract"], {}).get(level)
    return None


def _count_numbered(paragraphs: list, scans: dict[str, PartScan], roles: dict[str, set[str]]) -> int:
    styles: dict[str, dict] = {}
    numbering = {}
    for name, scan in scans.items():
        if "styles" in roles.get(name, ()):
            styles.update(scan.styles)
        if "numbering" in roles.get(name, ()):
            numbering[name] = scan
    count = 0
    for style_id, has_numpr, number_id, level in paragraphs:
        if not has_numpr:
            seen = 0
            current = style_id
            numpr = None
            while current in styles and seen <= 10:
                entry = styles[current]
                if entry["numpr"] is not None:
                    numpr = entry["numpr"]
                    break
                current = entry["based"]
                seen += 1
            if numpr is None:
                continue
            number_id, level = numpr
        if number_id is None or number_id == "0":
            continue
        fmt = _numbering_format(numbering, number_id, level if level is not None else "0")
        if fmt is not None and fmt not in ("bullet", "none"):
            count += 1
    return count


_W3CDTF = re.compile(
    r"(\d{4})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d)(?::(\d\d)(?:\.\d+)?)?(Z|[+-]\d\d:\d\d))?")


def _time(text: str) -> str | None:
    match = _W3CDTF.fullmatch(text.strip("\t\n\r "))
    if not match:
        return None
    year, month, day, hour, minute, second, zone = match.groups()
    try:
        moment = datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0))
        if zone and zone != "Z":
            sign = 1 if zone[0] == "+" else -1
            offset = timedelta(hours=int(zone[1:3]), minutes=int(zone[4:6]))
            if int(zone[1:3]) > 23 or int(zone[4:6]) > 59:
                return None
            moment = moment - sign * offset
        return moment.replace(tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, OverflowError):
        return None


def _properties(scan: PartScan | None) -> dict[str, str]:
    properties: dict[str, str] = {}
    if scan is None:
        return properties
    title = re.sub(r"[\t\n\r ]+", " ", scan.core.get(DC_TITLE, "")).strip(" ")
    if title and len(title) <= 240 and not any(unicodedata.category(c) == "Cc" for c in title):
        properties["title"] = title
    for key, name in (("created", DCT_CREATED), ("modified", DCT_MODIFIED)):
        value = _time(scan.core[name]) if name in scan.core else None
        if value:
            properties[key] = value
    return properties


def unwrap_fields(inspected: Inspected) -> bytes | None:
    """A stored copy of the package with UTF-16 parts as UTF-8 and each w:fldSimple's tags removed, or None."""
    if not inspected.field_edits and not inspected.transcoded:
        return None
    archive = inspected.zip_file
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_STORED) as target:
        for info in archive.infolist():
            data = inspected.transcoded.get(info.filename)
            if data is None:
                data = archive.read(info.filename)
            edits = inspected.field_edits.get(info.filename)
            if edits:
                pieces = []
                position = 0
                for start, end in sorted(edits):
                    pieces.append(data[position:start])
                    position = max(position, end)
                pieces.append(data[position:])
                data = b"".join(pieces)
            entry = zipfile.ZipInfo(info.filename, (1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_STORED
            entry.external_attr = 0
            target.writestr(entry, data)
    return output.getvalue()
