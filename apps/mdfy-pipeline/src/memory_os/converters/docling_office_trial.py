"""Source-bound admission and ownership for the isolated PDF and Office trial."""

import base64
from collections import Counter, defaultdict, deque
from contextlib import closing
from ctypes import c_double, c_size_t
from dataclasses import dataclass, field
import hashlib
import io
from ipaddress import ip_address
import math
import posixpath
import re
import struct
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from urllib.parse import urlsplit

from .. import visual_input
from . import docx, pptx, xlsx
from .pptx_package import CT_NS, REL_NS, Package
from .xlsx_package import Budget, Stream

MODE = "local-office"
KINDS = {"pdf", "docx", "pptx", "xlsx"}
GRID_LIMIT = 100_000
BOOK_LIMIT = 500_000
PIXELS = 96_000_000
RASTER_BYTES = 384_000_000
MAX_WINDOW = 8
EDGE = 4096
AREA = 12_000_000
# The worker's input limit (`INPUT_LIMIT` of `docling_structured_child.py`): a reading copy may not pass it.
WORKER_INPUT_LIMIT = 50 * 1024**2
# The pages of a PDF (`PAGE_LIMIT` of `docling_structured_child.py`, which imports nothing of this module).
PDF_PAGE_LIMIT = 600
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = pptx.A
R = pptx.R
PDF_NAME = re.compile(rb"/([^\x00\s()<>\[\]{}/%]{1,24})(?![^\x00\s()<>\[\]{}/%])")
PDF_NAME_ESCAPE = re.compile(rb"#([0-9A-Fa-f]{2})")


class Held(ValueError):
    def __init__(self, reason, facts=None):
        super().__init__(reason)
        self.facts = facts or {}


class Unowned(Held):
    """A fidelity check of the module's own reading that Docling's output did not meet (SPEC-081 amendment 10, part 10).

    Handled as `Held` everywhere except the default route under the profile, where `prepare_office` converts the file
    once more with the ownership left unchecked."""


UNOWNED = frozenset(
    "comparison_office_" + name
    for name in (
        "word_table_ownership",
        "word_text_ownership",
        "word_picture_ownership",
        "word_hidden_or_unowned_picture",
        "slide_shape_ownership",
        "slide_picture_ownership",
        "sheet_name_ownership",
        "sheet_table_ownership",
        "sheet_display_ownership",
        "sheet_merge_ownership",
        "sheet_picture_ownership",
        "sheet_drawing_ownership",
        "sheet_missing_value",
        "sheet_content_budget",
        "sheet_kind",
        "picture_ownership",
    )
)
SUPPORTED_PICTURES = {"image/png", "image/jpeg"}


def hold(reason, facts=None):
    reason = "comparison_office_" + reason
    raise (Unowned if reason in UNOWNED else Held)(reason, facts)


def sha(data):
    return hashlib.sha256(data).hexdigest()


@dataclass
class Admission:
    wire: bytes = b""
    # SPEC-337: the texts a Word file's note must hold, once its copy has been written.
    expected: list | None = None
    facts: dict = field(default_factory=dict)
    sections: list = field(default_factory=list)
    pictures: list = field(default_factory=list)
    cells: dict = field(default_factory=dict)
    native: object = None
    book: object = None
    # Part 10, under the profile on the default route only: `profile` prunes the pictures that cannot be read and
    # `unchecked` leaves the module's own ownership checks out.
    profile: bool = False
    unchecked: bool = False
    drop: dict = field(default_factory=dict)
    pruned: dict = field(default_factory=dict)
    # The media parts past the number of pictures a file may have read, each with the reader's number of its picture (None without one).
    # The worker gets a small picture of ours in the place of each, never the file's own, so that the note keeps the place and says it.
    past_limit: dict = field(default_factory=dict)
    # The media parts that may be read, and for how many more the worker's copy has room: a presentation's template has pictures too.
    readable: set = field(default_factory=set)
    room: int = visual_input.MAX_DECODES
    # SPEC-117: the pages of a PDF the reading copy scaled, `{page, factor, width, height, copy_width, copy_height}`
    # (the original's and the copy's sizes in points). `wire` is then the copy, and `facts` are the copy's.
    scaled: list = field(default_factory=list)
    # What `_read_tables_once` left out of a PDF's items, in counts: `pages`, `lines`, `pictures` and `kept`.
    read_once: dict = field(default_factory=dict)
    # The places of the left-out pictures, `{page, bbox}`: an earlier note may have a page model's text of one (`page_outcomes.not_accounted`).
    in_tables: list = field(default_factory=list)
    # The pages of a PDF on which the OCR read some text.
    recognised: frozenset = frozenset()
    # The scanned pages whose text the OCR reads only the other way up.
    turned: frozenset = frozenset()


