"""Convert verified bytes in the isolated T-325 Docling interpreter."""

import base64
import hashlib
import io
import json
import math
import os
import re
import resource
import sys
import tempfile
from collections import defaultdict
from contextlib import closing
from ctypes import c_double
from functools import lru_cache
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path
from threading import Lock

INPUT_LIMIT = 50 * 1024**2
OUTPUT_LIMIT = 48 * 1024**2
IMAGE_LIMIT = 24 * 1024**2
ITEM_LIMIT = 8192
# A PDF's own limits: its pages are read in windows, so its length and size are bounded by time and by the reply.
PDF_ITEM_LIMIT = 16384
PAGE_LIMIT = 600
OTHER_PAGE_LIMIT = 128
# Without the host's raster guard a PDF is read in windows of this many pages, as it always was.
DEFAULT_WINDOW = 128
PAGE_BATCH = 2
CELL_LIMIT = 100_000
MAX_TOKENS = 512
FORMATS = {"pdf", "docx", "pptx", "xlsx", "html"}
# SPEC-121 part 1.4: the one line before the lines of a table the table model left out. The host (`docling_image_trial`)
# holds the same words for the image route, which makes the line there; a test keeps the two equal.
TABLE_TEXT_LABEL = "Lines read inside the table above that could not be placed in its cells:"


RENDER_LANE = Lock()


class WorkerError(Exception):
    """A content-free reason for rejecting a comparison attempt."""


def fingerprint(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def required_file(path, reason):
    if not path.is_file():
        raise WorkerError(reason)
    return path


def local_snapshot(repo, ref):
    cache = os.environ.get("HF_HUB_CACHE")
    if not cache:
        raise WorkerError("model-cache-unconfigured")
    repo = Path(cache) / f"models--{repo}"
    revision = required_file(repo / "refs" / ref, "model-snapshot-unavailable").read_text().strip()
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise WorkerError("model-revision-invalid")
    return repo / "snapshots" / revision


# The RapidOCR models, in the `rapidocr` package's own folder. SPEC-090 amendment 2 (DEC-086): the Cyrillic recognizer
# of rapidocr 3.10.0 reads Russian, Kazakh and Latin text, where the earlier Chinese one read no Cyrillic letter, and
# the orientation classifier is off, since it turned ordinary Cyrillic lines by 180 degrees.
OCR_MODELS = {
    "det_model_path": "PP-OCRv6_det_small.onnx",
    "cls_model_path": "ch_ppocr_mobile_v2.0_cls_mobile.onnx",
    "rec_model_path": "cyrillic_PP-OCRv5_rec_mobile.onnx",
}
OCR_ORIENTATION_CLASSIFIER = False


def pdf_options(artifacts, versions):
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.pipeline_options import (
        PdfPipelineOptions,
        RapidOcrOptions,
        TableFormerMode,
        TableStructureOptions,
    )
    from docling.document_converter import PdfFormatOption

    layout_name = "docling-project--docling-layout-heron"
    table_name = "docling-project--docling-models"
    layout = local_snapshot(layout_name, "main")
    tables = local_snapshot(table_name, "v2.3.0")
    (artifacts / layout_name).symlink_to(layout, target_is_directory=True)
    (artifacts / table_name).symlink_to(tables, target_is_directory=True)
    table_artifacts = tables / "model_artifacts/tableformer/accurate"
    weight_paths = {
        "layout": layout / "model.safetensors",
        "layout_config": layout / "config.json",
        "layout_preprocessor": layout / "preprocessor_config.json",
        "table": table_artifacts / "tableformer_accurate.safetensors",
        "table_config": table_artifacts / "tm_config.json",
    }
    ocr_directory = files("rapidocr") / "models"
    ocr_paths = {key: Path(str(ocr_directory / value)) for key, value in OCR_MODELS.items()}
    versions.update({
        "docling-parse": version("docling-parse"),
        "onnxruntime": version("onnxruntime"),
        "rapidocr": version("rapidocr"),
        "layout_revision": layout.name,
        "table_revision": tables.name,
        "pdf_artifact_sha256": {
            key: fingerprint(required_file(path, "model-weights-unavailable"))
            for key, path in (weight_paths | ocr_paths).items()
        },
    })
    return PdfFormatOption(pipeline_options=PdfPipelineOptions(
        artifacts_path=artifacts,
        enable_remote_services=False,
        allow_external_plugins=False,
        do_ocr=True,
        ocr_options=RapidOcrOptions(
            lang=["chinese"],
            backend="onnxruntime",
            bitmap_area_threshold=0.02,
            force_full_page_ocr=False,
            use_cls=OCR_ORIENTATION_CLASSIFIER,
            **{key: str(path) for key, path in ocr_paths.items()},
        ),
        do_table_structure=True,
        table_structure_options=TableStructureOptions(
            mode=TableFormerMode.ACCURATE, do_cell_matching=True,
        ),
        do_picture_description=False,
        # Amendment 10, part 9: keep no page image of its own. A scanned page's picture is
        # rendered after conversion (scan_png), one page at a time, so the worker does not
        # hold every page's image to the end. At most PAGE_BATCH pages are in one stage's
        # batch, and each queue holds at most PAGE_BATCH pages. The worker also converts a
        # PDF in windows of pages (convert_pdf_windows).
        generate_page_images=False,
        generate_picture_images=True,
        generate_parsed_pages=True,
        images_scale=2.0,
        ocr_batch_size=PAGE_BATCH,
        layout_batch_size=PAGE_BATCH,
        table_batch_size=PAGE_BATCH,
        queue_max_size=PAGE_BATCH,
        accelerator_options=AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=4),
    ))


def html_options(captions, resources):
    from docling.backend.html_backend import HTMLDocumentBackend
    from docling.datamodel.backend_options import HTMLBackendOptions
    from docling.document_converter import HTMLFormatOption
    from docling_core.types.doc import TableCell, TableData, TextItem

    class SavedHTMLBackend(HTMLDocumentBackend):
        def convert(self):
            # With browser rendering off, discard the visibility rules resolvable in saved markup.
            for tag in self.soup.find_all(True):
                if tag.name and (
                    str(tag.get("aria-hidden", "")).lower() == "true"
                    or self._has_inline_hidden_style(tag)
                ):
                    tag.decompose()
            return super().convert()

        def _load_image_data(self, src_loc):
            if re.match(r"^data:image/(?:png|jpe?g|gif|webp|bmp|tiff);base64,", src_loc, re.I):
                return super()._load_image_data(src_loc)
            return None

        def _emit_image(self, tag, doc):
            ref = super()._emit_image(tag, doc)
            source = self._get_attr_as_string(tag, "src").strip()
            if ref is None:
                return ref
            item = ref.resolve(doc)
            locator = {}
            figure = tag.find_parent("figure")
            if figure and len(figure.find_all("img", limit=2)) == 1:
                figure_captions = figure.find_all("figcaption", recursive=False, limit=2)
                if len(figure_captions) == 1:
                    text = " ".join(figure_captions[0].get_text().split())
                    attached = [caption.resolve(doc) for caption in item.captions]
                    present = [caption for caption in attached if caption.text.strip()]
                    if len(present) == 1:
                        observed = " ".join(present[0].orig.split())
                        alt = " ".join(self._get_attr_as_string(tag, "alt").split())
                        if text and observed == alt and observed != text:
                            locator["html_replace_caption"] = present[0].self_ref
                    if text and (not present or "html_replace_caption" in locator):
                        locator["html_caption"] = hashlib.sha256(text.encode()).hexdigest()
            if source.lower().startswith("data:") or locator:
                resources[ref.cref] = locator | {"html_resource": hashlib.sha256(source.encode()).hexdigest()}
            return ref

        def _handle_block(self, tag, doc):
            if tag.name == "pre":
                # The standard handler trims indentation and trailing whitespace.
                payload = tag.get_text()
                if payload:
                    item = doc.add_code(
                        parent=self.parents[self.level],
                        text=payload,
                        content_layer=self.content_layer,
                    )
                    return [item.get_ref()]
                return []
            return super()._handle_block(tag, doc)

        def _handle_heading(self, tag, doc):
            text = tag.get_text()
            refs = super()._handle_heading(tag, doc)
            for ref in refs:
                item = ref.resolve(doc)
                if isinstance(item, TextItem):
                    item.text = " ".join(text.split())
                if hasattr(item, "level"):
                    item.level = int(tag.name[1:])
            return refs

        def parse_table_data(self, element, doc, docling_table, num_rows, num_cols):
            caption = element.find("caption", recursive=False)
            if caption:
                captions[docling_table.self_ref] = caption.get_text(" ", strip=True)
            # The backend has normalized explicit HTML line breaks to newline nodes by now.
            # Use the owning HTML cells for missing span and literal-content details.
            rows = [row for row in element.find_all("tr") if row.find_parent("table") is element]
            occupied = set()
            cells = []
            width = 0
            for row_index, row in enumerate(rows):
                column = 0
                for cell in row.find_all(["td", "th"], recursive=False):
                    col_span, row_span = self._get_cell_spans(cell)
                    row_span = max(1, min(row_span, len(rows) - row_index))
                    col_span = max(1, col_span)
                    while (row_index, column) in occupied:
                        column += 1
                    if column + col_span > 512 or len(occupied) + row_span * col_span > CELL_LIMIT:
                        raise WorkerError("table-cell-limit")
                    cells.append(TableCell(
                        text=cell.get_text().strip(),
                        start_row_offset_idx=row_index,
                        end_row_offset_idx=row_index + row_span,
                        start_col_offset_idx=column,
                        end_col_offset_idx=column + col_span,
                        row_span=row_span,
                        col_span=col_span,
                        column_header=cell.name == "th",
                    ))
                    occupied.update(
                        (r, c)
                        for r in range(row_index, row_index + row_span)
                        for c in range(column, column + col_span)
                    )
                    column += col_span
                    width = max(width, column)
            data = TableData(num_rows=len(rows), num_cols=width, table_cells=cells)
            docling_table.data = data
            return data

    return HTMLFormatOption(
        backend=SavedHTMLBackend,
        backend_options=HTMLBackendOptions(
            render_page=False, infer_furniture=False, add_title=False, fetch_images=True,
            enable_local_fetch=False, enable_remote_fetch=False,
        ),
    )


