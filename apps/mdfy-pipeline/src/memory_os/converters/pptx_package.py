"""Guarded access to an OOXML package: ZIP central directory, bounded reads and hardened XML.

Everything here reads untrusted bytes and uses the standard library only. Refusals carry a stable
reason and, where the specification defines one, a `check` or `limit` name for the trace.
"""

import posixpath
import re
import warnings
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass
from io import BytesIO
from urllib.parse import unquote

MAX_MEMBERS = 10_000
MAX_XML_PART = 8 * 1024 * 1024
MAX_XML_TOTAL = 128 * 1024 * 1024
MAX_RATIO = 200
RATIO_FLOOR = 1024 * 1024
MAX_MEDIA = 50 * 1024 * 1024

CFB_SIGNATURE = bytes.fromhex("d0cf11e0a1b11ae1")
ZIP_LOCAL = b"PK\x03\x04"

REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_ENCODING = re.compile(rb"^<\?xml[^>]*?encoding\s*=\s*[\"']([^\"']*)[\"']")


class PptxError(Exception):
    """An anticipated refusal: args[0] is the stable reason."""

    def __init__(self, reason: str, *, check: str | None = None, limit: str | None = None):
        super().__init__(reason)
        self.check = check
        self.limit = limit


def malformed(check: str) -> PptxError:
    return PptxError("pptx_malformed", check=check)


def over_limit(limit: str) -> PptxError:
    return PptxError("pptx_limit", limit=limit)


def classify_container(data: bytes) -> str:
    """Return `empty`, `encrypted`, `legacy`, `zip` or `other` from the leading bytes and CFB stream names."""
    if not data:
        return "empty"
    if data.startswith(CFB_SIGNATURE):
        if "EncryptionInfo".encode("utf-16-le") in data and "EncryptedPackage".encode("utf-16-le") in data:
            return "encrypted"
        return "legacy"
    if data.startswith(ZIP_LOCAL):
        return "zip"
    return "other"


def _end_of_directory_count(data: bytes) -> int:
    """Read the entry count from the end record so a huge directory is refused before it is parsed."""
    tail_start = max(0, len(data) - (65535 + 22))
    position = data.rfind(b"PK\x05\x06", tail_start)
    if position < 0 or position + 22 > len(data):
        raise malformed("zip")
    return int.from_bytes(data[position + 10:position + 12], "little")


def safe_xml_bytes(data: bytes) -> None:
    """Refuse parts whose encoding or document type could hide an entity from the byte search."""
    if b"\x00" in data or data.startswith((b"\xff\xfe", b"\xfe\xff", b"\x00\x00\xfe\xff")):
        raise malformed("encoding")
    head = data[3:] if data.startswith(b"\xef\xbb\xbf") else data
    declared = _ENCODING.match(head[:512])
    if declared and declared.group(1).decode("ascii", "replace").lower() not in {"utf-8", "utf8"}:
        raise malformed("encoding")
    if b"<!DOCTYPE" in data:
        raise malformed("doctype")


@dataclass(frozen=True)
class Relationship:
    id: str
    kind: str
    type: str
    target: str | None  # a resolved member name, or None for an external target
    external: bool
    raw_target: str


