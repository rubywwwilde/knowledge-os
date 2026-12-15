"""Source-bound admission and ownership for the isolated PDF and Office trial."""

import base64
from collections import defaultdict, deque
from contextlib import closing
from dataclasses import dataclass, field
import hashlib
import io
from ipaddress import ip_address
import math
import posixpath
import re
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
        if not 1 <= len(document) <= 128:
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

    A part that is not PNG or JPEG is `picture_unsupported`; a distinct part past `MAX_DECODES` is `picture_limit`.
    A part whose `media_check` fails is left alone, so that it stays a hold (`picture_input_limit`)."""
    drop, kept = {}, set()
    for part in order:
        if part in drop or part in kept or package.media_check(part):
            continue
        if not _supported_picture(overrides, defaults, part):
            drop[part] = "picture_unsupported"
        elif len(kept) >= visual_input.MAX_DECODES:
            drop[part] = "picture_limit"
        else:
            kept.add(part)
    for reason in drop.values():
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
        _prune_native(admission, admission.drop)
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
            if role == "image":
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
                parts[part] = (
                    etree.tostring(root, encoding="utf-8")
                    if kind in {"docx", "xlsx"} and role == "officeDocument"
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
                if target in admission.drop:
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
            admission.facts = pdf_geometry(source)
        except pypdfium2.PdfiumError as error:
            reason = "encrypted_pdf" if error.err_code == raw.FPDF_ERR_PASSWORD else "malformed_pdf"
            raise pdf_text.PdfReadError(reason) from error
        admission.native = pdf_text.extract_text(source, event, layer_only=True)
        admission.wire = source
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


def _word_items(admission, reply):
    texts = iter([i for i in reply["items"] if i["kind"] != "picture"])
    pics = [i for i in reply["items"] if i["kind"] == "picture"]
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


def _unchecked_reconcile(admission, kind, source, items):
    """Docling's items as they come: its order, text and own locations. Only the picture slots are matched."""
    from .docling_comparison import _slide_notes

    if kind == "pptx":
        items = _slide_notes(source, items)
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
    return items, {}


def reconcile(admission, kind, source, reply):
    from .docling_comparison import _slide_notes

    items = reply["items"]
    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)) or any(
        not isinstance(item.get("location"), dict) for item in items
    ):
        hold("item_ownership")
    if admission.unchecked and kind != "pdf":
        return _unchecked_reconcile(admission, kind, source, items)
    if kind == "docx":
        return _word_items(admission, reply)
    if kind == "xlsx":
        return _sheet_items(admission, items), {}
    if kind == "pptx":
        return _slides(admission, _slide_notes(source, items)), {}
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
        if item["kind"] == "picture":
            slot = dict(
                page=number,
                bbox=dict(box),
                occurrence=len(admission.pictures) + 1,
                picture=len(admission.pictures) + 1,
            )
            # OCR/layout provided a physical region. A crop is eligible only when the
            # independent native layer classifies that page as containing visual material.
            slot["route"] = admission.native.native_pages[number - 1].route
            admission.pictures.append(slot)
            loc.update(slot)
    return items, {}


def _source_pdf_crop(admission, slot):
    """Cross-check a candidate region against original PDFium objects before reading its pixels."""
    import pypdfium2
    from PIL import Image
    from .pdf_text import _png, _pdfium_lock
    from .pdf_geometry import page_objects, area, overlap, InspectionLimit

    page = admission.facts["pages"][slot["page"] - 1]
    if (
        page["rotation"]
        or page["box"][:2] != [0, 0]
        or slot["route"] not in ("mixed", "scan")
    ):
        return None
    box = slot["bbox"]
    height = page["height"]
    top, bottom = (
        (box["t"], box["b"])
        if box["coord_origin"] == "TOPLEFT"
        else (height - box["t"], height - box["b"])
    )
    region = (box["l"], height - bottom, box["r"], height - top)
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
    from .. import pptx_reader, sheet_reader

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
            result = visual_input.read_visual(
                unit, ordinal, picture, native_text, session, trace, **options
            )
            record["outcome"] = getattr(result, "reason", "read")
            ledger.append(record)
            return result

    checked = Checked()
    if kind == "docx":
        readings, unread, _ = docx._read_pictures(
            admission.native, digest, on_event, checked, roles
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


def keep_one_reading(items, kind, admission, granite=None):
    """SPEC-090 amendment 2 (DEC-086): on a PDF, a full-page scan whose picture the page model read stands for its
    page, and the page's other items, all made by OCR, leave the body. Returns the kept items, each left-out id mapped
    to the id of its page's scan (a chunk proposal names the scan instead), and the counts of the log line, or None
    when the file has no full-page scan.

    SPEC-115: `granite` is `{page: PageReading}` of the scans a local model read (an empty dict when the route is on
    and read none; None when it is off). Such a page loses its OCR items the same way, and its label, items and list
    of uncertain words follow its scan; each left-out id is then mapped to the list of the page's Granite item ids,
    and the counts gain `local`. A page the page model read is never taken from Granite."""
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
    for item in items:
        page = item["location"].get("page")
        if item["kind"] != "picture" and (page in read or page in local):
            replaced[item["id"]] = read[page] if page in read else list(local[page].ids)
        else:
            kept.append(item)
            if item["kind"] == "picture" and item["id"].startswith("full-page-scan:") and page in local:
                kept.extend(local[page].items)
    facts = {"pages": len(read), "items": len(replaced), "unread": len(scans) - len(read) - len(local)}
    if granite is not None:
        facts["local"] = len(local)
    return kept, replaced, facts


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
            if n is not None and n in readings and n not in first:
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