def table_rows(table, losses, item_id):
    height, width = table.num_rows, table.num_cols
    if height <= 0 or width <= 0:
        losses.append({"item": item_id, "reason": "empty-table"})
        return []
    if height * width > CELL_LIMIT:
        raise WorkerError("table-cell-limit")

    by_start = {}
    covered = set()
    for cell in sorted(table.table_cells, key=lambda c: (c.start_row_offset_idx, c.start_col_offset_idx)):
        row, column = cell.start_row_offset_idx, cell.start_col_offset_idx
        end_row, end_col = cell.end_row_offset_idx, cell.end_col_offset_idx
        if not (0 <= row < end_row <= height and 0 <= column < end_col <= width):
            losses.append({"item": item_id, "reason": "invalid-cell-position"})
            continue
        merged = {
            (r, c)
            for r in range(row, end_row)
            for c in range(column, end_col)
        }
        if covered.intersection(merged):
            losses.append({"item": item_id, "reason": "overlapping-cells"})
            continue
        covered.update(merged)
        by_start[(row, column)] = {
            "text": cell.text,
            "rowspan": end_row - row,
            "colspan": end_col - column,
            "header": bool(cell.column_header or cell.row_header or cell.row_section),
        }

    return [
        [
            by_start.get((row, column), {"text": "", "rowspan": 1, "colspan": 1, "header": False})
            for column in range(width)
            if (row, column) in by_start or (row, column) not in covered
        ]
        for row in range(height)
    ]


def picture_bytes(bitmap):
    if bitmap is None:
        return b""
    if bitmap.width * bitmap.height > 22_000_000:
        raise WorkerError("image-pixel-limit")
    output = io.BytesIO()
    bitmap.save(output, format="PNG")
    return output.getvalue()


def location_of(item, kind):
    if not item.prov:
        return {}
    key = {"pptx": "slide", "xlsx": "sheet"}.get(kind, "page")
    locations = [
        {key: prov.page_no, "bbox": prov.bbox.model_dump(mode="json")}
        for prov in item.prov
    ]
    first = locations[0]
    if len(locations) > 1:
        first = first | {"regions": locations}
    return first


def list_structure(item, doc):
    from docling_core.types.doc import GroupLabel, ListItem

    depth = 0
    root = None
    parent = item.parent
    while parent:
        node = parent.resolve(doc)
        depth += isinstance(node, ListItem)
        if node.label in {GroupLabel.LIST, GroupLabel.ORDERED_LIST}:
            root = node.self_ref
        parent = node.parent
    return root, depth


def enclosing_picture(item, doc):
    from docling_core.types.doc import PictureItem

    parent = item.parent
    while parent:
        node = parent.resolve(doc)
        if isinstance(node, PictureItem):
            return node.self_ref
        parent = node.parent
    return None


def rich_cell_groups(doc):
    """The `cref` of the group of every rich table cell of the document (SPEC-093, part 5): Docling moves the paragraphs of a
    cell that holds formatted runs, more than one paragraph or another block into such a group under the table, while the
    table's own rows already hold the cell's text."""
    groups = set()
    for table in doc.tables:
        for cell in table.data.table_cells:
            ref = getattr(cell, "ref", None)
            if ref is not None and getattr(ref, "cref", None):
                groups.add(ref.cref)
    return groups


def under_group(item, doc, groups):
    parent = item.parent
    while parent is not None:
        if parent.cref in groups:
            return True
        parent = parent.resolve(doc).parent
    return False


def scanned_pages(pages):
    """The numbers of the converted pages most of whose lines of text (more than half) come from the OCR: a stamp or a
    number in a text layer does not change what the page is."""
    read = {page.page_no: [cell.from_ocr for cell in page.cells if cell.text.strip()] for page in pages}
    return frozenset(number for number, lines in read.items() if sum(lines) * 2 > len(lines))


def keep_scans_apart():
    """Docling joins a text that ends in a small Latin letter with the next page's first text, and then with every
    such text of that page, into one item of the first page. A scanned page keeps its own text: Docling looks for
    texts to join in each run of pages that no scan touches, and inside each scanned page."""
    from docling.models.stages.reading_order.readingorder_model import ReadingOrderModel

    order = ReadingOrderModel.__call__

    def ordered(model, conv_res):
        scanned = scanned_pages(conv_res.pages)
        merges = type(model.ro_model).predict_merges

        def predict_merges(sorted_elements):
            found, run = {}, []
            for element in sorted_elements:
                if run and element.page_no != run[-1].page_no and {element.page_no, run[-1].page_no} & scanned:
                    found |= merges(model.ro_model, run)
                    run = []
                run.append(element)
            return found | merges(model.ro_model, run)

        model.ro_model.predict_merges = predict_merges
        return order(model, conv_res)

    ReadingOrderModel.__call__ = ordered


def note_turned_pages(tally):
    """Which way up the text of a page stands. The OCR reads the longest place on the page the other way up too. When
    that gives more letters and digits, it reads every place so; else only those it could not read. `tally` gets, for
    each page, the letters and digits of the places that read better as they stand, and of those that read better the
    other way up. Letters, not places: a few stray signs are "read" on a turned line too."""
    import numpy
    from docling.models.stages.ocr.rapid_ocr_model import RapidOcrModel
    from rapidocr import RapidOCR

    rects, read, on = RapidOcrModel.get_ocr_rects, RapidOCR.recognize_txt, [None]

    def get_ocr_rects(model, page):
        on[0] = page.page_no
        return rects(model, page)

    def recognize_txt(reader, places):
        def letters(result):
            return [sum(map(str.isalnum, text)) if score >= reader.text_score else 0
                    for text, score in zip(result.txts, result.scores)]

        def turned(numbers):
            return dict(zip(numbers, letters(read(reader, [numpy.ascontiguousarray(numpy.rot90(places[n], 2))
                                                           for n in numbers])))) if numbers else {}

        found = read(reader, places)
        stands = letters(found)
        longest = max(range(len(places)), key=lambda n: places[n].shape[1])
        other = turned([longest])
        whole = other[longest] > stands[longest]
        other |= turned([n for n in range(len(places)) if n != longest and (whole or not stands[n])])
        better = {n for n, count in other.items() if count > stands[n]}
        before = tally.get(on[0], (0, 0))
        tally[on[0]] = (before[0] + sum(count for n, count in enumerate(stands) if n not in better),
                        before[1] + sum(other[n] for n in better))
        return found

    RapidOcrModel.get_ocr_rects, RapidOCR.recognize_txt = get_ocr_rects, recognize_txt


def give_flat_lines_their_height():
    """Docling takes a line's box from its upper left and lower right corners. On a slanted line both can stand at one
    height (or one x). A box without area is put in no block, and the whole file is then refused. Such a line gets the
    box around all its four corners; every other line stays as it is."""
    from rapidocr import RapidOCR

    read = RapidOCR.__call__

    def called(reader, *args, **options):
        found = read(reader, *args, **options)
        for corners in found.boxes if getattr(found, "boxes", None) is not None else ():
            if corners[0][0] == corners[2][0] or corners[0][1] == corners[2][1]:
                corners[0], corners[2] = corners.min(axis=0), corners.max(axis=0)
        return found

    RapidOCR.__call__ = called


def keep_hyphens_of_numbers():
    """Docling joins the lines of a paragraph and drops the hyphen at the end of a line, as in a word divided there. No word is
    divided with a digit on either side of it (`12-` / `14` is a range, `A-` / `14` a code), between Roman numerals (`I-` / `II`)
    or after a space (`10:00 -` / `18:00`). Such lines are joined with their hyphen before Docling sees them."""
    from docling.models.stages.page_assemble.page_assemble_model import PageAssembleModel

    join = PageAssembleModel.sanitize_text

    def joined(model, lines):
        whole = []
        for line in lines:
            sign = whole[-1][-2:-1] if whole and whole[-1].endswith("-") else ""
            if sign.isspace():
                whole[-1] += " " + line
            elif sign and (sign.isdigit() or line[:1].isdigit()
                           or re.search(r"\b[IVXLCDM]+-$", whole[-1]) and re.match(r"[IVXLCDM]+\b", line)):
                whole[-1] += line
            else:
                whole.append(line)
        return join(model, whole)

    PageAssembleModel.sanitize_text = joined


def keep_only_text(doc, scanned):
    """Docling leaves running heads and page numbers out of the note. On a scanned page that holds nothing else they
    are its text."""
    from docling_core.types.doc import ContentLayer

    texts = [item for item in doc.texts if item.prov and item.text.strip()]
    held = {item.prov[0].page_no for item in [*texts, *doc.tables]
            if item.prov and item.content_layer != ContentLayer.FURNITURE}
    for item in texts:
        if item.prov[0].page_no in scanned - held:
            item.content_layer = ContentLayer.BODY