def pdf_geometry(source):
    import pypdfium2
    from .pdf_text import _pdfium_lock

    # PDFium exposes the effective rotated crop size used by this backend. The binding
    # does not expose UserUnit. Hold the two unsupported names, including escaped
    # spellings. An unrelated escape can also occur in compressed image data.
    # An ObjStm name is no longer held (SPEC-081 amendment 10, part 9): object streams are the
    # usual layout of a PDF since 1.5. A UserUnit hidden in one ends in the worker's
    # pdf-geometry-mismatch if PDFium and Docling's renderer disagree on the page size.
    for token in PDF_NAME.finditer(source):
        name = PDF_NAME_ESCAPE.sub(lambda escape: bytes([int(escape[1], 16)]), token[1])
        if name == b"UserUnit":
            hold("pdf_geometry_unsupported")
    pages = []
    kept_pixels, kept_bytes, scan_slot = [], [], [0, 0]
    peak = peak_bytes = 0
    with _pdfium_lock, pypdfium2.PdfDocument(source) as document:
        if not 1 <= len(document) <= PDF_PAGE_LIMIT:
            hold("pdf_page_limit")
        for number in range(len(document)):
            with closing(document[number]) as page:
                width, height = page.get_size()
                box, rotation = list(page.get_bbox()), page.get_rotation()
            if (
                not all(math.isfinite(x) for x in [width, height, *box])
                or min(width, height) <= 0
                or box[2] <= box[0]
                or box[3] <= box[1]
                or rotation not in (0, 90, 180, 270)
            ):
                hold("pdf_geometry_invalid")
            spans = [box[2] - box[0], box[3] - box[1]]
            if rotation in (90, 270):
                spans.reverse()
            if not all(
                math.isclose(a, b, abs_tol=0.001)
                for a, b in zip((width, height), spans)
            ):
                hold("pdf_geometry_unsupported")
            sizes = []
            page_kept = [0, 0]
            for scale in (1, 2, 3):
                out = [math.ceil(width * scale), math.ceil(height * scale)]
                physical = [
                    math.ceil(width * scale * 1.5),
                    math.ceil(height * scale * 1.5),
                ]
                # PDFium bitmap, its PIL conversion, full-size copy and resize scratch.
                # The requested output and a separately retained crop both reserve RGBA.
                p = 4 * math.prod(physical) + 2 * math.prod(out)
                # Four bytes/pixel includes 4-byte aligned PDFium BGR stride and PIL RGBX.
                # Reserve scanline coefficient/workspace storage for the separable resize.
                b = 4 * p + 128 * (sum(physical) + sum(out))
                sizes.append(
                    dict(scale=scale, output=out, physical=physical, pixels=p, bytes=b)
                )
                kept = 2 * math.prod(out)
                page_kept[0] += kept
                page_kept[1] += 4 * kept
                if scale == 2:
                    scan_slot = [max(scan_slot[0], kept), max(scan_slot[1], 4 * kept)]
                peak = max(peak, p - kept)
                peak_bytes = max(peak_bytes, b - 4 * kept)
                if any(max(s) > EDGE or math.prod(s) > AREA for s in (physical, out)):
                    hold(
                        "pdf_raster_limit",
                        dict(
                            page=number + 1,
                            scale=scale,
                            output=out,
                            physical=physical,
                            edge_limit=EDGE,
                            area_limit=AREA,
                        ),
                    )
            kept_pixels.append(page_kept[0])
            kept_bytes.append(page_kept[1])
            pages.append(
                dict(
                    page=number + 1,
                    width=width,
                    height=height,
                    box=box,
                    rotation=rotation,
                    scales=sizes,
                )
            )
    # The worker converts the PDF in windows of `window` pages and serializes the whole
    # PDFium -> PIL -> resize operation in one render lane. A window retains the outputs of its
    # pages at the three scales, and the largest transient and one scale-2 render for a scan
    # are reserved once. The window is the largest size from 1 to MAX_WINDOW that fits.
    count = len(pages)
    chosen = None
    for window in range(MAX_WINDOW, 0, -1):
        span = min(window, count)
        retained = max(sum(kept_pixels[i:i + span]) for i in range(count - span + 1))
        retained_bytes = max(sum(kept_bytes[i:i + span]) for i in range(count - span + 1))
        pixels = retained + peak + scan_slot[0]
        nbytes = retained_bytes + peak_bytes + scan_slot[1]
        if pixels <= PIXELS and nbytes <= RASTER_BYTES:
            chosen = (window, retained, retained_bytes, pixels, nbytes)
            break
    window, retained, retained_bytes, pixels, nbytes = chosen or (
        1, kept_pixels and max(kept_pixels), kept_bytes and max(kept_bytes),
        PIXELS + 1, RASTER_BYTES + 1,
    )
    facts = dict(
        pages=pages,
        pixels=pixels,
        raster_bytes=nbytes,
        render_lanes=1,
        window_pages=window,
        windows=-(-count // window),
        transient_pixels=peak,
        transient_bytes=peak_bytes,
        retained_pixels=retained,
        pixel_limit=PIXELS,
        byte_limit=RASTER_BYTES,
        edge_limit=EDGE,
        area_limit=AREA,
    )
    if chosen is None:
        hold("pdf_book_limit", facts)
    return facts


def _refuse_user_unit(source):
    """The two unsupported names of `pdf_geometry`, spelled or escaped (a `UserUnit` page)."""
    for token in PDF_NAME.finditer(source):
        name = PDF_NAME_ESCAPE.sub(lambda escape: bytes([int(escape[1], 16)]), token[1])
        if name == b"UserUnit":
            hold("pdf_geometry_unsupported")


def _renders_fit(width, height):
    """Whether every render `pdf_geometry` reckons for a page of this size (scales 1 to 3, the 1.5 bitmap factor,
    `math.ceil`) stays within `EDGE` and `AREA`."""
    for scale in (1, 2, 3):
        out = [math.ceil(width * scale), math.ceil(height * scale)]
        physical = [math.ceil(width * scale * 1.5), math.ceil(height * scale * 1.5)]
        if any(max(s) > EDGE or math.prod(s) > AREA for s in (physical, out)):
            return False
    return True


def _single(value):
    """A number as PDFium stores it in a page box (a 32-bit float)."""
    return struct.unpack("f", struct.pack("f", value))[0]


def _scaled_size(box, rotation, factor):
    """The effective size of a page whose box PDFium holds scaled by `factor`: what `get_size` will answer."""
    left, bottom, right, top = (_single(v * factor) for v in box)
    width, height = _single(right - left), _single(top - bottom)
    return (height, width) if rotation in (90, 270) else (width, height)


def reading_factor(width, height, box=None, rotation=0):
    """SPEC-117 part 1.2: the largest scale of three decimals, below 1, at which every render of the page stays
    within the raster limit; None when no scale of at least 0.001 does. `box` (the effective crop box) and `rotation`
    make the answer exact for the size PDFium will report on the scaled page."""
    if box is None:
        box = (0.0, 0.0, width, height)
    bound = min(EDGE / (4.5 * max(width, height)), math.sqrt(AREA / (20.25 * width * height)))
    factor = min(0.999, math.floor(bound * 1000) / 1000)
    while factor >= 0.001:
        if _renders_fit(*_scaled_size(box, rotation, factor)):
            return factor
        factor = round(factor - 0.001, 3)
    return None


def pdf_oversized(source):
    """SPEC-117 part 1.1, the first pass: checks each page as `pdf_geometry` does and returns every oversized page,
    `{page, width, height, box, rotation, factor}` (`factor` None when no scale fits), instead of holding at the
    first. Any other hold of `pdf_geometry` holds here too, with the same reason. `pdf_geometry` stays as it is."""
    import pypdfium2
    from .pdf_text import _pdfium_lock

    _refuse_user_unit(source)
    found = []
    with _pdfium_lock, pypdfium2.PdfDocument(source) as document:
        if not 1 <= len(document) <= PDF_PAGE_LIMIT:
            hold("pdf_page_limit")
        for number in range(len(document)):
            with closing(document[number]) as page:
                width, height = page.get_size()
                box, rotation = list(page.get_bbox()), page.get_rotation()
            if (
                not all(math.isfinite(x) for x in [width, height, *box])
                or min(width, height) <= 0
                or box[2] <= box[0]
                or box[3] <= box[1]
                or rotation not in (0, 90, 180, 270)
            ):
                hold("pdf_geometry_invalid")
            spans = [box[2] - box[0], box[3] - box[1]]
            if rotation in (90, 270):
                spans.reverse()
            if not all(math.isclose(a, b, abs_tol=0.001) for a, b in zip((width, height), spans)):
                hold("pdf_geometry_unsupported")
            if not _renders_fit(width, height):
                found.append(
                    dict(page=number + 1, width=width, height=height, box=box, rotation=rotation,
                         factor=reading_factor(width, height, box, rotation))
                )
    return found


def _scale_attachment_points(annotation, factor):
    """The QuadPoints of a highlight, underline, strike-out, squiggly or link, scaled with the page: PDFium draws such
    an annotation without an appearance from them, and `FPDFPage_TransformAnnots` moves only its rectangle."""
    from pypdfium2 import raw

    if not raw.FPDFAnnot_HasAttachmentPoints(annotation):
        return
    names = ("x1", "y1", "x2", "y2", "x3", "y3", "x4", "y4")
    for index in range(raw.FPDFAnnot_CountAttachmentPoints(annotation)):
        quad = raw.FS_QUADPOINTSF()
        if not raw.FPDFAnnot_GetAttachmentPoints(annotation, index, quad):
            raise ValueError("quadpoints")
        scaled = raw.FS_QUADPOINTSF(*[getattr(quad, name) * factor for name in names])
        if not raw.FPDFAnnot_SetAttachmentPoints(annotation, index, scaled):
            raise ValueError("quadpoints")


def reading_copy(source, oversized):
    """SPEC-117 part 1.3: the original's bytes with each oversized page scaled in place, about the origin, by its
    factor: content, annotations (rectangle, appearance, QuadPoints) and boxes. `page.get_bbox()` is the box PDFium
    renders, with the page tree's inheritance; it becomes both the MediaBox and the CropBox, times the factor. A
    BleedBox, TrimBox or ArtBox on the page is set to the same box (PDFium cannot remove one). Returns the bytes."""
    import ctypes

    import pypdfium2
    from pypdfium2 import raw
    from .pdf_text import _pdfium_lock

    with _pdfium_lock, pypdfium2.PdfDocument(source) as document:
        for entry in oversized:
            factor = entry["factor"]
            with closing(document[entry["page"] - 1]) as page:
                box = list(page.get_bbox())
                matrix = raw.FS_MATRIX(factor, 0, 0, factor, 0, 0)
                # PDFium answers false for a page with no content to move (a blank page, or one of annotations only).
                if raw.FPDFPage_CountObjects(page) and not raw.FPDFPage_TransFormWithClip(page, ctypes.byref(matrix), None):
                    raise ValueError("transform")
                raw.FPDFPage_TransformAnnots(page, factor, 0, 0, factor, 0, 0)
                for index in range(raw.FPDFPage_GetAnnotCount(page)):
                    annotation = raw.FPDFPage_GetAnnot(page, index)
                    try:
                        _scale_attachment_points(annotation, factor)
                    finally:
                        raw.FPDFPage_CloseAnnot(annotation)
                scaled = [v * factor for v in box]
                page.set_mediabox(*scaled)
                page.set_cropbox(*scaled)
                for name in ("bleedbox", "trimbox", "artbox"):
                    if getattr(page, f"get_{name}")(fallback_ok=False) is not None:
                        getattr(page, f"set_{name}")(*scaled)
        out = io.BytesIO()
        document.save(out)
    return out.getvalue()


def _error_class(error):
    """The class of an error as a code of the log (up to 30 letters, digits and underscores; never its message)."""
    return re.sub(r"[^A-Za-z0-9_]", "", type(error).__name__)[:30] or "Error"


def pdf_reading(source):
    """SPEC-117 parts 1.1 to 1.5: `(wire, facts, scaled)` for a PDF. A file with no oversized page is its own wire,
    byte for byte, with `pdf_geometry`'s facts. With one, the wire is the reading copy and `facts` are the copy's;
    a copy that cannot be admitted holds `pdf_raster_limit` with the facts of the first oversized page and `copy`."""
    import pypdfium2

    try:
        return source, pdf_geometry(source), []
    except Held as held:
        if held.args[0] != "comparison_office_pdf_raster_limit":
            raise
        first = held.facts
    oversized = pdf_oversized(source)
    if not oversized:
        hold("pdf_raster_limit", first)
    if any(entry["factor"] is None for entry in oversized):
        hold("pdf_raster_limit", first | {"copy": "over_limit"})
    try:
        wire = reading_copy(source, oversized)
    except (pypdfium2.PdfiumError, ValueError, OSError) as error:
        hold("pdf_raster_limit", first | {"copy": "unbuilt", "error_class": _error_class(error)})
    if len(wire) > WORKER_INPUT_LIMIT:
        hold("pdf_raster_limit", first | {"copy": "over_input"})
    try:
        facts = pdf_geometry(wire)
    except Held as held:
        if held.args[0] == "comparison_office_pdf_raster_limit":
            hold("pdf_raster_limit", first | {"copy": "over_limit"})
        raise
    except pypdfium2.PdfiumError as error:
        # The copy saved but cannot be opened again: it is not a malformed original.
        hold("pdf_raster_limit", first | {"copy": "unbuilt", "error_class": _error_class(error)})
    scaled = [
        dict(page=e["page"], factor=e["factor"], width=e["width"], height=e["height"],
             copy_width=facts["pages"][e["page"] - 1]["width"], copy_height=facts["pages"][e["page"] - 1]["height"])
        for e in oversized
    ]
    return wire, facts, scaled


def worksheet_grids(book, unchecked=False):
    facts = {
        "sheets": [],
        "padded": 0,
        "merged": 0,
        "sheet_limit": GRID_LIMIT,
        "book_limit": BOOK_LIMIT,
    }
    budget = Budget()
    for sheet in book.sheets:
        if sheet.kind != "worksheet":
            if unchecked:
                continue  # part 10: a chart, dialog or macro sheet is left out
            hold("sheet_kind")
        addresses = []
        low_r = low_c = None
        high_r = high_c = row = col = merged = 0

        def account(r, c):
            nonlocal low_r, low_c, high_r, high_c
            low_r = min(low_r, r) if low_r else r
            low_c = min(low_c, c) if low_c else c
            high_r, high_c = max(high_r, r), max(high_c, c)

        def visit(tag, attrs):
            nonlocal row, col, merged
            if tag == xlsx.M + " row":
                row, col = int(attrs.get("r", row + 1)), 0
            elif tag == xlsx.M + " c":
                cell = xlsx.parse_ref(attrs["r"]) if "r" in attrs else (row, col + 1)
                if (
                    not cell
                    or cell[0] != row
                    or not 0 < row <= xlsx.MAX_REF_ROW
                    or not col < cell[1] <= xlsx.MAX_REF_COLUMN
                ):
                    raise xlsx.malformed("cell_ref")
                col = cell[1]
                account(*cell)
            elif tag == xlsx.M + " mergeCell":
                if len(addresses) >= xlsx.MAX_MERGES:
                    raise xlsx.over_limit("merges")
                first, _, last = attrs.get("ref", "").partition(":")
                a, b = xlsx.parse_ref(first), xlsx.parse_ref(last or first)
                if not a or not b or b[0] < a[0] or b[1] < a[1]:
                    hold("sheet_merge_invalid")
                account(*a)
                account(*b)
                merged += (b[0] - a[0] + 1) * (b[1] - a[1] + 1)
                addresses.append([*a, *b])

        Stream(book.package, sheet.part, visit, lambda _: None, budget=budget).run()
        padded = (high_r - low_r + 1) * (high_c - low_c + 1) if low_r else 0
        facts["padded"] += padded
        facts["merged"] += merged
        facts["sheets"].append(
            dict(
                sheet=sheet.ordinal,
                bounds=[low_r, low_c, high_r, high_c],
                padded=padded,
                merged=merged,
                merges=addresses,
            )
        )
        if (
            max(padded, merged) > GRID_LIMIT
            or max(facts["padded"], facts["merged"]) > BOOK_LIMIT
        ):
            hold("sheet_grid_limit", facts)
    return facts


# Only the document's admitted content and local dependencies enter the worker. Macro,
# external, embedded, notes and unrelated archive members are never inflated by this projection.
RELATIONS = {
    "docx": {"officeDocument", "image", "styles", "numbering"},
    "pptx": {"officeDocument", "slide", "slideMaster", "slideLayout", "theme", "image"},
    "xlsx": {
        "officeDocument",
        "worksheet",
        "drawing",
        "sharedStrings",
        "styles",
        "image",
    },
}


def _supported_picture(overrides, defaults, part):
    mime = overrides.get(part.lower(), defaults.get(part.rsplit(".", 1)[-1].lower(), ""))
    return mime in SUPPORTED_PICTURES and part.lower().endswith((".png", ".jpg", ".jpeg"))


def _classify_pictures(package, order, overrides, defaults, admission):
    """Part 10: the media parts of `order` (in the reader's order) that cannot be read, by reason.

    A part that is not PNG or JPEG is `picture_unsupported`. A distinct part past `MAX_DECODES` is not among them: it is counted
    `picture_count_limit` and goes to `admission.past_limit`, with no number yet.
    A part whose `media_check` fails is left alone, so that it stays a hold (`picture_input_limit`)."""
    drop, kept = {}, admission.readable
    for part in order:
        if part in drop or part in kept or part in admission.past_limit or package.media_check(part):
            continue
        if not _supported_picture(overrides, defaults, part):
            drop[part] = "picture_unsupported"
        elif len(kept) >= visual_input.MAX_DECODES:
            admission.past_limit[part] = None
        else:
            kept.add(part)
    admission.room -= len(kept)
    for reason in [*drop.values(), *["picture_count_limit"] * len(admission.past_limit)]:
        admission.pruned[reason] = admission.pruned.get(reason, 0) + 1
    return drop


def _prune_native(admission, drop):
    """Drop the pruned pictures from the module's own picture lists, so that they still pair one to one."""
    native = admission.native
    for name in ("pictures", "order"):
        values = getattr(native, name, None)
        if isinstance(values, list):
            values[:] = [
                v for v in values if getattr(v, "media_part", None) not in drop
            ]


def _stand_in(part):
    """The small picture that takes the place of a part past the limit in the worker's copy: no other picture has its pixels."""
    from PIL import Image

    out = io.BytesIO()
    Image.frombytes("RGB", (8, 8), hashlib.shake_256(part.encode()).digest(192)).save(out, "PNG")
    return out.getvalue()


def _set_aside(admission, kind, items):
    """Take the places past the limit out of the worker's items, for the matching with what the file holds: the items without them, and
    these by the item that each stood behind. Each now says that its picture was not read."""
    if not admission.past_limit:
        return items, {}
    numbers = {_pixel_key(_stand_in(part)): number for part, number in admission.past_limit.items()}
    kept, aside, before = [], defaultdict(list), None
    for item in items:
        key = None
        if item["kind"] == "picture" and isinstance(item.get("image"), str):
            try:
                key = _pixel_key(base64.b64decode(item["image"], validate=True))
            except (OSError, ValueError):
                pass                       # no picture of ours: the matching says what is wrong with it
        if key not in numbers:
            kept.append(item)
            before = item["id"]
            continue
        del item["image"]
        item["text"] = past_limit_words(numbers[key], visual_input.MAX_DECODES)
        n = item["location"].get({"pptx": "slide", "xlsx": "sheet"}.get(kind))
        if type(n) is int and 1 <= n <= len(admission.sections):
            item["location"].update({k: v for k, v in admission.sections[n - 1].items() if k != "shapes"})
        aside[before].append(item)
    return kept, aside


def _put_back(items, aliases, aside):
    places = defaultdict(list)
    for before, held in aside.items():
        places[aliases.get(before, before)] += held
    out = places.pop(None, [])
    for item in items:
        out += [item, *places.pop(item["id"], [])]
    return out + [item for held in places.values() for item in held]


def _prune_drawn(raw, drop_rids, kind, unchecked=False):
    """Remove the picture (PowerPoint) or the anchor of the picture (Excel) that shows a pruned part.

    An unchecked worksheet also loses the anchors of its charts: the projection keeps no chart part, and a reference
    to a part that is not there would end the worker's reading of the whole sheet."""
    from lxml import etree

    root = etree.fromstring(
        raw, etree.XMLParser(resolve_entities=False, no_network=True)
    )
    pic = (pptx.P if kind == "pptx" else xlsx.XDR) + "pic"
    for blip in list(root.iter(A + "blip")):
        if blip.get(R + "embed") not in drop_rids:
            continue
        node = blip
        while node is not None and node.tag != pic:
            node = node.getparent()
        if node is None:
            blip.getparent().remove(blip)
            continue
        if kind == "xlsx":
            while node.getparent() is not None and node.getparent() is not root:
                node = node.getparent()
        if node.getparent() is not None:
            node.getparent().remove(node)
    if unchecked and kind == "xlsx":
        for anchor in list(root):
            if any(el.get(R + "id") for el in anchor.iter()):
                root.remove(anchor)
    return etree.tostring(root, encoding="utf-8")


def projection(source, kind, admission):
    from .pptx_package import PptxError

    package = Package(source)
    overrides, defaults = package.content_types()
    if admission.profile and kind in {"pptx", "xlsx"}:
        order = [
            p.media_part
            for p in admission.native.pictures
            if getattr(p, "media_part", None) and not getattr(p, "linked", False)
        ]
        admission.drop = _classify_pictures(package, order, overrides, defaults, admission)
        for picture in reversed(admission.native.pictures):
            if picture.media_part in admission.past_limit:
                admission.past_limit[picture.media_part] = picture.number
        _prune_native(admission, admission.drop | admission.past_limit)
    types = ET.Element("{%s}Types" % CT_NS)
    parts = {}
    pending = deque([("", "")])
    seen = {""}
    total = 0
    while pending:
        part, role = pending.popleft()
        if part:
            mime = overrides.get(
                part.lower(), defaults.get(part.rsplit(".", 1)[-1].lower(), "")
            )
            if role == "image" and admission.profile and part not in admission.readable:
                if admission.room <= 0:
                    admission.past_limit.setdefault(part)      # one that no slide shows has no place in the note, and is not counted
                admission.room -= 1
            if part in admission.past_limit:
                parts[part], mime = _stand_in(part), "image/png"
            elif role == "image":
                if (
                    package.media_check(part)
                    or mime not in {"image/png", "image/jpeg"}
                    or not part.lower().endswith((".png", ".jpg", ".jpeg"))
                ):
                    hold("picture_input_limit")
                data = package.read_media(part)
                if (
                    len(admission.facts.setdefault("media", {}))
                    >= visual_input.MAX_DECODES
                ):
                    hold("picture_count_limit")
                picture = visual_input.normalize_picture(data, mime)
                if not isinstance(picture, visual_input.NormalizedPicture):
                    hold("picture_decode")
                # Use a validated raster for the backend, original bytes for native slot policy.
                admission.facts["media"][part] = {
                    "raw_sha256": sha(data),
                    "normalized_sha256": sha(picture.data),
                }
                parts[part] = picture.data
                mime = "image/png"
            else:
                if (
                    not mime.endswith("+xml")
                    or mime.startswith("application/vnd.ms-")
                    and not (
                        kind == "xlsx"
                        and role == "officeDocument"
                        and mime in xlsx.MAIN_TYPES
                    )
                ):
                    hold("package_part_type")
                root = package.xml(part)
                if role == "officeDocument" and kind == "docx":
                    from lxml import etree

                    original_xml = package._read(package.info(part))
                    root = etree.fromstring(
                        original_xml,
                        etree.XMLParser(resolve_entities=False, no_network=True),
                    )
                    if admission.profile:
                        root = _word_copy(root, original_xml, part, admission, package)
                    _word_paragraphs(root, part, admission, package)
                if role == "officeDocument" and kind == "xlsx":
                    from lxml import etree

                    root = etree.fromstring(
                        package._read(package.info(part)),
                        etree.XMLParser(resolve_entities=False, no_network=True),
                    )
                    left_out = (
                        {s.name for s in admission.book.sheets if s.kind != "worksheet"}
                        if admission.unchecked
                        else set()
                    )
                    for sheet in list(root.iter("{" + xlsx.M + "}sheet")):
                        if sheet.get("name") in left_out:
                            sheet.getparent().remove(sheet)
                            continue
                        sheet.set("state", "visible")
                    mime = next(iter(xlsx.MAIN_TYPES))
                if role == "styles" and admission.expected is not None:     # the numbers are text now: no list by style
                    from lxml import etree

                    root = _tree(package, part)
                    for node in list(root.iter(W + "numPr")):
                        node.getparent().remove(node)
                parts[part] = (
                    etree.tostring(root, encoding="utf-8")
                    if kind in {"docx", "xlsx"} and role == "officeDocument"
                    or role == "styles" and admission.expected is not None
                    else package._read(package.info(part))
                )
                if (admission.drop or admission.unchecked) and (kind, role) in {
                    ("pptx", "slide"),
                    ("xlsx", "drawing"),
                }:
                    drop_rids = {
                        rid
                        for rid, rel in package.relationships(part).items()
                        if rel.kind == "image"
                        and not rel.external
                        and rel.target in admission.drop
                    }
                    if drop_rids or (admission.unchecked and kind == "xlsx"):
                        parts[part] = _prune_drawn(
                            parts[part], drop_rids, kind, admission.unchecked
                        )
            total += len(parts[part])
            if total > 32 * 1024**2:
                hold("projection_limit")
            ET.SubElement(
                types, "{%s}Override" % CT_NS, PartName="/" + part, ContentType=mime
            )
        if role == "image":
            continue
        relname = posixpath.join(
            posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels"
        )
        if not package.find(relname):
            continue
        retained = ET.Element("{%s}Relationships" % REL_NS)
        for r in package.xml(relname):
            typ = r.get("Type", "")
            rel = typ.rsplit("/", 1)[-1]
            if (
                r.get("TargetMode") == "External"
                or rel not in RELATIONS[kind]
                or typ
                != "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
                + rel
            ):
                continue
            try:
                target = package.resolve(part, r.get("Target", ""))
            except PptxError:
                if kind == "docx" and rel == "image":
                    continue
                raise
            if rel == "image" and target in admission.drop:
                continue  # part 10: a picture that cannot be read is not sent to the worker
            retained.append(r)
            if target not in seen:
                seen.add(target)
                pending.append((target, rel))
        parts[relname] = ET.tostring(retained, encoding="utf-8")
    ET.SubElement(
        types,
        "{%s}Default" % CT_NS,
        Extension="rels",
        ContentType="application/vnd.openxmlformats-package.relationships+xml",
    )
    parts["[Content_Types].xml"] = ET.tostring(types, encoding="utf-8")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for part, data in parts.items():
            archive.writestr(
                zipfile.ZipInfo(part), data, compress_type=zipfile.ZIP_DEFLATED
            )
    return out.getvalue()


def _tree(package, part):
    from lxml import etree

    package.xml(part)       # the guarded reading first: no document type, no entities, bounded
    return etree.fromstring(package._read(package.info(part)), etree.XMLParser(resolve_entities=False, no_network=True))


def _word_copy(root, original_xml, part, admission, package):
    """The document with its numbers and notes as text (SPEC-337). Where that fails the copy is the one made before it."""
    from lxml import etree

    from .docx_copy import word_copy

    kinds = {"numbering": None, "styles": None, "footnotes": None, "endnotes": None}
    try:
        for relation in package.relationships(part).values():
            if relation.kind in kinds and not relation.external and kinds[relation.kind] is None:
                kinds[relation.kind] = _tree(package, relation.target)
        counts, admission.expected = word_copy(root, kinds["numbering"], kinds["styles"],
                                               {"footnote": kinds["footnotes"], "endnote": kinds["endnotes"]})
        admission.facts["copy"] = counts
        return root
    except (pptx.PptxError, etree.XMLSyntaxError, ValueError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as error:
        admission.expected = None
        admission.facts["copy_failed"] = type(error).__name__
        return etree.fromstring(original_xml, etree.XMLParser(resolve_entities=False, no_network=True))


def _word_paragraphs(root, part, admission, package):
    # Prune hidden and omitted content before the candidate parser can see it.
    for parent in root.iter():
        for child in list(parent):
            # The ordinary Word reader retains hidden runs and counts them. Remove
            # their styling in the worker projection only; the source census survives.
            if child.tag in {W + "del", W + "vanish"}:
                parent.remove(child)
    if root.find(".//" + W + "tbl") is not None and not admission.unchecked:
        hold("word_table_ownership")
    native = admission.native
    by_digest = {d: i + 1 for i, d in enumerate(native.rendered.order)}
    relpath = posixpath.join(
        posixpath.dirname(part), "_rels", posixpath.basename(part) + ".rels"
    )
    rels = (
        {r.get("Id"): r for r in package.xml(relpath)} if package.find(relpath) else {}
    )
    if admission.profile:
        overrides, defaults = package.content_types()
        order = []
        for blip in root.iter(A + "blip"):
            rel = rels.get(blip.get(R + "embed"))
            if rel is None or rel.get("TargetMode") == "External":
                continue
            try:
                order.append(package.resolve(part, rel.get("Target", "")))
            except pptx.PptxError:
                continue
        admission.drop = _classify_pictures(package, order, overrides, defaults, admission)
        for target in admission.past_limit:
            admission.past_limit[target] = by_digest.get(sha(package.read_media(target)))
    for node in list(root.iter()):
        if node.tag in (W + "headerReference", W + "footerReference"):
            node.getparent().remove(node)
        elif node.tag == W + "drawing":
            blips = list(node.iter(A + "blip"))

            def has_local(blip):
                rel = rels.get(blip.get(R + "embed"))
                if rel is None or rel.get("TargetMode") == "External":
                    return False
                try:
                    return package.resolve(part, rel.get("Target", "")) not in admission.drop
                except pptx.PptxError:
                    return False

            valid = [has_local(blip) for blip in blips]
            if valid and not any(valid):
                node.getparent().remove(node)
            elif valid and not all(valid) and not admission.unchecked:
                hold("word_picture_ownership")
    for n, p in enumerate(root.iter(W + "p"), 1):
        pieces = []
        for child in p.iter():
            if child.tag == W + "t":
                pieces.append(child.text or "")
            elif child.tag in {W + "tab", W + "br"}:
                pieces.append("\t" if child.tag == W + "tab" else "\n")
            elif child.tag == A + "blip":
                r = rels.get(child.get(R + "embed"))
                if r is None or r.get("TargetMode") == "External":
                    continue
                try:
                    target = package.resolve(part, r.get("Target", ""))
                except pptx.PptxError:
                    continue
                if target in admission.drop or target in admission.past_limit:
                    continue
                if package.media_check(target):
                    hold("picture_input_limit")
                d = sha(package.read_media(target))
                if d not in by_digest:
                    if admission.unchecked:
                        continue  # part 10: a picture the module's own Word reader did not render gets no slot
                    hold("word_hidden_or_unowned_picture")
                slot = dict(
                    part=part,
                    paragraph=n,
                    occurrence=len(admission.pictures) + 1,
                    picture=by_digest[d],
                    media_part=target,
                    raw_sha256=d,
                    within_paragraph=len(pieces),
                )
                admission.pictures.append(slot)
                pieces.append(slot)
        if pieces:
            admission.sections.append((n, pieces))


def _worksheet_displays(book, sheet):
    # Use the ordinary value builder on a separate pass. Capture every original cell,
    # including uncached formulas and covered cells for which the builder emits nothing.
    values = {}

    class Addressed(xlsx.WorksheetReader):
        def _end_cell(self):
            if self.cell is not None:
                pos = (self.row, self.cell["col"])
                values[pos] = dict(
                    text="",
                    raw=None,
                    formula=self.cell["f"],
                    hidden_row=self.row_hidden,
                    hidden_column=bool(self.scan.hidden[pos[1] - 1]),
                )
            super()._end_cell()

        def _build(self, cell):
            built = super()._build(cell)
            pos = (self.row, cell["col"])
            values[pos].update(
                text=built.text if built else "",
                raw="".join(self.v) if cell["t"] == "n" else None,
            )
            return built

    class Sink:
        def add_row(self, row, cells):
            pass

    reader = Addressed(book, sheet, True, sheet.scan, Sink())
    Stream(
        book.package,
        sheet.part,
        reader.start,
        reader.end,
        reader.text,
        tracks_depth=True,
    ).run()
    return values


def _slide_shapes(deck, slide, unchecked=False):
    if unchecked:
        return []  # part 10: the shapes are matched only for a checked file
    part = deck.parts[slide.ordinal - 1]
    root = deck.package.xml(part)
    tree = root.find(pptx.P + "cSld/" + pptx.P + "spTree")
    rels = deck.package.relationships(part)
    shapes = []
    for shape in list(tree) if tree is not None else []:
        if shape.tag in {pptx.P + "nvGrpSpPr", pptx.P + "grpSpPr"}:
            continue
        nv = shape.find(".//" + pptx.P + "cNvPr")
        if nv is None:
            continue
        if shape.tag not in {pptx.P + "sp", pptx.P + "pic", pptx.P + "graphicFrame"}:
            hold("slide_shape_ownership")
        shape_id = nv.get("id")
        texts = [
            "".join(t.text or "" for t in p.iter(A + "t")) for p in shape.iter(A + "p")
        ]
        picture = shape.find(".//" + A + "blip")
        media = None
        if picture is not None:
            rel = rels.get(picture.get(R + "embed"))
            if rel and rel.kind == "image" and not rel.external:
                media = rel.target
        shapes.append(dict(id=shape_id, texts=texts, media=media))
    return shapes


def admit(source, kind, event, *, profile=False, unchecked=False):
    admission = Admission(profile=profile, unchecked=unchecked)
    if kind == "pdf":
        import pypdfium2
        from pypdfium2 import raw

        from . import pdf_text

        try:
            admission.wire, admission.facts, admission.scaled = pdf_reading(source)
        except pypdfium2.PdfiumError as error:
            reason = "encrypted_pdf" if error.err_code == raw.FPDF_ERR_PASSWORD else "malformed_pdf"
            raise pdf_text.PdfReadError(reason) from error
        admission.native = pdf_text.extract_text(source, event, layer_only=True)
        return admission
    if kind == "docx":
        inspected, admission.native = docx._admit_and_render(source, event)
        admission.facts = {"part": inspected.main, "census": inspected.census}
    elif kind == "pptx":
        pptx.refuse_container(source)
        deck = pptx.open_deck(source)
        admission.book = deck
        admission.native = pptx.read_slides(deck)
        admission.facts = {"census": admission.native.counts}
        for slide in admission.native.slides:
            admission.sections.append(
                dict(
                    slide=slide.ordinal,
                    part=deck.parts[slide.ordinal - 1],
                    hidden=slide.hidden,
                    shapes=_slide_shapes(deck, slide, unchecked),
                )
            )
    else:
        xlsx.refuse_container(source)
        book = admission.book = xlsx.open_book(source, event)
        admission.facts = worksheet_grids(book, unchecked)
        native = admission.native = xlsx.read_native(book, len(source), event)
        counts = dict(native.ctx.counts)
        admission.facts.update(subtype=book.main_type, census=counts)
        if not unchecked and (
            native.placed.omitted_units
            or any(
                counts.get(k)
                for k in ("large_sheets", "rows_omitted", "long_cells", "texts_cut")
            )
        ):
            hold("sheet_content_budget")
        for sheet in book.sheets:
            if unchecked:
                if sheet.kind != "worksheet":
                    continue
            else:
                admission.cells[sheet.ordinal] = _worksheet_displays(book, sheet)
            admission.sections.append(
                dict(
                    sheet=sheet.ordinal,
                    part=sheet.part,
                    sheet_name=sheet.name,
                    visibility=sheet.state,
                )
            )
            if not unchecked and any(
                o.kind not in {"pic", "linked"} for o in sheet.objects
            ):
                hold("sheet_drawing_ownership")
    admission.wire = projection(source, kind, admission)
    return admission


def _pixel_key(data):
    from PIL import Image

    with Image.open(io.BytesIO(data)) as image:
        if max(image.size) > EDGE or math.prod(image.size) > AREA:
            hold("picture_decode")
        return (image.size, sha(image.convert("RGBA").tobytes()))


def _image_slots(items, candidates, admission):
    # Compare raster identity as decoded pixels; backend encoders can choose different
    # lossless PNG filters. Both normalized and worker inputs have already been bounded.
    key = _pixel_key

    slots = []
    for item, slot in zip(items, candidates, strict=True):
        raw = base64.b64decode(item.get("image", ""), validate=True)
        media = slot["media_part"]
        if not raw or not media or media not in admission.facts.get("media", {}):
            hold("picture_ownership")
        with zipfile.ZipFile(io.BytesIO(admission.wire)) as projected:
            normalized = projected.read(media)
        if key(raw) != key(normalized):
            hold("picture_ownership")
        item["image"] = base64.b64encode(normalized).decode("ascii")
        slot.update(admission.facts["media"][media])
        item["location"].update(slot)
        slots.append((item, slot))
    return slots


def _word_items(admission, reply_items):
    texts = iter([i for i in reply_items if i["kind"] != "picture"])
    pics = [i for i in reply_items if i["kind"] == "picture"]
    if len(pics) != len(admission.pictures):
        hold("word_picture_ownership")
    links = _image_slots(pics, admission.pictures, admission)
    picture_by_occurrence = {slot["occurrence"]: item for item, slot in links}
    items, aliases = [], {}
    for ordinal, pieces in admission.sections:
        native = "".join(x for x in pieces if isinstance(x, str))
        placements = [
            picture_by_occurrence[x["occurrence"]]
            for x in pieces
            if isinstance(x, dict)
        ]
        if native.strip():
            item = next(texts, None)
            if (
                item is None
                or item["kind"] not in {"heading", "paragraph", "list"}
                or item["text"].strip() != native.strip()
            ):
                hold("word_text_ownership")
        elif placements:
            item = dict(placements[0])
        else:
            continue
        item["location"] = {"part": admission.facts["part"], "paragraph": ordinal}
        if placements:
            item["location"]["supplement"] = "original-paragraph-placement"
            item["location"]["placements"] = [p["location"].copy() for p in placements]
            item["_pieces"] = [
                x if isinstance(x, str) else picture_by_occurrence[x["occurrence"]]
                for x in pieces
            ]
            for p in placements:
                aliases[p["id"]] = item["id"]
        items.append(item)
    # Independently checked inclusion and order from the guarded native renderer.
    from .docx_render import AUTHORED

    native_pieces = [
        (text, tag)
        for b in admission.native.rendered.blocks
        for text, _, tag in b.pieces
        if tag == AUTHORED or isinstance(tag, tuple) and tag[:1] == ("picture",)
    ]
    native_sequence = "".join(
        text if tag == AUTHORED else f"\x00{tag[1]}\x00" for text, tag in native_pieces
    )
    source_sequence = "".join(
        piece if isinstance(piece, str) else f"\x00{piece['picture']}\x00"
        for _, pieces in admission.sections
        for piece in pieces
    )
    if native_sequence != source_sequence or next(texts, None) is not None:
        hold("word_text_ownership")
    return items, aliases


def _sheet_items(admission, items):
    from .docling_comparison import _cell

    matched = defaultdict(set)
    for item in items:
        loc = item["location"]
        n = loc["sheet"]
        sheet = admission.book.sheets[n - 1]
        if loc.get("sheet_name") not in (None, sheet.name):
            hold("sheet_name_ownership")
        loc.update(admission.sections[n - 1])
        if loc.get("supplement") == "sheet-heading" and sheet.state != "visible":
            item["text"] = f"{sheet.name} ({sheet.state})"
        if item["kind"] != "table":
            continue
        first = xlsx.parse_ref(loc["address"])
        last = xlsx.parse_ref(loc["end_address"])
        if not first or not last:
            hold("sheet_table_ownership")
        occupied = set()
        cells = []
        expected = admission.cells[n]
        for i, row in enumerate(item["rows"], first[0]):
            j = first[1]
            for cell in row:
                while (i, j) in occupied:
                    j += 1
                w, h = cell["colspan"], cell["rowspan"]
                if i + h - 1 > last[0] or j + w - 1 > last[1]:
                    hold("sheet_table_ownership")
                value = expected.get((i, j), {"text": "", "raw": None})
                obs = cell["text"]
                raw = value["raw"]
                if obs != value["text"] and (
                    raw is None
                    or obs != raw
                    and (
                        xlsx.parse_number(obs) is None
                        or xlsx.parse_number(obs) != xlsx.parse_number(raw)
                    )
                ):
                    hold("sheet_display_ownership")
                if obs != value["text"]:
                    loc.setdefault("display_supplements", []).append(
                        {
                            "address": _cell(i, j),
                            "backend_sha256": sha(obs.encode()),
                            "display_sha256": sha(value["text"].encode()),
                        }
                    )
                cell["text"] = value["text"]
                address = _cell(i, j)
                if (
                    w * h > 1
                    and [i, j, i + h - 1, j + w - 1]
                    not in admission.facts["sheets"][n - 1]["merges"]
                ):
                    hold("sheet_merge_ownership")
                for r in range(i, i + h):
                    for c in range(j, j + w):
                        occupied.add((r, c))
                        matched[n].add((r, c))
                        cells.append(
                            dict(
                                address=_cell(r, c),
                                owner=address,
                                hidden_row=value.get("hidden_row", False),
                                hidden_column=value.get("hidden_column", False),
                            )
                        )
                j += w
        loc["cells"] = cells
    for n, values in admission.cells.items():
        if any(v["text"] and pos not in matched[n] for pos, v in values.items()):
            hold("sheet_missing_value")
    pictures = [item for item in items if item["kind"] == "picture"]
    pending = list(pictures)
    ordered = []
    slots = []
    for sheet in admission.book.sheets:
        if not sheet.drawing:
            continue
        drawing = admission.book.package.xml(sheet.drawing)
        rels = admission.book.package.relationships(sheet.drawing)
        for index, anchor in enumerate(drawing, 1):
            for pic in anchor.iter(xlsx.XDR + "pic"):
                blip = pic.find(xlsx.XDR + "blipFill/" + A + "blip")
                if blip is None:
                    hold("sheet_picture_ownership")
                rid = blip.get(R + "embed")
                if not rid or rid not in rels or rels[rid].external:
                    continue
                pos, _ = xlsx._anchor_info(anchor)
                if not pos:
                    hold("sheet_picture_ownership")
                addr = _cell(*pos[:2])
                end = (
                    _cell(*pos[2:])
                    if anchor.tag == xlsx.XDR + "twoCellAnchor"
                    else None
                )
                matches = [
                    i
                    for i in pending
                    if i["location"].get("sheet") == sheet.ordinal
                    and i["location"].get("address") == addr
                    and i["location"].get("end_address") == end
                ]
                if not matches:
                    hold("sheet_picture_ownership")
                picture = admission.native.pictures[len(slots)]
                slot = dict(
                    sheet=sheet.ordinal,
                    occurrence=picture.number,
                    picture=picture.number,
                    part=sheet.part,
                    drawing=sheet.drawing,
                    relationship=rid,
                    anchor_occurrence=index,
                    media_part=rels[rid].target,
                    address=addr,
                )
                if end:
                    slot["end_address"] = end
                if picture.media_part != slot["media_part"] or picture.anchor != pos:
                    hold("sheet_picture_ownership")
                if len(matches) > 1:
                    # Multiple candidate items share both endpoints: only a unique raster
                    # can distinguish them. Identical placements remain an explicit hold.
                    confirmed = []
                    for candidate in matches:
                        try:
                            _image_slots([candidate], [slot], admission)
                        except Held:
                            continue
                        confirmed.append(candidate)
                    matches = confirmed
                if len(matches) != 1:
                    hold("sheet_picture_ownership")
                item = matches[0]
                pending.remove(item)
                ordered.append(item)
                slots.append(slot)
    if pending or len(slots) != len(admission.native.pictures):
        hold("sheet_picture_ownership")
    _image_slots(ordered, slots, admission)
    replacements = iter(ordered)
    items = [next(replacements) if i["kind"] == "picture" else i for i in items]
    admission.pictures = slots
    return items


def _slides(admission, items):
    expected = admission.sections
    for item in items:
        loc = item["location"]
        section = expected[loc["slide"] - 1]
        loc.update({k: v for k, v in section.items() if k != "shapes"})
        if loc.get("supplement") or item["kind"] == "picture":
            continue
        text = " ".join(item.get("text", "").split())
        if item["kind"] == "table":
            text = " ".join(
                cell["text"] for row in item["rows"] for cell in row if cell
            )
        candidates = [
            s["id"]
            for s in section["shapes"]
            if text and text in " ".join(" ".join(s["texts"]).split())
        ]
        if len(candidates) != 1:
            hold("slide_shape_ownership")
        loc["shape"] = candidates[0]
    pics = [i for i in items if i["kind"] == "picture"]
    slots = []
    for item, p in zip(pics, admission.native.pictures, strict=True):
        section = expected[p.slide - 1]
        matches = [s["id"] for s in section["shapes"] if s["media"] == p.media_part]
        if item["location"]["slide"] != p.slide or len(matches) != 1:
            hold("slide_picture_ownership")
        slots.append(
            dict(
                slide=p.slide,
                occurrence=p.number,
                picture=p.number,
                part=section["part"],
                shape=matches[0],
                media_part=p.media_part,
            )
        )
    _image_slots(pics, slots, admission)
    admission.pictures = slots
    return items


def _unchecked_slots(admission, kind):
    """The pictures the module's own reader names, as slot candidates (part 10, unchecked mode)."""
    if kind == "docx":
        return list(admission.pictures)
    slots = []
    for p in admission.native.pictures:
        if not p.media_part or getattr(p, "linked", False):
            continue
        if kind == "pptx":
            slots.append(
                dict(
                    slide=p.slide,
                    occurrence=p.number,
                    picture=p.number,
                    part=admission.sections[p.slide - 1]["part"],
                    media_part=p.media_part,
                )
            )
        else:
            sheet = admission.book.sheets[p.sheet - 1]
            slots.append(
                dict(
                    sheet=p.sheet,
                    occurrence=p.number,
                    picture=p.number,
                    part=sheet.part,
                    drawing=sheet.drawing,
                    media_part=p.media_part,
                )
            )
    return slots


def _unchecked_pictures(admission, kind, items):
    """Give a picture item a slot only if its decoded pixels equal exactly one projected media part.

    A picture item with no such slot is left unread (`visual_unread` at the page job), not held."""
    slots = _unchecked_slots(admission, kind)
    media = admission.facts.get("media", {})
    with zipfile.ZipFile(io.BytesIO(admission.wire)) as projected:
        data = {part: projected.read(part) for part in media}
    keys = {}

    def media_key(part):
        if part not in keys:
            keys[part] = _pixel_key(data[part]) if part in data else None
        return keys[part]

    used = []
    for item in items:
        if item["kind"] != "picture" or not isinstance(item.get("image"), str):
            continue
        try:
            wanted = _pixel_key(base64.b64decode(item["image"], validate=True))
        except (OSError, ValueError):
            continue
        parts = {s["media_part"] for s in slots if media_key(s["media_part"]) == wanted}
        if len(parts) != 1:
            continue
        part = next(iter(parts))
        slot = next(
            (s for s in slots if s["media_part"] == part and not any(s is u for u in used)),
            None,
        )
        if slot is None:
            continue
        used.append(slot)
        item["image"] = base64.b64encode(data[part]).decode("ascii")
        slot.update(media[part])
        loc = item["location"]
        loc.update({k: v for k, v in slot.items() if k not in loc or k in _SLOT_KEYS})
    admission.pictures = used


_SLOT_KEYS = frozenset(
    {"picture", "occurrence", "media_part", "raw_sha256", "normalized_sha256"}
)


def _unchecked_reconcile(admission, kind, items):
    """Docling's items as they come: its order, text and own locations. Only the picture slots are matched."""
    if kind == "pptx":
        for item in items:
            n = item["location"].get("slide")
            if type(n) is int and 1 <= n <= len(admission.sections):
                section = admission.sections[n - 1]
                loc = item["location"]
                loc.update({k: v for k, v in section.items() if k not in loc and k != "shapes"})
    elif kind == "xlsx":
        for item in items:
            loc = item["location"]
            n = loc.get("sheet")
            if type(n) is int and 1 <= n <= len(admission.sections):
                section = admission.sections[n - 1]
                loc.update(section)
                if (
                    loc.get("supplement") == "sheet-heading"
                    and section["visibility"] != "visible"
                ):
                    item["text"] = f"{section['sheet_name']} ({section['visibility']})"
    _unchecked_pictures(admission, kind, items)
    return items


def _pdf_box(location, height):
    """The box of a location in PDFium's coordinates, from the page's bottom left."""
    box = location["bbox"]
    low, high = sorted((box["t"], box["b"]))
    if box["coord_origin"] == "TOPLEFT":
        low, high = height - high, height - low
    return box["l"], low, box["r"], high


def _centre_in(box, outer):
    x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    return outer[0] <= x <= outer[2] and outer[1] <= y <= outer[3]


def _annotation_boxes(page):
    """The boxes of a page's annotations, but for links, pop-ups and those hidden from view. They are no page content, so
    `page_objects` does not list them. Their appearance is not asked: PDFium makes some of it only when it renders."""
    from pypdfium2 import raw
    from .pdf_geometry import MAX_OBJECTS, InspectionLimit

    count = raw.FPDFPage_GetAnnotCount(page)
    if count > MAX_OBJECTS:
        raise InspectionLimit("annotation_limit")
    boxes = []
    for index in range(count):
        annotation = raw.FPDFPage_GetAnnot(page, index)
        if not annotation:
            raise InspectionLimit("annotation_missing")
        try:
            if (raw.FPDFAnnot_GetSubtype(annotation) in (raw.FPDF_ANNOT_LINK, raw.FPDF_ANNOT_POPUP)
                    or raw.FPDFAnnot_GetFlags(annotation) & (raw.FPDF_ANNOT_FLAG_HIDDEN | raw.FPDF_ANNOT_FLAG_NOVIEW)):
                continue
            rect = raw.FS_RECTF()
            if not raw.FPDFAnnot_GetRect(annotation, rect):
                raise InspectionLimit("annotation_bounds")
            (left, right), (bottom, top) = sorted((rect.left, rect.right)), sorted((rect.bottom, rect.top))
            if raw.FPDFAnnot_GetFlags(annotation) & raw.FPDF_ANNOT_FLAG_NOROTATE and page.get_rotation():
                # Such a stamp stays upright as seen, so a turned page paints it turned about the upper left corner of
                # its /Rect, outside that box: take the square about that corner that reaches the longer side each way.
                side = max(right - left, top - bottom)
                left, bottom, right, top = left - side, top - side, left + side, top + side
            boxes.append((left, bottom, right, top))
        finally:
            raw.FPDFPage_CloseAnnot(annotation)
    return boxes


def _painted_beside_text(page, regions):
    """Yield each region of a page where something stands that is not surely in the words of its table: an image, an
    annotation, a drawn mark (`page_objects`), a character that the file does not name, letters that it names wrongly, or a
    painted shape that no text of the region vouches for.

    A shape is more than 3 pt both wide and high; a thinner one is a rule or a border. The text vouches for a shape that
    holds one of its characters, and for a shape in the same row as such a one (an empty shaded cell). It vouches for no
    drawn mark: a signature, a stamp or handwriting over a table has characters of the table inside its box."""
    from pypdfium2 import raw
    from .pdf_geometry import InspectionLimit, area, overlap, page_objects
    from .pdf_text import MAX_VISIBILITY_CHECKS

    objects = page_objects(page, drawn=True)
    shapes = [box for box in objects.shapes if min(box[2] - box[0], box[3] - box[1]) > 3]
    marks = [box for _, box in objects.images] + objects.drawn + _annotation_boxes(page)
    characters, letters = [], []
    left, right, bottom, top = (c_double() for _ in range(4))
    with closing(page.get_textpage()) as text:
        for index in range(text.count_chars()):
            unit = raw.FPDFText_GetUnicode(text, index)
            if unit and not chr(unit).isspace() and raw.FPDFText_GetCharBox(text, index, left, right, bottom, top):
                # A character without a name, or of private use: it is seen, and nobody can say that the table has it.
                named = not raw.FPDFText_HasUnicodeMapError(text, index) and unicodedata.category(chr(unit)) != "Co"
                box = (left.value, bottom.value, right.value, top.value)
                (characters if named else marks).append(box)
                if named and chr(unit).isalpha():
                    letters.append((box, "\xc0" <= chr(unit) <= "\xff"))
    # A row of a table runs along the file's other axis on a page turned by 90 or 270 degrees.
    low, high = (0, 2) if page.get_rotation() in (90, 270) else (1, 3)
    checks = 0
    for region in regions:
        if any(area(overlap(region, box)) > 0 for box in marks):
            yield region
            continue
        # Old files name Cyrillic letters by the accented Latin ones of the same bytes: the page is seen right, and its text is
        # copied as "Ïðèâåò". No language writes more than half of its letters so: this table has not the words that are seen.
        accented = [is_accented for box, is_accented in letters if _centre_in(box, region)]
        if 2 * sum(accented) > len(accented):
            yield region
            continue
        inside = [box for box in characters if _centre_in(box, region)]
        holding, empty = [], []
        for shape in shapes:
            if area(overlap(region, shape)) <= 0:
                continue
            for box in inside:
                checks += 1
                if checks > MAX_VISIBILITY_CHECKS:
                    raise InspectionLimit("visibility_limit")
                if _centre_in(box, shape):
                    holding.append(shape)
                    break
            else:
                empty.append(shape)
        if any(not any(abs(shape[low] - row[low]) <= 0.5 and abs(shape[high] - row[high]) <= 0.5 for row in holding)
               for shape in empty):
            yield region


def _read_tables_once(items, admission, short=()):
    """The layout model can give one place of a page as a table and as a picture. Such a table's text is written once,
    and a picture that is only that table is left out. Returns the items left and `{left-out id: table id}`. `short` names
    the pages where a table lacks words that the reply has nowhere: there no picture is left out."""
    import pypdfium2
    from .pdf_geometry import InspectionLimit, contains
    from .pdf_text import _pdfium_lock

    pages = admission.facts["pages"]
    tables, pictures, texts = defaultdict(list), defaultdict(list), defaultdict(list)
    for item in items:
        number = item["location"]["page"]
        if item["kind"] == "table":
            tables[number].append(item)
        elif item["kind"] != "picture":
            texts[number].append(item)
        elif not item["id"].startswith("full-page-scan:"):
            pictures[number].append(item)
    gone, kept = {}, 0
    for number in sorted(tables.keys() & pictures.keys()):
        page = pages[number - 1]
        # A text item stands where its own box does and, for a list or a run, where each member or region does.
        places = {}
        for item in texts[number]:
            place = item["location"]
            parts = [place, *place.get("regions", ()), *place.get("members", ())]
            parts += [region for member in place.get("members", ()) for region in member.get("regions", ())]
            places[item["id"]] = [
                _pdf_box(part, page["height"]) if part.get("page") == number and part.get("bbox") else None
                for part in parts
            ]

        def stands(item, box):
            return all(part is not None and _centre_in(part, box) for part in places[item["id"]])

        def reaches(item, box):
            return any(part is not None and _centre_in(part, box) for part in places[item["id"]])

        table_boxes = [_pdf_box(table["location"], page["height"]) for table in tables[number]]
        picture_boxes = [_pdf_box(picture["location"], page["height"]) for picture in pictures[number]]
        for table, box in zip(tables[number], table_boxes):
            # Words are counted in the whole table, so its lines are too: a picture on part of it does not count.
            covering = [picture for picture in picture_boxes if contains(picture, box, 0.5)]
            lines = [
                item for item in texts[number]
                if not item["location"].get("caption_for") and not item["location"].get("table_text_for")
                and stands(item, box) and any(stands(item, picture) for picture in covering)
            ]
            held = Counter(word for row in table["rows"] for cell in row if cell for word in cell["text"].split())
            loose = Counter(word for item in lines for word in item["text"].split())
            for item in lines:
                # Where a word's counts differ, nobody can tell which line the table lost: every line with it stays.
                if all(held[word] == loose[word] for word in item["text"].split()):
                    gone.setdefault(item["id"], table["id"])
        candidates = {}
        for picture, box in zip(pictures[number], picture_boxes):
            owner = next((gone[item["id"]] for item in texts[number] if item["id"] in gone and stands(item, box)), None)
            if owner is None:
                continue
            kept += 1
            if all(any(stands(item, table) for table in table_boxes) for item in texts[number] if reaches(item, box)):
                candidates[picture["id"]] = (_own_box(page, box), owner)
        if not candidates or number in short:
            continue
        try:
            with (
                _pdfium_lock,
                pypdfium2.PdfDocument(admission.wire) as pdf,
                closing(pdf[number - 1]) as original,
            ):
                painted = set(_painted_beside_text(original, [box for box, _ in candidates.values()]))
        except InspectionLimit, pypdfium2.PdfiumError:
            continue
        only_tables = {key: owner for key, (box, owner) in candidates.items() if box not in painted}
        gone |= only_tables
        kept -= len(only_tables)
    if not gone:
        return items, {}
    left_out = [item for item in items if item["id"] in gone]
    lost_pictures = sum(item["kind"] == "picture" for item in left_out)
    admission.read_once = dict(
        pages=len({item["location"]["page"] for item in left_out}),
        lines=len(left_out) - lost_pictures,
        pictures=lost_pictures,
        kept=kept,
    )
    admission.in_tables = [
        dict(page=item["location"]["page"], bbox=dict(item["location"]["bbox"])) for item in left_out if item["kind"] == "picture"
    ]
    items = [item for item in items if item["id"] not in gone]
    by_id = {item["id"]: item for item in items}
    for item in items:
        place = item["location"]
        if place.get("caption_for") in gone:
            place["caption_for"] = gone[place["caption_for"]]
            by_id[place["caption_for"]]["location"].setdefault("caption_ids", []).append(item["id"])
        if place.get("picture") in gone:
            del place["picture"]
    return items, gone


from ..picture_labels import not_kept_words, past_limit_words  # noqa: E402  (the words are shared with the readers of the note)


def _left_out(reply):
    """The ids of the pictures and scans whose images the worker left out, from its losses."""
    left = set()
    for loss in reply.get("metrics", {}).get("losses", ()):
        if isinstance(loss, dict) and loss.get("reason") == "image-byte-limit":
            left.add(loss["item"] if isinstance(loss.get("item"), str) else f"full-page-scan:{loss.get('page')}")
    return left


def reconcile(admission, kind, source, reply):
    items = reply["items"]
    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)) or any(
        not isinstance(item.get("location"), dict) for item in items
    ):
        hold("item_ownership")
    if kind != "pdf":
        return _reconcile_office(admission, kind, source, items)
    for item in items:
        loc = item["location"]
        number = loc.get("page")
        if type(number) is not int or not 1 <= number <= len(admission.facts["pages"]):
            hold("pdf_page_ownership")
        page = admission.facts["pages"][number - 1]
        box = loc.get("bbox", {})
        if box.get("coord_origin") not in ("TOPLEFT", "BOTTOMLEFT") or not all(
            type(box.get(k)) in (int, float) and math.isfinite(box[k]) for k in "ltrb"
        ):
            hold("pdf_region_ownership")
        if not (
            0 <= box["l"] < box["r"] <= page["width"] + 0.01
            and 0
            <= min(box["t"], box["b"])
            < max(box["t"], box["b"])
            <= page["height"] + 0.01
        ):
            hold("pdf_region_ownership")
        loc.update(page_width=page["width"], page_height=page["height"])
    words = reply["metrics"].get("table_text")      # its form is checked after this (SPEC-121 part 1.8)
    short = [entry.get("page") for entry in words if isinstance(entry, dict) and entry.get("dropped")] if isinstance(words, list) else ()
    items, aliases = _read_tables_once(items, admission, short)
    left_out = _left_out(reply)
    for item in items:
        if item["kind"] == "picture":
            loc = item["location"]
            number = loc["page"]
            if item["id"] in left_out and "image" not in item:
                # The worker left this picture's image out (the total of a PDF's images is over its limit): its place, page and
                # caption stay, and the place says so.
                item["left_out"] = True
                item["text"] = f"{item.get('text') or 'Picture ' + str(len(admission.pictures) + 1)} ({not_kept_words(number)})"
            slot = dict(
                page=number,
                bbox=dict(loc["bbox"]),
                occurrence=len(admission.pictures) + 1,
                picture=len(admission.pictures) + 1,
            )
            # OCR/layout provided a physical region. A crop is eligible only when the
            # independent native layer classifies that page as containing visual material.
            slot["route"] = admission.native.native_pages[number - 1].route
            admission.pictures.append(slot)
            loc.update(slot)
    return items, aliases