class Package:
    """A ZIP package opened from bytes, with declared-size checks before any inflation."""

    def __init__(self, data: bytes):
        if _end_of_directory_count(data) > MAX_MEMBERS:
            raise over_limit("members")
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                self._zip = zipfile.ZipFile(BytesIO(data))
                infos = self._zip.infolist()
        except (zipfile.BadZipFile, NotImplementedError, ValueError, OverflowError, EOFError, OSError):
            raise malformed("zip") from None
        if len(infos) > MAX_MEMBERS:
            raise over_limit("members")
        self._members: dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            if info.is_dir():
                continue
            key = info.filename.lower()
            if key in self._members:
                raise malformed("duplicate")
            self._members[key] = info
        if any(info.flag_bits & 0x1 for info in infos):
            raise PptxError("pptx_encrypted", check="member")
        self.xml_total = 0

    # -- names -----------------------------------------------------------------------------

    def find(self, name: str) -> str | None:
        info = self._members.get(name.lstrip("/").lower())
        return info.filename if info else None

    def member_count(self) -> int:
        return len(self._members)

    def info(self, name: str) -> zipfile.ZipInfo:
        info = self._members.get(name.lower())
        if info is None:
            raise malformed("target")
        return info

    def check_xml_part(self, name: str) -> int:
        """Apply the declared-size and ratio limits to a part that will be read; return its size."""
        info = self.info(name)
        if info.file_size > MAX_XML_PART:
            raise over_limit("declared_size")
        if info.file_size > RATIO_FLOOR and info.file_size > MAX_RATIO * max(info.compress_size, 1):
            raise over_limit("ratio")
        return info.file_size

    # -- reads -----------------------------------------------------------------------------

    def _read(self, info: zipfile.ZipInfo) -> bytes:
        try:
            with self._zip.open(info) as member:
                content = member.read(info.file_size + 1)
        except (zipfile.BadZipFile, NotImplementedError, EOFError, zlib.error, RuntimeError, ValueError, OSError):
            raise malformed("zip") from None
        if len(content) != info.file_size:
            raise malformed("zip")
        return content

    def xml(self, name: str) -> ET.Element:
        """Parse one XML part under every limit; only one parsed part is held by a caller at a time."""
        size = self.check_xml_part(name)
        self.xml_total += size
        if self.xml_total > MAX_XML_TOTAL:
            raise over_limit("xml_bytes")
        content = self._read(self.info(name))
        safe_xml_bytes(content)
        try:
            return ET.fromstring(content)
        except (ET.ParseError, RecursionError, MemoryError, ValueError):
            raise malformed("xml") from None

    def media_check(self, name: str) -> str | None:
        """Return a reason string when a media part is over its limits, without inflating it."""
        info = self.info(name)
        if info.file_size > MAX_MEDIA:
            return "picture_limit"
        if info.file_size > RATIO_FLOOR and info.file_size > MAX_RATIO * max(info.compress_size, 1):
            return "picture_limit"
        return None

    def read_media(self, name: str) -> bytes:
        return self._read(self.info(name))

    # -- relationships and content types -------------------------------------------------

    def resolve(self, base: str, target: str) -> str:
        """Resolve an internal target against the part that holds it; refuse a missing or outside target."""
        decoded = unquote(target)
        if decoded.startswith("/"):
            joined = decoded.lstrip("/")
        else:
            joined = posixpath.join(posixpath.dirname(base), decoded)
        parts = []
        for piece in joined.split("/"):
            if piece in ("", "."):
                continue
            if piece == "..":
                if not parts:
                    raise malformed("target")
                parts.pop()
            else:
                parts.append(piece)
        found = self.find("/".join(parts))
        if found is None:
            raise malformed("target")
        return found

    def relationships(self, part: str) -> dict[str, Relationship]:
        """Read the part's relationship file, resolving every internal target."""
        directory, base = posixpath.split(part)
        rels_name = self.find(posixpath.join(directory, "_rels", base + ".rels"))
        if rels_name is None:
            return {}
        return self._parse_rels(rels_name, part)

    def package_relationships(self) -> dict[str, Relationship]:
        name = self.find("_rels/.rels")
        return self._parse_rels(name, "") if name else {}

    def _parse_rels(self, rels_name: str, part: str) -> dict[str, Relationship]:
        root = self.xml(rels_name)
        result: dict[str, Relationship] = {}
        for element in root.findall(f"{{{REL_NS}}}Relationship"):
            identifier = element.get("Id")
            target = element.get("Target")
            kind = element.get("Type") or ""
            if not identifier or target is None:
                raise malformed("xml")
            external = element.get("TargetMode") == "External"
            resolved = None if external else self.resolve(part, target)
            result[identifier] = Relationship(identifier, kind.rsplit("/", 1)[-1], kind, resolved, external, target)
        return result

    def content_types(self) -> tuple[dict[str, str], dict[str, str]]:
        """Return (overrides by lower-cased part name, defaults by lower-cased extension)."""
        name = self.find("[Content_Types].xml")
        if name is None:
            raise PptxError("pptx_not_presentation")
        root = self.xml(name)
        overrides = {}
        defaults = {}
        for element in root.findall(f"{{{CT_NS}}}Override"):
            part, kind = element.get("PartName"), element.get("ContentType")
            if part and kind:
                overrides[part.lstrip("/").lower()] = kind
        for element in root.findall(f"{{{CT_NS}}}Default"):
            extension, kind = element.get("Extension"), element.get("ContentType")
            if extension and kind:
                defaults[extension.lower()] = kind
        return overrides, defaults