def render_items(doc, kind, captions, resources, metrics, image_total=0, table_text=None, scanned=frozenset()):
    from docling_core.types.doc import CodeItem, DocItemLabel, ListItem, PictureItem, TableItem, TextItem

    ordered_doc_items = list(doc.iterate_items(traverse_pictures=(kind == "pdf")))
    groups = rich_cell_groups(doc)
    metrics["table_cell_items"] = metrics.get("table_cell_items", 0)
    owner_by_caption = {
        caption.cref: item.self_ref
        for item, _ in ordered_doc_items
        for caption in getattr(item, "captions", [])
    }
    result = []
    titles = set()
    recorded = set()
    aliases = {}
    list_group = None
    list_identity = None

    def append_text(item):
        item_id = item.self_ref
        if item_id in recorded or not item.text.strip():
            return
        location = location_of(item, kind)
        if item_id in owner_by_caption:
            location["caption_for"] = owner_by_caption[item_id]
        elif kind == "pdf" and (picture := enclosing_picture(item, doc)):
            location["picture"] = picture
        if table_text and item_id in table_text:
            location["table_text_for"] = table_text[item_id]
        block = {"id": item_id, "kind": "paragraph", "text": item.text, "location": location}
        if isinstance(item, CodeItem):
            block["kind"] = "code"
        elif item.label in {DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER}:
            level = 1 if item.label == DocItemLabel.TITLE else getattr(item, "level", 1)
            block.update(kind="heading", level=min(6, max(1, level)))
            if item.label == DocItemLabel.TITLE:
                titles.add(item_id)
        result.append(block)
        recorded.add(item_id)

    for item, _ in ordered_doc_items:
        item_id = item.self_ref
        if item_id in owner_by_caption or item_id in recorded:
            continue
        if groups and isinstance(item, TextItem) and under_group(item, doc, groups):
            # Its text is the cell's text, which the table's rows already hold: written once (SPEC-093, part 5).
            metrics["table_cell_items"] += 1
            continue
        location = location_of(item, kind)
        if isinstance(item, ListItem) and item.text.strip():
            root, depth = list_structure(item, doc)
            page = location.get("page")
            # A list that goes on over a scanned page is one block on each page: a block has one place in the note.
            identity = (root, location.get("slide"), location.get("sheet"), page if page in scanned else None)
            if list_group is None or identity != list_identity:
                list_group = {"id": item_id, "kind": "list", "text": "", "location": location}
                list_group["location"]["members"] = []
                result.append(list_group)
                list_identity = identity
            aliases[item_id] = list_group["id"]
            indent = "  " * depth
            if list_group["text"]:
                list_group["text"] += "\n"
            list_group["text"] += indent + " ".join(item.text.splitlines())
            list_group["location"]["members"].append(location_of(item, kind) | {
                "id": item_id, "marker": item.marker, "ordered": item.enumerated,
            })
            recorded.add(item_id)
            continue
        list_group = None

        if isinstance(item, TableItem):
            rows = table_rows(item.data, metrics["losses"], item_id)
            if rows:
                result.append({"id": item_id, "kind": "table", "rows": rows, "location": location})
                recorded.add(item_id)
        elif isinstance(item, PictureItem):
            image = picture_bytes(item.get_image(doc))
            # A PDF's picture that would take the total past the limit is read on without its image: its place, page and
            # caption stay, and the loss is recorded. Other kinds hold the file as before.
            left_out = kind == "pdf" and image_total + len(image) > IMAGE_LIMIT
            if left_out:
                image = b""
            image_total += len(image)
            if image_total > IMAGE_LIMIT:
                raise WorkerError("image-byte-limit")
            resource = resources.get(item_id)
            if image or resource or left_out:
                block = {"id": item_id, "kind": "picture", "location": location}
                if image:
                    block["image"] = base64.b64encode(image).decode("ascii")
                if resource:
                    block.update(resource)
                result.append(block)
                recorded.add(item_id)
            if not image:
                reason = "image-byte-limit" if left_out else "image-unavailable"
                metrics["losses"].append({"item": item_id, "reason": reason, **location})
            if resource and "html_caption" in resource:
                metrics["losses"].append({"item": item_id, "reason": "caption-unavailable", **location})
        elif isinstance(item, TextItem):
            append_text(item)
        else:
            metrics["losses"].append({"item": item_id, "reason": "unsupported-item", **location})

        owned_captions = []
        for caption in getattr(item, "captions", []):
            append_text(caption.resolve(doc))
            if caption.cref in recorded:
                owned_captions.append(caption.cref)

        caption_text = captions.get(item_id)
        if caption_text:
            caption_id = f"{item_id}:caption"
            result.append({
                "id": caption_id, "kind": "paragraph", "text": caption_text,
                "location": location | {"supplement": "table-caption", "caption_for": item_id},
                "supplement": True,
            })
            owned_captions.append(caption_id)
        if owned_captions:
            location["caption_ids"] = owned_captions

    # Docling counts the levels of headings without the document's title: both begin at 1. The title stands above them.
    headings = [block for block in result if block["kind"] == "heading" and block["id"] not in titles]
    if titles and any(block["level"] == 1 for block in headings):
        for block in headings:
            block["level"] = min(6, block["level"] + 1)
    return result, aliases, image_total


def position_sections(items, doc, kind, source):
    from openpyxl.utils.cell import get_column_letter

    names = [
        group.name.removeprefix("sheet: ")
        for group in doc.groups
        if group.name.startswith("sheet: ")
    ] if kind == "xlsx" else []
    sheet_images = defaultdict(list)
    if kind == "xlsx":
        from openpyxl import load_workbook
        from openpyxl.drawing.spreadsheet_drawing import TwoCellAnchor
        workbook = load_workbook(io.BytesIO(source), data_only=True)
        try:
            for ordinal, name in enumerate(workbook.sheetnames, start=1):
                for image in getattr(workbook[name], "_images", []):
                    anchor = image.anchor
                    if getattr(anchor, "_from", None) is not None:
                        start = (anchor._from.col, anchor._from.row)
                        end = (anchor.to.col, anchor.to.row) if isinstance(anchor, TwoCellAnchor) else None
                        sheet_images[ordinal].append((start, end))
        finally:
            workbook.close()

    key = "sheet" if kind == "xlsx" else "slide"
    grouped = defaultdict(list)
    for item in items:
        location = item["location"]
        ordinal = location.get(key)
        if not ordinal:
            raise WorkerError("section-item-location-unavailable")
        if key == "sheet":
            location["sheet_name"] = names[ordinal - 1]
            bbox = location.get("bbox")
            if bbox:
                column, row = int(bbox["l"]), int(bbox["t"])
                location["address"] = f"{get_column_letter(column + 1)}{row + 1}"
                if item["kind"] == "picture":
                    item["text"] = f'{names[ordinal - 1]} · {location["address"]}'
                    matches = sheet_images[ordinal]
                    for index, (start, end) in enumerate(matches):
                        if start == (column, row):
                            matches.pop(index)
                            if end is not None:
                                location["end_address"] = f"{get_column_letter(end[0] + 1)}{end[1] + 1}"
                            break
                else:
                    location["end_address"] = f'{get_column_letter(int(bbox["r"]))}{int(bbox["b"])}'
                    if item["kind"] == "table":
                        item["text"] = f'{location["address"]}:{location["end_address"]}'
        grouped[ordinal].append(item)

    result = []
    for ordinal in sorted(doc.pages):
        label = names[ordinal - 1] if key == "sheet" else f"Slide {ordinal}"
        location = {key: ordinal, "supplement": f"{key}-heading"}
        if key == "sheet":
            location["sheet_name"] = label
        result.append({
            "id": f"{key}:{ordinal}", "kind": "heading", "level": 1,
            "text": label, "location": location, "supplement": True,
        })
        result.extend(grouped[ordinal])
    return result


def top_left_box(box, height):
    left, top, right, bottom = (box[key] for key in ("l", "t", "r", "b"))
    if box["coord_origin"] == "BOTTOMLEFT":
        top, bottom = height - top, height - bottom
    return left, min(top, bottom), right, max(top, bottom)


def order_columns(items, boxes, gutter):
    """Keep a column together when a gutter spans an entire horizontal band."""
    if len(items) < 4:
        return items
    by_left = sorted(items, key=lambda item: boxes[item["id"]][0])
    right_edge = boxes[by_left[0]["id"]][2]
    for index, item in enumerate(by_left[1:], start=1):
        left, _, right, _ = boxes[item["id"]]
        if left - right_edge >= gutter and 2 <= index <= len(by_left) - 2:
            left_ids = {block["id"] for block in by_left[:index]}
            first = [block for block in items if block["id"] in left_ids]
            second = [block for block in items if block["id"] not in left_ids]
            # Disjoint vertical ranges are separate blocks in the flow, not columns.
            spans = [
                (min(boxes[block["id"]][1] for block in group),
                 max(boxes[block["id"]][3] for block in group))
                for group in (first, second)
            ]
            if min(span[1] for span in spans) > max(span[0] for span in spans):
                return order_columns(first, boxes, gutter) + order_columns(second, boxes, gutter)
        right_edge = max(right_edge, right)
    return items


def order_pdf_page(items, width, height):
    """Partition at isolated wide blocks before considering column gutters."""
    boxes = {
        item["id"]: top_left_box(item["location"]["bbox"], height)
        for item in items if "bbox" in item["location"]
    }
    if len(boxes) != len(items) or not items:
        return items
    preceding = sorted(items, key=lambda item: boxes[item["id"]][1])
    owners = {item["id"]: item for item in items}
    attached = defaultdict(list)
    for item in items:
        owner = item["location"].get("caption_for")
        if owner in owners:
            attached[owner].append(item)

    separators = []
    claimed = set()
    for item in preceding:
        identity = item["id"]
        left, top, right, bottom = boxes[identity]
        if (
            item["kind"] not in {"heading", "table", "picture"}
            or right - left < width * 0.60
            or identity in claimed
        ):
            continue
        near = attached[identity].copy()
        if item["kind"] == "table" and not near:
            # A nearby heading on the same left edge can belong to the table even
            # when the reading-order model did not classify it as a caption.
            near = [
                other for other in preceding
                if other["kind"] == "heading"
                and other["id"] not in claimed
                and abs(boxes[other["id"]][0] - left) < width * 0.03
                and 0 <= top - boxes[other["id"]][3] <= height * 0.02
            ][-1:]
        block = sorted([item, *near], key=lambda part: boxes[part["id"]][1])
        keys = {part["id"] for part in block}
        top = min(boxes[key][1] for key in keys)
        bottom = max(boxes[key][3] for key in keys)
        if any(
            key not in keys and start < bottom and end > top
            for key, (_, start, _, end) in boxes.items()
        ):
            continue
        separators.append((top, bottom, block))
        claimed.update(keys)

    reading = []
    remainder = [item for item in items if item["id"] not in claimed]
    for top, _, separator in sorted(separators, key=lambda entry: entry[0]):
        band = [item for item in remainder if boxes[item["id"]][3] <= top]
        remainder = [item for item in remainder if boxes[item["id"]][3] > top]
        reading.extend(order_columns(band, boxes, width * 0.02))
        reading.extend(separator)
    reading.extend(order_columns(remainder, boxes, width * 0.02))
    return reading