def _reconcile_office(admission, kind, source, items):
    from .docling_comparison import _slide_notes

    if kind == "pptx":
        items = _slide_notes(source, items)
    items, aside = _set_aside(admission, kind, items)
    aliases = {}
    if admission.unchecked:
        items = _unchecked_reconcile(admission, kind, items)
    elif kind == "docx":
        items, aliases = _word_items(admission, items)
    elif kind == "xlsx":
        items = _sheet_items(admission, items)
    else:
        items = _slides(admission, items)
    return _put_back(items, aliases, aside), aliases


def _own_box(page, box):
    """A box on a page as it is seen (from its lower left corner, in points) in the coordinates of the page's own objects:
    a page may be turned (/Rotate), and its box may begin elsewhere than at 0,0."""
    left, bottom, right, top = box
    x0, y0, x1, y1 = page["box"]
    return {
        0: (x0 + left, y0 + bottom, x0 + right, y0 + top),
        90: (x1 - top, y0 + left, x1 - bottom, y0 + right),
        180: (x1 - right, y1 - top, x1 - left, y1 - bottom),
        270: (x0 + bottom, y1 - right, x0 + top, y1 - left),
    }[page["rotation"]]


def _plain(seen):
    """One flat colour, or in it one and a single plain rectangle, such as a bar, a rule or a ground. The rectangle may cover more
    of the place than what is around it."""
    colours = seen.getcolors(256)
    return colours is not None and any(_plain_on(ground, seen) for _, ground in sorted(colours, reverse=True)[:2])