def order_picture_text(items, height):
    """Place native text at the top of a padded figure crop before its reference."""
    pictures = {
        item["id"]: top_left_box(item["location"]["bbox"], height)
        for item in items if item["kind"] == "picture" and "bbox" in item["location"]
    }
    leading = defaultdict(list)
    moved = set()
    for item in items:
        location = item["location"]
        parent = location.get("picture")
        if parent not in pictures or "bbox" not in location:
            continue
        _, top, _, bottom = pictures[parent]
        _, start, _, end = top_left_box(location["bbox"], height)
        if top <= start < end <= (top + bottom) / 2:
            leading[parent].append(item)
            moved.add(item["id"])
    ordered = []
    for item in items:
        if item["id"] not in moved:
            ordered.extend(leading[item["id"]])
            ordered.append(item)
    return ordered


def _pdf_rules(page):
    from pypdfium2 import raw

    horizontal, vertical = [], []
    height = page.get_height()
    for path in page.get_objects(filter=[raw.FPDF_PAGEOBJ_PATH], max_depth=0):
        if raw.FPDFPath_CountSegments(path) != 2:
            continue
        left, bottom, right, top = path.get_bounds()
        if top - bottom <= 3.5 and right - left >= 15:
            horizontal.append((height - (top + bottom) / 2, left, right))
        elif right - left <= 3.5 and top - bottom >= 15:
            vertical.append(((left + right) / 2, height - top, height - bottom))
    return horizontal, vertical


def _ruled_header_span(cell, table, page_height, horizontal, vertical):
    """Confirm a missing horizontal rule inside one visibly enclosed header cell."""
    if (cell.start_row_offset_idx != 0 or cell.end_row_offset_idx != 1
            or cell.col_span != 1 or not cell.column_header or not cell.text.strip() or not cell.bbox):
        return False
    next_cells = [
        other for other in table.table_cells
        if other.start_row_offset_idx == 1 and other.bbox is not None and other.text.strip()
    ]
    if any(
        other.start_row_offset_idx <= 1 < other.end_row_offset_idx
        and other.start_col_offset_idx <= cell.start_col_offset_idx < other.end_col_offset_idx
        and (other.text.strip() or other.row_span != 1 or other.col_span != 1)
        for other in table.table_cells
    ) or not next_cells:
        return False
    left, top, right, bottom = top_left_box(cell.bbox.model_dump(mode="json"), page_height)
    neighbors = [top_left_box(other.bbox.model_dump(mode="json"), page_height) for other in next_cells]
    next_top = min(box[1] for box in neighbors)
    next_bottom = max(box[3] for box in neighbors)
    sides = [(x, start, end) for x, start, end in vertical if start < top and end > next_bottom]
    left_rule = max((x for x, _, _ in sides if x < left), default=None)
    right_rule = min((x for x, _, _ in sides if x > right), default=None)
    if left_rule is None or right_rule is None:
        return False

    middle = [(y, a, b) for y, a, b in horizontal if bottom < y < next_top]
    if not middle or any(a < right_rule - 3 and b > left_rule + 3 for _, a, b in middle):
        return False
    adjoining = any(
        (abs(a - right_rule) <= 3 and b > right_rule + 15)
        or (abs(b - left_rule) <= 3 and a < left_rule - 15)
        for _, a, b in middle
    )
    above = any(a <= left_rule + 3 and b >= right_rule - 3 and 0 < top - y <= 24
                for y, a, b in horizontal)
    below = any(a <= left_rule + 3 and b >= right_rule - 3 and 0 < y - next_bottom <= 24
                for y, a, b in horizontal)
    return adjoining and above and below


def repair_pdf_header_spans(doc, source, metrics):
    from pypdfium2 import PdfDocument

    if not doc.tables:
        return
    by_page = defaultdict(list)
    for item in doc.tables:
        if item.prov and item.data.num_rows >= 3:
            by_page[item.prov[0].page_no].append(item)
    corrected = []
    with PdfDocument(source) as pdf:
        for page_no, items in by_page.items():
            with closing(pdf[page_no - 1]) as page:
                horizontal, vertical = _pdf_rules(page)
                if not horizontal or not vertical:
                    continue
                for item in items:
                    table = item.data
                    for cell in list(table.table_cells):
                        if not _ruled_header_span(cell, table, page.get_height(), horizontal, vertical):
                            continue
                        table.table_cells = [
                            other for other in table.table_cells
                            if not (
                                other.start_row_offset_idx == 1
                                and other.start_col_offset_idx == cell.start_col_offset_idx
                                and other.row_span == other.col_span == 1
                                and not other.text.strip()
                            )
                        ]
                        cell.row_span = 2
                        cell.end_row_offset_idx = 2
                        corrected.append({"page": page_no, "id": item.self_ref, "row": 0,
                                          "column": cell.start_col_offset_idx, "rowspan": 2})
    metrics["ruled_header_spans"] = corrected


def _printed_sizes(page, boxes):
    """The largest size, in points of the page, of the visible letters and digits whose middle lies in each box (small capitals
    are set in a smaller size than the first letter), or of its other signs if it has none, or None. A box is in the page as it
    is seen, from its upper left corner; the page may be turned, and its box may begin elsewhere than at 0,0."""
    from pypdfium2 import raw

    x0, y0, x1, y1 = page.get_bbox()
    own = {0: lambda x, y: (x0 + x, y1 - y), 90: lambda x, y: (x0 + y, y0 + x),
           180: lambda x, y: (x1 - x, y0 + y), 270: lambda x, y: (x1 - y, y1 - x)}[page.get_rotation()]
    places = [(*map(min, *corners), *map(max, *corners)) for left, top, right, bottom in boxes
              for corners in [(own(left, top), own(right, bottom))]]
    largest = [(False, 0)] * len(boxes)      # of each box: whether the sign is a letter or a digit, and its size
    with closing(page.get_textpage()) as text:
        for index in range(raw.FPDFText_CountChars(text)):
            code, sides, matrix = raw.FPDFText_GetUnicode(text, index), [c_double() for _ in range(4)], raw.FS_MATRIX()
            sign = chr(code) if code <= 0x10ffff else "�"
            if sign.isspace() or not raw.FPDFText_GetCharBox(text, index, *sides):
                continue
            left, right, bottom, top = (side.value for side in sides)
            x, y = (left + right) / 2, (bottom + top) / 2
            inside = [n for n, place in enumerate(places) if place[0] <= x <= place[2] and place[1] <= y <= place[3]]
            if (inside and raw.FPDFTextObj_GetTextRenderMode(raw.FPDFText_GetTextObject(text, index))
                    not in (raw.FPDF_TEXTRENDERMODE_UNKNOWN, raw.FPDF_TEXTRENDERMODE_INVISIBLE)
                    and raw.FPDFText_GetMatrix(text, index, matrix)):
                size = raw.FPDFText_GetFontSize(text, index) * math.hypot(matrix.c, matrix.d)
                for n in inside:
                    largest[n] = max(largest[n], (sign.isalnum(), size))
    return [size if size > 0 else None for _, size in largest]


def nest_pdf_headings(items, source):
    """Docling gives every heading of a PDF level 1. A heading stands under the nearest one above it that is printed larger;
    a twentieth more is still the same size. A small line right above a larger title (`APPENDIX 1`) is the beginning of that
    title and has its size. Where the size of any heading is not known (a scanned page) nothing says what that heading and
    those after it stand under, and the file keeps all its headings at level 1. A project whose title is printed smaller than
    the others looks like a part of the project before it, so a heading has others under it only where the sizes repeat: the
    lowest ones under it are printed alike and equally deep, and so are some under another heading beside it, if one is beside
    it (a line right above another heading, with nothing under it, is none)."""
    from pypdfium2 import PdfDocument

    headings = [item for item in items if item["kind"] == "heading"]
    by_page = defaultdict(list)
    for item in headings:
        if item["location"].get("bbox"):
            by_page[item["location"]["page"]].append(item)
    sizes = {}
    if by_page:
        with PdfDocument(source) as pdf:
            for number, found in by_page.items():
                with closing(pdf[number - 1]) as page:
                    boxes = [top_left_box(item["location"]["bbox"], page.get_height()) for item in found]
                    sizes.update(zip((item["id"] for item in found), _printed_sizes(page, boxes)))
    if not all(sizes.get(item["id"]) for item in headings):
        return
    printed, followed = dict(sizes), set()      # the sizes as they are; the headings with another heading right after them
    for item, after in zip(items[-2::-1], items[:0:-1]):
        if item["kind"] == after["kind"] == "heading":
            sizes[item["id"]] = max(sizes[item["id"]], sizes[after["id"]])
            followed.add(item["id"])
    size_of, chains, above = [sizes[item["id"]] for item in headings], [], ()
    for k, size in enumerate(size_of):
        while above and size_of[above[-1]] <= size * 1.05:
            above = above[:-1]
        chains.append(above)
        above = (*above, k)
    holds = set().union(*chains)
    lowest, beside = defaultdict(list), defaultdict(list)     # (how deep, the size) of the lowest headings under each; the headings under one
    for k, chain in enumerate(chains):
        if k in holds or headings[k]["id"] not in followed:
            beside[chain].append(k)
        if k not in holds:
            for upper in chain:
                lowest[upper].append((len(chain), printed[headings[k]["id"]]))

    def alike(first, second):
        return first[0] == second[0] and max(first[1], second[1]) <= min(first[1], second[1]) * 1.05

    def clear(k):
        place, *others = lowest[k]
        kin = [j for j in beside[chains[k]] if j != k]
        return all(alike(place, other) for other in others) and (not kin or any(alike(place, other) for j in kin for other in lowest[j]))

    clear_ones = {k for k in holds if clear(k)}
    for item, chain in zip(headings, chains):
        item["level"] = min(6, 1 + len(clear_ones.intersection(chain)))


def text_held_by_cells(text, texts):
    """SPEC-121 part 1.1, the text condition: the whitespace-normalized text occurs in one of the normalized texts."""
    needle = " ".join(text.split())
    return any(needle in held for held in texts)


def _share_area(first, second):
    """Whether two boxes (either origin) share some area."""
    def edges(box):
        return box.l, box.r, min(box.t, box.b), max(box.t, box.b)

    left, right, low, high = edges(first)
    other_left, other_right, other_low, other_high = edges(second)
    return min(right, other_right) - max(left, other_left) > 0 and min(high, other_high) - max(low, other_low) > 0


def recover_table_text(doc, pages):
    """SPEC-121 part 1: every text cell of a table's layout cluster that the table model left out becomes a text item right
    after its table. `pages` are Docling's converted pages (their layout clusters and table predictions). A cell is left
    out when it shares no area with a cell of the table, its text occurs in no cell of the table and no other top-level
    cluster of the page holds it. Returns `{"lines": {text ref: table ref}, "tables": [{"page", "table", "lines",
    "dropped"}]}`: a table is listed when a line was recovered or a word is still in no item (part 1.7)."""
    from collections import Counter

    from docling_core.types.doc import DocItemLabel, ProvenanceItem

    lines, tables = {}, []
    for page in pages:
        prediction = page.predictions.tablestructure
        layout = page.predictions.layout
        if prediction is None or layout is None:
            continue
        height = page.size.height
        for table in prediction.table_map.values():
            cluster = table.cluster
            cells = [c for c in cluster.cells if " ".join(c.text.split())]
            if not cells:
                continue
            boxes = [c.bbox for c in table.table_cells if c.bbox is not None]
            texts = [" ".join(c.text.split()) for c in table.table_cells]
            others = [(" ".join(c.text.split()), c.rect.to_bounding_box())
                      for other in layout.clusters if other.id != cluster.id for c in other.cells]

            # Spec 1.1 says "no other top-level cluster holds it": a cluster holds a cell here when it has a cell of equal
            # text that shares area with it (the same text elsewhere on the page does not hold this one)
            def held_elsewhere(cell):
                box = cell.rect.to_bounding_box()
                text = " ".join(cell.text.split())
                return any(held == text and _share_area(box, other) for held, other in others)

            def left_out(cell):
                box = cell.rect.to_bounding_box()
                return (not any(_share_area(box, taken) for taken in boxes)
                        and not text_held_by_cells(cell.text, texts) and not held_elsewhere(cell))

            missing = sorted((c for c in cells if left_out(c)),
                             key=lambda c: (c.rect.to_bounding_box().to_top_left_origin(height).t,
                                            c.rect.to_bounding_box().to_top_left_origin(height).l))
            top = cluster.bbox.to_bottom_left_origin(height)
            item = next((t for t in doc.tables if t.prov and t.prov[0].page_no == page.page_no
                         and abs(t.prov[0].bbox.l - top.l) < 1 and abs(t.prov[0].bbox.t - top.t) < 1), None)
            recovered = []
            if item is not None:
                anchor = item
                for cell in missing:
                    box = cell.rect.to_bounding_box().to_bottom_left_origin(height)
                    anchor = doc.insert_text(sibling=anchor, label=DocItemLabel.TEXT, text=cell.text, prov=ProvenanceItem(
                        page_no=page.page_no, bbox=box, charspan=(0, len(cell.text))))
                    lines[anchor.self_ref] = item.self_ref
                    recovered.append(cell)
            # part 1.7: the words of the cluster's cells that are in no item, as a multiset
            wanted = Counter(word for c in cells if not held_elsewhere(c) for word in c.text.split())
            wanted -= Counter(word for text in texts for word in text.split())
            wanted -= Counter(word for c in recovered for word in c.text.split())
            dropped = sum(wanted.values())
            if recovered or dropped:
                tables.append({"page": page.page_no, "table": item.self_ref if item is not None else None,
                               "lines": len(recovered), "dropped": dropped})
    return {"lines": lines, "tables": tables}


def table_text_metrics(found):
    """The reply's counts of part 1.8 for a PDF: one entry a table, each number only when above 0."""
    return [{"page": t["page"], "table": t["table"]} | {k: t[k] for k in ("lines", "dropped") if t[k]}
            for t in found["tables"]]


def add_table_text_labels(items, table_text):
    """Part 1.4 for a PDF: one generated line before the first recovered line of each table, made after `render_items`."""
    done = set()
    for item in list(items):
        table = item["location"].get("table_text_for")
        if table is None or table in done or item["id"] not in table_text:
            continue
        done.add(table)
        owner = next((i for i in items if i["id"] == table), item)
        label = {"id": f"{table}:table-text", "kind": "paragraph", "text": TABLE_TEXT_LABEL, "supplement": True,
                 "location": {"page": owner["location"]["page"], "bbox": dict(owner["location"]["bbox"]),
                              "supplement": "table-text-label", "table_text_for": table}}
        items.insert(items.index(item), label)


def is_supplement(kind, location):
    """The rule the chunker's leftovers follow (SPEC-121 part 2, written once): HybridChunker carries a heading only as
    the heading of the next chunks, can absorb a caption into a floating item, and a stand-alone picture can have no
    tokens. An item no chunk names is a supplement when it is a heading or a picture, a caption an item owns, or a text
    inside a picture."""
    return kind in {"heading", "picture"} or bool(location.get("caption_for") or location.get("picture"))


def image_supplements(doc, chunked):
    """Part 2: the references of the document's texts that no chunk names and that `is_supplement` takes."""
    from docling_core.types.doc import DocItemLabel, TextItem

    owned = {caption.cref for item, _ in doc.iterate_items(traverse_pictures=True)
             for caption in getattr(item, "captions", [])}
    marks = set()
    for item, _ in doc.iterate_items(traverse_pictures=True):
        if not isinstance(item, TextItem) or item.self_ref in chunked or not item.text.strip():
            continue
        kind = "heading" if item.label in {DocItemLabel.TITLE, DocItemLabel.SECTION_HEADER} else "paragraph"
        location = {}
        if item.self_ref in owned:
            location["caption_for"] = True
        elif picture := enclosing_picture(item, doc):
            location["picture"] = picture
        if is_supplement(kind, location):
            marks.add(item.self_ref)
    return marks


def scan_png(document, ordinal):
    """Render a scanned page at scale 2 with PDFium, in the render lane, and encode it.

    The preflight reserved this render as the page's scale-2 slot, so it is not charged again.
    The next scan starts only after this image is encoded and closed.
    """
    import math

    raw = os.environ.get("T327_RASTER_GUARD")
    with RENDER_LANE, closing(document[ordinal - 1]) as page:
        width, height = page.get_size()
        if raw:
            record = json.loads(raw)["pages"][ordinal - 1]
            if width != record["width"] or height != record["height"]:
                raise WorkerError("pdf-geometry-mismatch")
        if math.ceil(width * 2) * math.ceil(height * 2) > 22_000_000:
            raise WorkerError("image-pixel-limit")
        image = page.render(scale=2).to_pil()
        try:
            return picture_bytes(image.convert("RGB"))
        finally:
            image.close()


def scan_pass(result, image_total, metrics, source):
    """The per-window half of the supplements: OCR metrics and scan assets of this window."""
    import pypdfium2

    scan_assets = {}
    scans = None
    for page in result.pages:
        ordinal = page.page_no
        parsed = page.parsed_page
        if parsed is None or page.size is None:
            metrics["losses"].append({"page": ordinal, "reason": "page-provenance-unavailable"})
            continue
        ocr_cells = [cell for cell in page.cells if cell.from_ocr]
        if ocr_cells:
            metrics["ocr_pages"].append(ordinal)
        for cell in ocr_cells:
            bbox = cell.rect.to_bounding_box().model_dump(mode="json")
            metrics["ocr_regions"].append({"page": ordinal, "bbox": bbox, "text": cell.text})
        if any(cell.text.strip() and not cell.from_ocr for cell in page.cells):
            continue
        page_area = page.size.width * page.size.height
        scan = page_area and any(
            bitmap.rect.to_bounding_box().area() >= page_area * 0.70
            for bitmap in parsed.bitmap_resources
        )
        if not scan:
            continue
        if scans is None:
            scans = pypdfium2.PdfDocument(source)
        data = scan_png(scans, ordinal)
        left_out = image_total + len(data) > IMAGE_LIMIT
        if left_out:
            data = b""
            metrics["losses"].append({"page": ordinal, "reason": "image-byte-limit"})
        image_total += len(data)
        if not data and not left_out:
            metrics["losses"].append({"page": ordinal, "reason": "scan-image-unavailable"})
            continue
        if not ocr_cells:
            metrics["losses"].append({"page": ordinal, "reason": "scan-text-unavailable"})
        scan_assets[ordinal] = {
            "id": f"full-page-scan:{ordinal}", "kind": "picture",
            "text": f"Full-page scan · page {ordinal}",
            **({"image": base64.b64encode(data).decode("ascii")} if data else {}),
            "location": {
                "page": ordinal,
                "bbox": {
                    "l": 0, "t": 0, "r": page.size.width, "b": page.size.height,
                    "coord_origin": "TOPLEFT",
                },
                "supplement": "full-page-scan",
            },
            "supplement": True,
        }
    if scans is not None:
        scans.close()
    return scan_assets, image_total