def _plain_on(ground, seen):
    from PIL import Image, ImageChops

    box = ImageChops.difference(seen, Image.new(seen.mode, seen.size, ground)).getbbox()
    if box is None:
        return True
    mark = seen.crop(box)
    wide, high = mark.size
    # The outermost pixels may be blended with the ground. Between them each row and each column is of one colour.
    for part, first in (
        (mark.crop((1, 0, wide - 1, high)), (0, 0, 1, high)),
        (mark.crop((0, 1, wide, high - 1)), (0, 0, wide, 1)),
    ):
        if min(part.size) > 0 and part.tobytes() != part.crop(first).resize(part.size, Image.Resampling.NEAREST).tobytes():
            return False
    return True


def _all_held(words, held):
    """Each of the printed words stands in `held` as often. PDFium gives a word split at the end of a line as one word, with a
    marker for its hyphen: the note has it joined, without the hyphen or with it, or in its two parts."""
    from .pdf_text import _HYPHEN_MARKER as marker

    left = held.copy()
    for word in sorted(words, key=lambda word: marker.search(word) is not None):      # a joined word takes what the others leave
        for form in ([marker.sub("", word)], [marker.sub("-", word)], marker.sub("- ", word).split()):
            if all(left[part] >= count for part, count in Counter(form).items()):
                left.subtract(form)
                break
        else:
            return False
    return bool(words)