def order_pdf_items(items, scan_assets, sizes, metrics):
    """The joined half of the supplements: page order over the items of every window.

    The label and the lines of a table the table model left out (SPEC-121 part 1.5) are not ordered: the page is ordered
    as it always was, without them, and they follow their table in the ordered page."""
    tables = {item["id"] for item in items if item["kind"] == "table"}
    attached = defaultdict(list)
    by_page = defaultdict(list)
    for item in items:
        owner = item["location"].get("table_text_for")
        if owner in tables:
            attached[owner].append(item)
        else:
            by_page[item["location"].get("page", 0)].append(item)
    ordered = by_page.pop(0, [])
    metrics["docling_order"] = {}
    for ordinal in sorted(set(by_page) | set(scan_assets)):
        page_items = by_page[ordinal]
        width, height = sizes[ordinal]
        corrected = order_pdf_page(page_items, width, height)
        corrected = order_picture_text(corrected, height)
        if corrected != page_items:
            metrics["docling_order"][str(ordinal)] = [item["id"] for item in page_items]
        if attached:
            placed = []
            for item in corrected:
                placed.append(item)
                placed.extend(attached.pop(item["id"], []))
            corrected = placed
        if ordinal in scan_assets:
            # If the scan opens with its own heading, keep the asset in that section.
            position = 1 if corrected and corrected[0]["kind"] == "heading" else 0
            corrected = corrected[:position] + [scan_assets[ordinal]] + corrected[position:]
        ordered.extend(corrected)
    return ordered


# Set only by tests/measure/docling_pdf_memory.py; called after each window's release.
WINDOW_END = None
COLLECTIONS = ("texts", "tables", "pictures", "groups", "key_value_items", "form_items")
REFERENCE = re.compile(r"#/(" + "|".join(COLLECTIONS) + r")/(\d+)")


def shifted(value, offsets):
    return REFERENCE.sub(lambda m: f"#/{m[1]}/{int(m[2]) + offsets[m[1]]}", value)


def renumber(items, aliases, chunks, metrics, offsets):
    """Give a window's references the numbers they would have in a one-pass document."""
    for item in items:
        item["id"] = shifted(item["id"], offsets)
        location = item["location"]
        for key in ("caption_for", "picture", "html_replace_caption", "table_text_for"):
            if isinstance(location.get(key), str):
                location[key] = shifted(location[key], offsets)
        if "caption_ids" in location:
            location["caption_ids"] = [shifted(ref, offsets) for ref in location["caption_ids"]]
        for member in location.get("members", []):
            member["id"] = shifted(member["id"], offsets)
    aliases = {shifted(key, offsets): shifted(value, offsets) for key, value in aliases.items()}
    chunks = [[shifted(ref, offsets) for ref in chunk] for chunk in chunks]
    for loss in metrics["losses"]:
        for key in ("item", "caption_for", "picture", "html_replace_caption"):
            if isinstance(loss.get(key), str):
                loss[key] = shifted(loss[key], offsets)
    for span in metrics.get("ruled_header_spans", []):
        span["id"] = shifted(span["id"], offsets)
    for entry in metrics.get("table_text", []):
        if isinstance(entry.get("table"), str):
            entry["table"] = shifted(entry["table"], offsets)
    return aliases, chunks