def only_text(admission, items, unread):
    """Which of the pictures `unread` of a PDF are only text of the note: the layout model called lines of text a picture, and
    nothing of it is unread. Each word printed there stands as often in the text and tables that lie on the place and has no sign of
    private use (an icon of a font); no image, shading, form, annotation or letter that is itself a drawing (Type 3) lies on the place; and
    without its letters the place is plain. A picture that cannot be checked is not among them."""
    import pypdfium2
    from pypdfium2 import raw
    from .pdf_geometry import _IDENTITY, MAX_OBJECTS, InspectionLimit, _bounds, area, overlap
    from .pdf_text import _pdfium_lock

    asked, written, found = defaultdict(list), defaultdict(list), set()
    for slot in admission.pictures:
        if slot["picture"] in unread and slot["route"] in ("text", "mixed"):
            asked[slot["page"]].append(slot)
    if not asked:
        return found
    for item in items:
        if item["kind"] != "picture":
            place = item["location"]
            cells = [cell["text"] for row in item.get("rows", ()) for cell in row if cell]
            words = Counter(word for text in (item.get("text") or "", *cells) for word in text.split())
            parts = defaultdict(list)
            for part in (place, *place.get("regions", ()), *place.get("members", ())):
                parts[part.get("page")].append(part)
            for number, here in parts.items():
                written[number].append((here, words))
    with _pdfium_lock, pypdfium2.PdfDocument(admission.wire) as pdf:
        for number, slots in asked.items():
            page, size = admission.facts["pages"][number - 1], c_size_t()
            try:
                with closing(pdf[number - 1]) as original:
                    count = raw.FPDFPage_CountObjects(original)
                    if count > MAX_OBJECTS:
                        continue
                    letters, marks, places = [], _annotation_boxes(original), []
                    for item in [raw.FPDFPage_GetObject(original, index) for index in range(count)]:
                        kind = raw.FPDFPageObj_GetType(item)
                        if kind == raw.FPDF_PAGEOBJ_TEXT:
                            letters.append(item)
                        if kind != raw.FPDF_PAGEOBJ_PATH and not (
                            kind == raw.FPDF_PAGEOBJ_TEXT
                            and raw.FPDFFont_GetFontData(raw.FPDFTextObj_GetFont(item), None, 0, size) and size.value
                        ):
                            marks.append(_bounds(item, _IDENTITY))
                    with closing(original.get_textpage()) as text:
                        for slot in slots:
                            box = _pdf_box(slot, page["height"])
                            own = _own_box(page, box)
                            printed = text.get_text_bounded(*own)
                            held = sum((words for parts, words in written[number] if any(
                                not part.get("bbox") or area(overlap(box, _pdf_box(part, page["height"]))) > 0 for part in parts
                            )), Counter())
                            if (_all_held(printed.split(), held) and not any(unicodedata.category(sign) == "Co" for sign in printed)
                                    and not any(area(overlap(own, mark)) > 0 for mark in marks)):
                                places.append((slot["picture"], box))
                    for item in letters if places else ():      # from the copy in memory
                        if raw.FPDFPage_RemoveObject(original, item):
                            raw.FPDFPageObj_Destroy(item)
                    for picture, (left, bottom, right, top) in places:
                        with closing(original.render(
                            scale=min(4, 2048 / max(right - left, top - bottom)), draw_annots=False,
                            crop=[max(0, side) for side in (left, bottom, page["width"] - right, page["height"] - top)],
                        )) as seen:
                            if _plain(seen.to_pil().convert("RGB")):
                                found.add(picture)
            except InspectionLimit, pypdfium2.PdfiumError, ValueError:      # ValueError: a place too thin to be drawn
                continue
    return found