def convert_pdf_windows(converter, source, metrics, tokenizer_file):
    """Convert a PDF in windows of pages in one attempt, then join the windows' replies.

    A window's result is dropped and collected before the next starts, so no page image of one
    window is alive during the next. A PDF of one window converts exactly as in one pass.
    """
    import gc
    import pypdfium2

    guard = json.loads(os.environ["T327_RASTER_GUARD"]) if os.environ.get("T327_RASTER_GUARD") else {}
    window = guard.get("window_pages", DEFAULT_WINDOW)
    with closing(pypdfium2.PdfDocument(source)) as probe:
        pages = len(probe)
    if pages > PAGE_LIMIT:
        raise WorkerError("conversion-failure")
    offsets = dict.fromkeys(COLLECTIONS, 0)
    items, chunks, scans, sizes = [], [], {}, {}
    recovered = []
    image_total = 0
    for first in range(1, pages + 1, window):
        last = min(first + window - 1, pages)
        if RASTER_GUARD is not None:
            RASTER_GUARD.begin_window(range(first - 1, last))
        page_range = (first, last) if window < pages else None
        result = convert_document(converter, "pdf", source, page_range)
        doc = result.document
        part = {"ocr_pages": [], "ocr_regions": [], "losses": []}
        repair_pdf_header_spans(doc, source, part)
        scanned = scanned_pages(result.pages)
        keep_only_text(doc, scanned)
        recovery = recover_table_text(doc, result.pages)
        if entries := table_text_metrics(recovery):
            part["table_text"] = entries
        found, aliases, image_total = render_items(doc, "pdf", {}, {}, part, image_total, recovery["lines"], scanned)
        add_table_text_labels(found, recovery["lines"])
        assets, image_total = scan_pass(result, image_total, part, source)
        for number, record in doc.pages.items():
            sizes[number] = (record.size.width, record.size.height)
        proposals = chunk_document(doc, found, aliases, tokenizer_file)
        counts = {name: len(getattr(doc, name)) for name in COLLECTIONS}
        # SPEC-121 part 1.2: the recovered texts are numbered after every window's own texts, so no other reference
        # changes whatever the windows: here they get a name no window's numbering touches, and the last line renames them.
        counts["texts"] -= len(recovery["lines"])
        held = {ref: f"recovered:{first}:{ref.rsplit('/', 1)[1]}" for ref in recovery["lines"]}
        for item in found:
            item["id"] = held.get(item["id"], item["id"])
        proposals = [[held.get(ref, ref) for ref in chunk] for chunk in proposals]
        recovered.extend(held.values())
        aliases, proposals = renumber(found, aliases, proposals, part, offsets)
        items.extend(found)
        chunks.extend(proposals)
        scans.update(assets)
        for key in ("ocr_pages", "ocr_regions", "losses"):
            metrics[key].extend(part[key])
        metrics["table_cell_items"] = metrics.get("table_cell_items", 0) + part.get("table_cell_items", 0)
        if "ruled_header_spans" in part:
            metrics.setdefault("ruled_header_spans", []).extend(part["ruled_header_spans"])
        if "table_text" in part:
            metrics.setdefault("table_text", []).extend(part["table_text"])
        for name in COLLECTIONS:
            offsets[name] += counts[name]
        if len(items) > PDF_ITEM_LIMIT:
            raise WorkerError("item-limit")
        if len(chunks) > PDF_ITEM_LIMIT:
            raise WorkerError("chunk-limit")
        del result, doc, found, assets, aliases, proposals
        gc.collect()
        if WINDOW_END is not None:
            WINDOW_END(1 + (first - 1) // window, first, last)
        if RASTER_GUARD is not None:
            RASTER_GUARD.end_window()
    final = {name: f"#/texts/{offsets['texts'] + number}" for number, name in enumerate(recovered)}
    for item in items:
        item["id"] = final.get(item["id"], item["id"])
    chunks = [[final.get(ref, ref) for ref in chunk] for chunk in chunks]
    items = order_pdf_items(items, scans, sizes, metrics)
    nest_pdf_headings(items, source)
    return items, chunks


def chunk_document(doc, items, aliases, tokenizer_file, limit=ITEM_LIMIT):
    chunker = hybrid_chunker(tokenizer_file)
    item_ids = {item["id"] for item in items}
    chunks = []
    covered = set()
    for refs in chunk_references(doc, chunker):
        ids = list(dict.fromkeys(aliases.get(ref, ref) for ref in refs))
        ids = [item_id for item_id in ids if item_id in item_ids]
        if ids:
            chunks.append(ids)
            covered.update(ids)
        if len(chunks) > limit:
            raise WorkerError("chunk-limit")
    # HybridChunker puts headings in metadata and can absorb captions into floating items.
    # A stand-alone picture can also have no tokens.
    for item in items:
        if item["id"] not in covered and is_supplement(item["kind"], item["location"]):
            item["supplement"] = True
    return chunks


@lru_cache(maxsize=1)
def hybrid_chunker(tokenizer_file):
    from docling_core.transforms.chunker.hybrid_chunker import HybridChunker
    from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
    from transformers import PreTrainedTokenizerFast

    tokenizer = HuggingFaceTokenizer(
        tokenizer=PreTrainedTokenizerFast(tokenizer_file=str(tokenizer_file)),
        max_tokens=MAX_TOKENS,
    )
    return HybridChunker(tokenizer=tokenizer, merge_peers=True)


def chunk_references(doc, chunker):
    for chunk in chunker.chunk(dl_doc=doc):
        yield list(dict.fromkeys(item.self_ref for item in chunk.meta.doc_items))


TEXT_BLOCKS = {
    "heading_open": "heading", "paragraph_open": "paragraph", "bullet_list_open": "list",
    "ordered_list_open": "list", "table_open": "table", "fence": "code", "code_block": "code",
    "blockquote_open": "quote", "html_block": "html", "hr": "delimiter", "definition": "delimiter",
}


def markdown_blocks(source, eligible):
    """Return explicit source ownership for top-level blocks, including nested content."""
    from markdown_it import MarkdownIt

    body = source[eligible:].decode("utf-8")
    tokens = MarkdownIt("commonmark", {"inline_definitions": True}).enable("table").parse(body)
    top = [(index, token) for index, token in enumerate(tokens) if token.level == 0 and token.map is not None]
    edge_lines = {line for _, token in top for line in token.map}
    offsets = {0: eligible}
    last_line = 0
    for last_line, end in enumerate(re.compile(rb"\n").finditer(source, eligible), 1):
        if last_line in edge_lines:
            offsets[last_line] = end.end()
    offsets[last_line + 1] = len(source)
    blocks = []
    for index, token in top:
        start, end = (offsets[line] for line in token.map)
        kind = TEXT_BLOCKS.get(token.type)
        if kind is None:
            raise ValueError("unowned block type")
        block = {"kind": kind, "start_byte": start, "end_byte": end}
        if kind == "heading":
            inline = tokens[index + 1]
            title = "".join(piece.content for piece in inline.children
                            if piece.type in {"text", "code_inline", "image"})
            block.update(level=int(token.tag[1:]), title=title or inline.content)
        if kind == "code":
            block["blank_code"] = not token.content.strip()
        blocks.append(block)
    return blocks


def worker_versions():
    tokenizer_config = os.environ.get("T325_TOKENIZER")
    if not tokenizer_config:
        raise WorkerError("tokenizer-unconfigured")
    tokenizer_file = required_file(Path(tokenizer_config), "tokenizer-unavailable")
    versions = {
        name: version(name) for name in ("docling", "docling-core", "tokenizers", "transformers")
    }
    versions["tokenizer_sha256"] = fingerprint(tokenizer_file)
    versions["chunk_max_tokens"] = MAX_TOKENS
    return tokenizer_file, versions


def convert_document(converter, kind, source, page_range=None):
    from docling.datamodel.base_models import ConversionStatus
    from docling.datamodel.document import DocumentStream

    extra = {"page_range": tuple(page_range)} if page_range else {}
    result = converter.convert(
        DocumentStream(name=f"source.{kind}", stream=io.BytesIO(source)),
        max_num_pages=PAGE_LIMIT if kind == "pdf" else OTHER_PAGE_LIMIT,
        max_file_size=INPUT_LIMIT,
        raises_on_error=False,
        **extra,
    )
    # A refusal of the raster guard inside Docling's pipeline ends the attempt with its own code, even
    # when Docling caught it as a failed page or a lost picture.
    if RASTER_GUARD is not None and RASTER_GUARD.error is not None:
        raise RASTER_GUARD.error
    if result.status != ConversionStatus.SUCCESS:
        raise WorkerError("conversion-" + result.status.value.replace("_", "-"))
    return result


def docling_items(doc):
    return [item for item, _ in doc.iterate_items(traverse_pictures=True)]


def _owned_markdown(converter, source, eligible, tokenizer_file):
    from docling_core.types.doc import DoclingDocument

    blocks = markdown_blocks(source, eligible)
    docs = []
    counts = []
    signatures = []
    if len(blocks) > ITEM_LIMIT:
        raise WorkerError("item-limit")
    for block in blocks:
        payload = source[block["start_byte"]:block["end_byte"]]
        doc = convert_document(converter, "md", payload).document
        items = docling_items(doc)
        labels = {item.label.value for item in items}
        kind = block["kind"]
        if kind == "paragraph" and labels <= {"picture", "caption"} and "picture" in labels:
            kind = block["kind"] = "picture"
        block["supplement"] = kind in {"heading", "picture", "delimiter"}
        if block.pop("blank_code", False) and not items:
            block["supplement"] = True
        if kind == "html" and not items and re.fullmatch(rb"\s*<!--.*?-->\s*", payload, re.DOTALL):
            block["supplement"] = True
        if not items and not block["supplement"]:
            raise ValueError("block without Docling ownership")
        if kind == "table" and "table" not in labels:
            raise ValueError("no Docling table")
        docs.append(doc)
        counts.append(len(items))
        signatures.extend((type(item), item.label, getattr(item, "text", None)) for item in items)
        if len(signatures) > ITEM_LIMIT:
            raise WorkerError("item-limit")
    if not docs:
        return [], [], 0
    candidate = DoclingDocument.concatenate(docs)
    items = docling_items(candidate)
    if signatures != [(type(item), item.label, getattr(item, "text", None)) for item in items]:
        raise ValueError("Docling changed order during concatenation")
    ref_at = 0
    optional_labels = {"title", "section_header", "caption", "picture"}
    for block, count in zip(blocks, counts, strict=True):
        owned = items[ref_at:ref_at + count]
        block["docling_refs"] = [item.self_ref for item in owned]
        block["docling_optional_refs"] = [item.self_ref for item in owned
                                          if item.label.value in optional_labels]
        ref_at += count
    proposals = []
    for proposal in chunk_references(candidate, hybrid_chunker(tokenizer_file)):
        proposals.append(proposal)
        if len(proposals) > ITEM_LIMIT:
            raise WorkerError("chunk-limit")
    return blocks, proposals, ref_at


def extract_text(source, mode, eligible):
    from docling.datamodel.backend_options import MarkdownBackendOptions
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter, MarkdownFormatOption

    tokenizer_file, versions = worker_versions()
    options = MarkdownBackendOptions(enable_local_fetch=False, enable_remote_fetch=False, fetch_images=False)
    converter = DocumentConverter(allowed_formats=[InputFormat.MD], format_options={
        InputFormat.MD: MarkdownFormatOption(backend_options=options),
    })
    full_doc = convert_document(converter, "md", source).document
    full_items = docling_items(full_doc)
    if len(full_items) > ITEM_LIMIT:
        raise WorkerError("item-limit")
    exported = full_doc.export_to_markdown()
    losses = []
    if exported.encode("utf-8") != source:
        losses.append("docling_serialization_changed")
    if [len(run) for run in re.findall(rb"_{11,}", source)] != [
        len(run) for run in re.findall(r"_{11,}", exported)
    ] and re.search(rb"_{11,}", source):
        losses.append("docling_underscore_run_shortened")
    blocks, proposals, count, reason = [], [], 0, None
    if mode == "markdown" and eligible < len(source):
        try:
            blocks, proposals, count = _owned_markdown(converter, source, eligible, tokenizer_file)
        except ValueError:
            reason = "comparison_text_ownership_invalid"
    return {
        "items": blocks, "chunks": proposals, "versions": versions,
        "metrics": {"parse_status": "success", "parse_item_count": len(full_items),
                    "docling_item_count": count, "losses": losses, "handoff_reason": reason,
                    "resource_fetch": {"local": False, "remote": False, "images": False}},
    }


def extract_csv(source):
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import TableItem

    tokenizer_file, versions = worker_versions()
    converter = DocumentConverter(allowed_formats=[InputFormat.CSV])
    doc = convert_document(converter, "csv", source).document
    items = docling_items(doc)
    if len(items) != 1 or not isinstance(items[0], TableItem):
        raise WorkerError("csv-table-invalid")
    table = items[0]
    cells = [{"row": cell.start_row_offset_idx, "column": cell.start_col_offset_idx,
              "end_row": cell.end_row_offset_idx, "end_column": cell.end_col_offset_idx,
              "row_span": cell.row_span, "column_span": cell.col_span,
              "header": cell.column_header, "text": cell.text} for cell in table.data.table_cells]
    proposals = []
    for proposal in chunk_references(doc, hybrid_chunker(tokenizer_file)):
        if len(proposals) >= ITEM_LIMIT:
            raise WorkerError("chunk-limit")
        proposals.append(proposal)
    return {"items": [{"id": table.self_ref, "kind": "table",
                       "shape": [table.data.num_rows, table.data.num_cols], "cells": cells}],
            "chunks": proposals, "versions": versions,
            "metrics": {"transport_sha256": hashlib.sha256(source).hexdigest(),
                        "resource_fetch": {"local": False, "remote": False, "images": False}}}


def extract(kind, source):
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter

    tokenizer_file, versions = worker_versions()
    format_ = InputFormat(kind)
    captions = {}
    resources = {}
    metrics = {"ocr_pages": [], "ocr_regions": [], "losses": []}
    with tempfile.TemporaryDirectory(prefix="t325-docling-") as path:
        options = {}
        if kind == "pdf":
            options[format_] = pdf_options(Path(path), versions)
            keep_scans_apart()
            note_turned_pages(tally := {})
            give_flat_lines_their_height()
            keep_hyphens_of_numbers()
        elif kind == "html":
            options[format_] = html_options(captions, resources)
        converter = DocumentConverter(allowed_formats=[format_], format_options=options)
        if kind == "pdf":
            items, chunks = convert_pdf_windows(converter, source, metrics, tokenizer_file)
            scans = {item["location"]["page"] for item in items if item["id"].startswith("full-page-scan:")}
            if turned := sorted(page for page in scans if (seen := tally.get(page)) and seen[1] > seen[0]):
                metrics["turned_pages"] = turned
        else:
            result = convert_document(converter, kind, source)
            doc = result.document
            items, aliases, image_total = render_items(doc, kind, captions, resources, metrics)
            if kind in {"pptx", "xlsx"}:
                items = position_sections(items, doc, kind, source)
        limit = PDF_ITEM_LIMIT if kind in {"pdf", "docx"} else ITEM_LIMIT
        if len(items) > limit or len(metrics["ocr_regions"]) > limit:
            raise WorkerError("item-limit")
        if kind != "pdf":
            chunks = chunk_document(doc, items, aliases, tokenizer_file, limit)
    metrics["tables"] = sum(item["kind"] == "table" for item in items)
    metrics["pictures"] = sum(item["kind"] == "picture" for item in items)
    metrics["supplements"] = sum(item.get("supplement", False) for item in items)
    return {"items": items, "chunks": chunks, "versions": versions, "metrics": metrics}



def extract_web(source):
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter
    from docling_core.types.doc import DoclingDocument, TableItem

    chapters = json.loads(source)
    if not isinstance(chapters, list) or not 1 <= len(chapters) <= 2048:
        raise WorkerError("web-transport-invalid")
    tokenizer, versions = worker_versions()
    versions["docling-parse"] = version("docling-parse")
    chunker = hybrid_chunker(tokenizer)
    captions, resources = {}, {}
    converter = DocumentConverter(allowed_formats=[InputFormat.HTML],
                                  format_options={InputFormat.HTML: html_options(captions, resources)})
    records, proposals, docling_count = [], [], 0
    for ordinal, groups in enumerate(chapters, 1):
        if not isinstance(groups, list) or len(groups) + len(records) > ITEM_LIMIT:
            raise WorkerError("item-limit")
        documents, counts, signatures = [], [], []
        for group in groups:
            if not isinstance(group, str) or not group:
                raise WorkerError("web-transport-invalid")
            captions.clear()
            resources.clear()
            source_html = ('<html><head><meta charset="utf-8"></head><body>' + group + "</body></html>").encode()
            document = convert_document(converter, "html", source_html).document
            docs = docling_items(document)
            docling_count += len(docs)
            if docling_count > ITEM_LIMIT:
                raise WorkerError("item-limit")
            documents.append(document)
            counts.append(len(docs))
            signatures.extend((type(item), item.label, getattr(item, "text", None)) for item in docs)
        if not documents:
            continue
        document = DoclingDocument.concatenate(documents)
        docs = docling_items(document)
        if signatures != [(type(item), item.label, getattr(item, "text", None)) for item in docs]:
            raise WorkerError("web-order-invalid")
        offset = 0
        qualify = lambda key: f"{ordinal}/{key}"
        for idx, count in enumerate(counts, 1):
            observed = []
            for item in docs[offset:offset + count]:
                fact = {"ref": qualify(item.self_ref), "label": item.label.value}
                if hasattr(item, "text"):
                    fact["text"] = item.text
                if isinstance(item, TableItem):
                    if item.data.num_rows * item.data.num_cols > CELL_LIMIT:
                        raise WorkerError("table-cell-limit")
                    fact["cells"] = [
                        {"origin": [cell.start_row_offset_idx + 1, cell.start_col_offset_idx + 1],
                         "rowspan": cell.row_span, "colspan": cell.col_span,
                         "header": cell.column_header, "text": cell.text}
                        for cell in item.data.table_cells
                    ]
                observed.append(fact)
            records.append({"ordinal": ordinal, "block": idx, "observed": observed})
            offset += count
        for refs in chunk_references(document, chunker):
            if refs:
                proposals.append([qualify(key) for key in refs])
                if len(proposals) > ITEM_LIMIT:
                    raise WorkerError("chunk-limit")
    return {"items": records, "chunks": proposals, "versions": versions,
            "metrics": {"docling_items": docling_count, "spine_inputs": len(chapters)}}


RASTER_GUARD = None


class RasterGuard:
    """The balance of one PDF attempt, with the charges of the window now converting.

    The reservation covers one render of each page of the window at each scale. Docling's OCR renders
    a page at scale 3 as one crop per picture region, so the renders of a page and scale are covered
    by their output's size until together they reach the page's whole output; only what exceeds it is
    charged. A refusal is kept in `error`: Docling catches an exception inside its pipeline as a failed
    page, and the worker then reports the guard's own code, not the conversion's status.
    """

    def __init__(self, guard):
        self.balance = [
            guard["pixel_limit"] - guard["pixels"],
            guard["byte_limit"] - guard["raster_bytes"],
        ]
        self.window = None
        self.rendered = {}
        self.charged = [0, 0]
        self.error = None
        self.lock = Lock()

    def refuse(self, code):
        error = WorkerError(code)
        with self.lock:
            if self.error is None:
                self.error = error
        raise error

    def charge(self, pixels, nbytes):
        with self.lock:
            refused = pixels > self.balance[0] or nbytes > self.balance[1]
            if not refused:
                self.balance[0] -= pixels
                self.balance[1] -= nbytes
                self.charged[0] += pixels
                self.charged[1] += nbytes
        if refused:
            self.refuse("pdf-raster-reservation")

    def begin_window(self, pages):
        with self.lock:
            self.window = set(pages)

    def end_window(self):
        """Refund the window's charges: its images are gone."""
        with self.lock:
            self.balance[0] += self.charged[0]
            self.balance[1] += self.charged[1]
            self.charged = [0, 0]
            self.rendered.clear()

    def uncovered(self, key, output, whole):
        """The part of a render's retained `output` that the reservation does not cover: the reservation
        holds `whole`, one full render of this page and scale, for a page inside the current window."""
        with self.lock:
            if self.window is not None and key[0] not in self.window:
                return output
            used = self.rendered.get(key, 0)
            self.rendered[key] = used + output
            return max(0, used + output - max(whole, used))


def guard_pdf_rasters():
    """Charge page renders and additional background crops before their allocation."""
    import math
    from PIL import Image
    from docling.backend.docling_parse_backend import DoclingParsePageBackend

    global RASTER_GUARD
    guard = json.loads(os.environ["T327_RASTER_GUARD"])
    pages = guard["pages"]
    RASTER_GUARD = account = RasterGuard(guard)
    render = DoclingParsePageBackend.get_page_image

    def bounded_render(page, scale=1, cropbox=None):
        ordinal = page._page_no
        size = page.get_size()
        record = pages[ordinal]
        if (
            scale not in (1, 2, 3)
            or size.width != record["width"]
            or size.height != record["height"]
        ):
            account.refuse("pdf-geometry-mismatch")
        whole = 2 * math.prod(record["scales"][int(scale) - 1]["output"])
        retained = whole
        if cropbox is not None:
            bounds = cropbox.to_top_left_origin(size.height)
            if not (
                0 <= bounds.l < bounds.r <= size.width
                and 0 <= bounds.t < bounds.b <= size.height
            ):
                account.refuse("pdf-crop-outside-page")
            # Docling resizes a cropped render to the crop's size at this scale.
            output = [math.ceil((bounds.r - bounds.l) * scale), math.ceil((bounds.b - bounds.t) * scale)]
            retained = min(whole, 2 * math.prod(output))
        charged = account.uncovered((ordinal, scale), retained, whole)
        if charged:
            account.charge(charged, 4 * charged)
        with RENDER_LANE:
            return render(page, scale, cropbox)

    DoclingParsePageBackend.get_page_image = bounded_render
    crop = Image.Image.crop

    def bounded_crop(image, box=None):
        if box is None:
            w, h = image.size
        else:
            l, t, r, b = box
            w, h = math.ceil(r) - math.floor(l), math.ceil(b) - math.floor(t)
        if min(w, h) < 0 or max(w, h) > 4096 or w * h > 12_000_000:
            account.refuse("pdf-crop-limit")
        account.charge(w * h, w * h * 4)
        return crop(image, box)

    Image.Image.crop = bounded_crop


def main():
    plain = len(sys.argv) == 2 and sys.argv[1] in FORMATS | {"csv", "web", "image", "vtt"}
    text = (
        len(sys.argv) == 4
        and sys.argv[1] == "text"
        and sys.argv[2] in {"literal", "markdown"}
    )
    office = (
        len(sys.argv) == 3
        and sys.argv[1] in {"pdf", "docx", "xlsx", "pptx"}
        and sys.argv[2] == "local-office"
    )
    if not plain and not text and not office:
        raise WorkerError("unsupported-format")
    # Dependency code can print during import or conversion. Reserve stdout for the protocol.
    output = os.dup(sys.stdout.fileno())
    with open(os.devnull, "wb") as discard:
        os.dup2(discard.fileno(), sys.stdout.fileno())
    soft_limit, hard_limit = resource.getrlimit(resource.RLIMIT_FSIZE)
    if soft_limit == resource.RLIM_INFINITY or soft_limit > OUTPUT_LIMIT:
        resource.setrlimit(resource.RLIMIT_FSIZE, (OUTPUT_LIMIT, hard_limit))
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    source = sys.stdin.buffer.read(INPUT_LIMIT + 1)
    if not source or len(source) > INPUT_LIMIT:
        raise WorkerError("source-size-limit")
    if text:
        eligible = int(sys.argv[3])
        if not 0 <= eligible <= len(source):
            raise WorkerError("text-eligible-start-invalid")
        result = extract_text(source, sys.argv[2], eligible)
    elif sys.argv[1] == "web":
        result = extract_web(source)
    elif sys.argv[1] == "csv":
        result = extract_csv(source)
    elif sys.argv[1] in {"image", "vtt"}:
        import runpy

        if sys.argv[1] == "image":
            module, method = "docling_image_trial.py", "extract_png"
        else:
            module, method = "docling_media_trial.py", "extract_vtt"
        trial = runpy.run_path(str(Path(__file__).with_name(module)))
        result = trial[method](source, sys.modules[__name__])
    else:
        if office and sys.argv[1] == "pdf":
            guard_pdf_rasters()
        result = extract(sys.argv[1], source)
        if office:
            result["metrics"]["transport_sha256"] = hashlib.sha256(source).hexdigest()
    response = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
    if len(response) > OUTPUT_LIMIT:
        raise WorkerError("response-size-limit")
    with os.fdopen(output, "wb") as out:
        out.write(response)


if __name__ == "__main__":
    try:
        main()
    except WorkerError as error:
        print(f"docling-structured:{error}", file=sys.stderr)
        raise SystemExit(1) from None
    except Exception as error:
        print(f"docling-structured:worker-{type(error).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