def _source_pdf_crop(admission, slot):
    """Cross-check a candidate region against original PDFium objects before reading its pixels."""
    import pypdfium2
    from PIL import Image
    from .pdf_text import _png, _pdfium_lock
    from .pdf_geometry import page_objects, area, overlap, InspectionLimit

    page = admission.facts["pages"][slot["page"] - 1]
    if slot["route"] not in ("mixed", "scan"):
        return None
    box = slot["bbox"]
    height = page["height"]
    top, bottom = (
        (box["t"], box["b"])
        if box["coord_origin"] == "TOPLEFT"
        else (height - box["t"], height - box["b"])
    )
    # The picture is cut from the page as it is seen; its objects are looked up where the file places them.
    region = _own_box(page, _pdf_box(slot, height))
    with (
        _pdfium_lock,
        pypdfium2.PdfDocument(admission.wire) as pdf,
        closing(pdf[slot["page"] - 1]) as original,
    ):
        try:
            objects = page_objects(original)
        except InspectionLimit:
            return None
        visuals = objects.rasters + objects.vectors
        # A whole-page scan can contain one original scanned image. For a figure,
        # require a physically overlapping native raster or vector of comparable size.
        supported = any(
            area(overlap(region, obj)) >= 0.5 * min(area(region), area(obj))
            and 0.01 * area(region) <= area(obj)
            for obj in visuals
        )
        if not supported:
            return None
        png, w, h = _png(original, slot["page"])
    rect = (
        max(0, math.floor(box["l"] * w / page["width"])),
        max(0, math.floor(top * h / height)),
        min(w, math.ceil(box["r"] * w / page["width"])),
        min(h, math.ceil(bottom * h / height)),
    )
    if rect[0] >= rect[2] or rect[1] >= rect[3]:
        return None
    with Image.open(io.BytesIO(png)) as raster:
        cropped = io.BytesIO()
        raster.crop(rect).save(cropped, format="PNG")
    return cropped.getvalue()


def _local_visual_endpoint(endpoint):
    """A live comparison uses the local allowlisting relay; captures use the same boundary."""
    try:
        url = urlsplit(endpoint)
        return (
            url.scheme in {"http", "https"}
            and url.username is None
            and url.password is None
            and (url.hostname == "localhost" or ip_address(url.hostname).is_loopback)
        )
    except ValueError, TypeError:
        return False


def read_office_slots(admission, kind, roles, digest, verify, event, default=False):
    from .. import pptx_reader, sheet_reader, vision_trace

    # The loopback-relay hold belongs to a trial-listed digest; the default route sends a picture only where the
    # page job's egress rules let it go (SPEC-090).
    if not default and roles.page_role is not None and not _local_visual_endpoint(
        roles.page_role.endpoint
    ):
        reason = "comparison_office_visual_relay_required"
        unread = {}
        for slot in admission.pictures:
            slot["outcome"] = reason
            unread[slot["picture"]] = reason
        event(
            9,
            "DOCLING_OFFICE_VISUAL_HELD",
            reason=reason,
            slots=len(admission.pictures),
        )
        return {}, unread, []

    ledger = []
    active_picture = None

    def on_event(importance, block, **facts):
        nonlocal active_picture
        if (
            block in {"PICTURE_FOUND", "PPTX_PICTURE_DECIDED", "XLSX_PICTURE_DECIDED"}
            and "picture" in facts
        ):
            active_picture = facts["picture"]
        event(importance, block, **facts)

    class Checked:
        def __getattr__(self, name):
            return getattr(visual_input, name)

        def read_visual(
            self, unit, ordinal, picture, native_text, session, trace, **options
        ):
            key = {"pptx": "slide", "xlsx": "sheet"}.get(kind, "picture")
            choices = [
                slot
                for slot in admission.pictures
                if slot[key] == ordinal
                and slot["normalized_sha256"] == sha(picture.data)
                and slot["raw_sha256"] == picture.source_key
            ]
            if active_picture is not None:
                choices = [
                    slot for slot in choices if slot["picture"] == active_picture
                ]
            if not choices:
                if admission.unchecked:
                    # Part 10: a picture with no slot is not read; the reader notes the refusal itself.
                    return visual_input.VisualRefusal("visual_unread")
                hold("visual_slot_ownership")
            choice = choices[0]
            send = options.get("send_native_context", False)
            record = dict(
                occurrence=choice["occurrence"],
                picture=choice["picture"],
                ordinal=ordinal,
                raw_sha256=choice["raw_sha256"],
                normalized_sha256=sha(picture.data),
                mime=picture.media_type,
                context_sha256=sha((native_text if send else "").encode()),
                mode=options["mode"],
                language=options.get("language"),
                model=roles.page,
                provider=roles.page_role.provider,
            )
            verify()
            with vision_trace.slot(choice):
                result = visual_input.read_visual(
                    unit, ordinal, picture, native_text, session, trace, **options
                )
            record["outcome"] = getattr(result, "reason", "read")
            ledger.append(record)
            return result

    checked = Checked()
    if kind == "docx":
        readings, unread, _ = docx._read_pictures(
            admission.native, digest, on_event, checked, roles,
            set(admission.past_limit.values()) - {slot["picture"] for slot in admission.pictures},
        )
    elif kind == "pptx":
        readings, unread = pptx_reader._read_pictures(
            admission.native, admission.book.package, roles, digest, checked, on_event
        )
    elif kind == "xlsx":
        readings, unread = sheet_reader._read_pictures(
            admission.native, admission.book, roles, digest, checked, on_event
        )
    else:
        readings, unread = {}, {}
        # A worker image cannot by itself authorize a model call. Derive the region
        # from original PDF coordinates and rasterize only the owned bounded crop.
        session = visual_input.open_visual_session(roles, digest)
        for slot in admission.pictures:
            ordinal = slot["picture"]
            mode = "scan" if slot["route"] == "scan" else "mixed"
            refusal = session.admit("picture", ordinal, mode)
            if refusal:
                unread[ordinal] = refusal.reason
                continue
            raw = _source_pdf_crop(admission, slot)
            if raw is None:
                unread[ordinal] = "region_geometry_unsupported"
                continue
            picture = visual_input.normalize_picture(raw, "image/png", session=session)
            if not isinstance(picture, visual_input.NormalizedPicture):
                unread[ordinal] = picture.reason
                continue
            slot.update(raw_sha256=sha(raw), normalized_sha256=sha(picture.data))
            response = checked.read_visual(
                "picture",
                ordinal,
                picture,
                "",
                session,
                event,
                mode=mode,
                language=roles.visual_language,
            )
            if isinstance(response, visual_input.VisualRefusal):
                unread[ordinal] = response.reason
            else:
                readings[ordinal] = response.text
        session.summarize(event)
    for slot in admission.pictures:
        slot["outcome"] = (
            "read"
            if slot["picture"] in readings
            else unread.get(slot["picture"], "not_issued")
        )
    return readings, unread, ledger


def keep_one_reading(items, kind, admission, granite=None, *, readings=None, decisions=None):
    """Select the local reader on a full-page PDF scan and align its lines with the accepted transcription.

    The page image stays an asset. Its text becomes separate records so that only verified local
    matches inherit a region. The local fallback keeps the existing proposal remapping.
    """
    from . import scan_merge
    if kind != "pdf":
        return items, {}, None
    outcomes = {slot["picture"]: slot.get("outcome") for slot in admission.pictures}
    scans = {
        item["location"]["page"]: item
        for item in items
        if item["kind"] == "picture" and item["id"].startswith("full-page-scan:")
    }
    if not scans:
        return items, {}, None
    read = {
        page: item["id"]
        for page, item in scans.items()
        if outcomes.get(item["location"].get("picture")) == "read"
    }
    local = {page: reading for page, reading in (granite or {}).items() if page in scans and page not in read}
    kept, replaced = [], {}
    # The image and any independently placed figure keep their own records.
    by_page = {page: [] for page in read
               if (readings or {}).get(scans[page]["location"]["picture"], "").strip()}
    for item in items:
        page = item["location"].get("page")
        if item["kind"] != "picture" and page in by_page:
            by_page[page].append(item)
    for item in items:
        page = item["location"].get("page")
        if item["kind"] != "picture" and page in local:
            replaced[item["id"]] = list(local[page].ids)
        elif item["kind"] != "picture" and page in by_page:
            continue
        elif item is scans.get(page) and page in by_page:
            number = item["location"]["picture"]
            text = readings[number]
            kept.append(dict(item, location=dict(item["location"], scan_asset=True)))
            facts = []
            kept.extend(scan_merge.reconcile(by_page[page], text, {"page": page, "picture": number},
                                             item["id"], "ocr", facts))
            if decisions is not None:
                decisions[page] = facts[0]
        else:
            kept.append(item)
            if item is scans.get(page) and page in local:
                kept.extend(local[page].items)
    # SPEC-117 part 4: a full-page scan that no reader gave any text says so. The label is made from the page alone, so
    # a second call (after a Granite failure) sets the same words.
    by_number = scans_by_number(kept)
    for number in scans_without_text(kept, admission) | turned_scans(by_number, admission, local):
        scan = by_number[number]
        scan["text"] = unread_scan_label(scan["location"]["page"], admission)
        if scan.get("left_out"):
            scan["text"] += f" ({not_kept_words(scan['location']['page'])})"
    facts = {"pages": len(read), "items": len(replaced), "unread": len(scans) - len(read) - len(local)}
    if granite is not None:
        facts["local"] = len(local)
    return kept, replaced, facts


def _has_text(item):
    return bool(item.get("rows")) if item["kind"] == "table" else bool(str(item.get("text", "")).strip())


def scans_by_number(items):
    """The full-page scans of a PDF's items by their picture number (the slot's `picture`)."""
    return {
        item["location"]["picture"]: item
        for item in items
        if item["kind"] == "picture" and str(item["id"]).startswith("full-page-scan:") and "picture" in item["location"]
    }


def scans_without_text(items, admission):
    """SPEC-117 part 4: the picture numbers of the full-page scans whose page ends with no text item from any reader
    (the OCR, the page model, Granite). A scan the page model read stands for its page's text."""
    outcomes = {slot["picture"]: slot.get("outcome") for slot in admission.pictures}
    with_text = {item["location"].get("page") for item in items if item["kind"] != "picture" and _has_text(item)}
    return {
        number
        for number, scan in scans_by_number(items).items()
        if outcomes.get(number) != "read" and scan["location"].get("page") not in with_text
    }


def turned_scans(scans, admission, local=None):
    """The picture numbers of the scans that stand turned and that no other reader has read."""
    outcomes = {slot["picture"]: slot.get("outcome") for slot in admission.pictures}
    return {number for number, scan in scans.items() if scan["location"]["page"] in getattr(admission, "turned", ())
            and scan["location"]["page"] not in (local or {}) and outcomes.get(number) != "read"}


def unread_scan_label(page, admission):
    """The picture's label for a scan from which no text could be read, with the size it was read at when the page was
    scaled (the factor as a whole percent, half up)."""
    label = (f"Most of the text on the scan on page {page} stands turned, and was not read." if page in getattr(admission, "turned", ())
             else f"Text was recognised on the scan on page {page}, but it could not be placed in this note."
             if page in getattr(admission, "recognised", ()) else f"No text could be read from the scan on page {page}.")
    for entry in getattr(admission, "scaled", ()):
        if entry["page"] == page:
            percent = min(99, (round(entry["factor"] * 1000) + 5) // 10)
            label += f" The page was read at {percent} % of its size."
    return label


def _clamp(value, high):
    return min(max(value, 0.0), float(high))


def to_original_points(admission, records, metrics):
    """SPEC-117 part 2: the boxes of the records, the slots, the pictures left out for a table and the worker's metrics, in
    the copy's points, become the original's for each scaled page: every coordinate times the ratio of the original's size
    to the copy's on its own axis, clamped to the original page, and every `page_width` and `page_height` the original's. A
    box object is mapped once, whoever shares it (a picture item and its slot do). Page numbers do not change."""
    ratios = {
        entry["page"]: (entry["width"] / entry["copy_width"], entry["height"] / entry["copy_height"],
                        entry["width"], entry["height"])
        for entry in getattr(admission, "scaled", ())
    }
    if not ratios:
        return
    seen = set()

    def box(value, page):
        if not isinstance(value, dict) or id(value) in seen or page not in ratios:
            return
        seen.add(id(value))
        wr, hr, width, height = ratios[page]
        for key in ("l", "r"):
            if isinstance(value.get(key), (int, float)):
                value[key] = _clamp(value[key] * wr, width)
        for key in ("t", "b"):
            if isinstance(value.get(key), (int, float)):
                value[key] = _clamp(value[key] * hr, height)

    def place(location, page=None):
        # Each region and member carries its own page: an item that starts on a page not scaled can go on to one that is.
        if not isinstance(location, dict) or id(location) in seen:
            return
        seen.add(id(location))
        page = location.get("page", page)
        if page in ratios:
            box(location.get("bbox"), page)
            if "page_width" in location:
                location["page_width"] = ratios[page][2]
            if "page_height" in location:
                location["page_height"] = ratios[page][3]
        for region in location.get("regions", ()):
            place(region, page)
        for member in location.get("members", ()):
            place(member, page)

    for record in records:
        place(record["location"])
    for slot in (*admission.pictures, *getattr(admission, "in_tables", ())):
        box(slot.get("bbox"), slot.get("page"))
    for key in ("ocr_regions", "losses"):
        for entry in metrics.get(key, ()):
            place(entry)


def render_office(items, kind, admission, readings, directory):
    from . import docling_comparison as cmp
    from ..markdown_escape import escape_inline, escape_block

    blocks, assets = {}, {}
    first = set()
    for item in items:
        original = item.get("_pieces")
        if original:
            chunks = []
            markers = []
            for piece in original:
                if isinstance(piece, str):
                    chunks.append(escape_inline(piece))
                else:
                    number = piece["location"]["picture"]
                    marker = cmp._picture(piece, f"Picture {number}", assets, directory)
                    markers.append(marker)
                    chunks.append(marker)
                    if number in readings and number not in first:
                        first.add(number)
                        chunks.append(" " + escape_inline(readings[number]) + " ")
            blocks[item["id"]] = "".join(chunks).strip()
            raw_block = blocks[item["id"]].encode()
            cursor = 0
            for marker, slot in zip(
                markers, item["location"]["placements"], strict=True
            ):
                start = raw_block.index(marker.encode(), cursor)
                cursor = start + len(marker.encode())
                slot["relative_start_byte"], slot["relative_end_byte"] = start, cursor
        elif item["kind"] == "picture":
            n = item["location"].get("picture")
            text = item.get("text", f"Picture {n}" if n else "Picture")
            block = cmp._picture(item, text, assets, directory)
            if n is not None and n in readings and n not in first and not item["location"].get("scan_asset"):
                first.add(n)
                block += "\n\n" + escape_block(readings[n])
            blocks[item["id"]] = block
    body, records, extra = cmp.render(items, directory, office_blocks=blocks)
    raw = body.encode()
    for record in records:
        loc = record["location"]
        if kind == "docx":
            for slot in loc.get("placements", []):
                slot["start_byte"] = record["start_byte"] + slot["relative_start_byte"]
                slot["end_byte"] = record["start_byte"] + slot["relative_end_byte"]
        if kind in ("pptx", "xlsx"):
            k = "slide" if kind == "pptx" else "sheet"
            if k in loc:
                record["headings"] = [f"{k} {loc[k]}", *record["headings"]]
        if kind == "xlsx" and record["kind"] == "table" and "cells" in loc:
            start = record["start_byte"]
            block = raw[start : record["end_byte"]]
            values = iter(
                re.finditer(
                    rb"<(?:td|th)(?: [^>]*)?>(.*?)</(?:td|th)>", block, re.DOTALL
                )
            )
            owner_offsets = {}
            for cell in loc["cells"]:
                address, owner = cell["address"], cell["owner"]
                if owner == address:
                    value = next(values, None)
                    if value is None:
                        hold("sheet_display_ranges")
                    owner_offsets[owner] = (
                        start + value.start(1),
                        start + value.end(1),
                    )
                cell["start_byte"], cell["end_byte"] = owner_offsets[owner]
            if next(values, None) is not None:
                hold("sheet_display_ranges")
    return body, records, assets | extra
