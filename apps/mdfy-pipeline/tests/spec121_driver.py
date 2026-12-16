"""SPEC-121: a driver run in the pinned Docling interpreter. It loads the worker's own file and the image module by
path, as the worker does, calls the worker's functions directly and prints one JSON line.

usage: spec121_driver.py CHILD_FILE IMAGE_MODULE_FILE MODE [PNG_FILE]
MODE: measure | drop_one | heading_rules | pdf_marks | recover_with_picture | recover_without_picture"""

import json
import re
import runpy
import sys
import types
from collections import Counter

child_file, module_file, mode = sys.argv[1:4]
png_file = sys.argv[4] if len(sys.argv) > 4 else None
child = runpy.run_path(child_file)
kept = {}


def convert_document(*args, **kwargs):
    kept["result"] = child["convert_document"](*args, **kwargs)
    return kept["result"]


worker = types.SimpleNamespace(**(child | {"convert_document": convert_document}))
module = runpy.run_path(module_file)
norm = lambda s: re.sub(r"\s+", " ", s).strip()  # noqa: E731
words = lambda s: Counter(norm(s).split())  # noqa: E731


def lost_and_added(reply):
    page = kept["result"].pages[0]
    want = Counter()
    for cell in page.cells:
        if cell.from_ocr:
            want += words(cell.text)
    have = Counter()
    for row in reply["items"]:
        if row["kind"] == "table":
            for cells in row["rows"]:
                for cell in cells:
                    have += words(cell["text"])
        else:
            have += words(row.get("text", ""))
    return sum((want - have).values()), sum((have - want).values())


def report(reply):
    covered = {ref for chunk in reply["chunks"] for ref in chunk}
    lost, added = lost_and_added(reply)
    return {"ok": True, "metrics": reply["metrics"], "lost_words": lost, "added_words": added,
            "rows": [{"id": r["id"], "kind": r["kind"], "label": r["label"], "text": r.get("text", ""),
                      "table_text_for": r.get("table_text_for"), "in_picture": r.get("in_picture"), "supplement": r.get("supplement", False),
                      "chunked": r["id"] in covered} for r in reply["items"]]}


try:
    if mode == "in_picture":
        # The extractor asks the worker whether a text lies inside a picture region; here the first text does (the layout
        # model's own regions are not under the test's control) and no other.
        worker.enclosing_picture = lambda item, doc: "#/pictures/0" if item.self_ref == "#/texts/0" else None
        print(json.dumps(report(module["extract_png"](open(png_file, "rb").read(), worker))))
    elif mode in {"measure", "drop_one"}:
        if mode == "drop_one":
            # Test-only: the rule's text condition holds for one of the seed-2 screenshot's two left-out lines.
            real = child["recover_table_text"].__globals__["text_held_by_cells"]
            child["recover_table_text"].__globals__["text_held_by_cells"] = (
                lambda text, texts: real(text, texts) or norm(text).startswith("Night shift tray"))
        reply = module["extract_png"](open(png_file, "rb").read(), worker)
        print(json.dumps(report(reply)))
    elif mode == "heading_rules":
        from docling_core.types.doc import (DocItemLabel, DoclingDocument, ProvenanceItem, BoundingBox, TableCell,
                                            TableData)
        doc = DoclingDocument(name="rules")
        box = ProvenanceItem(page_no=1, bbox=BoundingBox(l=1, t=2, r=3, b=1), charspan=(0, 1))
        header = doc.add_text(label=DocItemLabel.SECTION_HEADER, text="Weekly order", prov=box)
        table = doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[TableCell(
            text="a", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1)]), prov=box)
        owned = doc.add_text(label=DocItemLabel.CAPTION, text="Owned caption", prov=box)
        table.captions.append(owned.get_ref())
        loose = doc.add_text(label=DocItemLabel.CAPTION, text="Loose caption", prov=box)
        picture = doc.add_picture(prov=box)
        inside = doc.add_text(label=DocItemLabel.TEXT, text="Inside the picture", parent=picture, prov=box)
        plain = doc.add_text(label=DocItemLabel.TEXT, text="A plain paragraph", prov=box)
        named = lambda refs: sorted(refs)  # noqa: E731
        marks = child["image_supplements"](doc, set())
        print(json.dumps({"ok": True, "marks": named(marks), "header": header.self_ref, "owned": owned.self_ref,
                          "loose": loose.self_ref, "inside": inside.self_ref, "plain": plain.self_ref,
                          "named_plain_when_chunked": named(child["image_supplements"](doc, {plain.self_ref, loose.self_ref}))}))
    elif mode == "pdf_marks":
        import os
        from docling_core.types.doc import (DocItemLabel, DoclingDocument, ProvenanceItem, BoundingBox, TableCell,
                                            TableData)
        doc = DoclingDocument(name="rules")
        box = ProvenanceItem(page_no=1, bbox=BoundingBox(l=1, t=2, r=3, b=1), charspan=(0, 1))
        doc.add_text(label=DocItemLabel.SECTION_HEADER, text="Weekly order", prov=box)
        table = doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=[TableCell(
            text="a", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0, end_col_offset_idx=1)]), prov=box)
        owned = doc.add_text(label=DocItemLabel.CAPTION, text="Owned caption", prov=box)
        table.captions.append(owned.get_ref())
        doc.add_text(label=DocItemLabel.CAPTION, text="Loose caption", prov=box)
        picture = doc.add_picture(prov=box)
        doc.add_text(label=DocItemLabel.TEXT, text="Inside the picture", parent=picture, prov=box)
        metrics = {"losses": []}
        items, aliases, _ = child["render_items"](doc, "pdf", {}, {}, metrics)
        # chunker off: the chunks name nothing, so every mark is the predicate's
        child["chunk_document"].__globals__["chunk_references"] = lambda doc, chunker: []
        child["chunk_document"].__globals__["hybrid_chunker"] = lambda tokenizer: None
        child["chunk_document"](doc, items, aliases, None)
        print(json.dumps({"ok": True, "marked": [i["id"] for i in items if i.get("supplement")],
                          "unmarked": [i["id"] for i in items if not i.get("supplement")]}))
    elif mode in {"recover_with_picture", "recover_without_picture"}:
        from types import SimpleNamespace
        from docling.datamodel.base_models import Cluster, Table
        from docling_core.types.doc import (BoundingBox, CoordOrigin, DocItemLabel, DoclingDocument, ProvenanceItem,
                                            Size, TableCell, TableData)
        from docling_core.types.doc.page import BoundingRectangle, TextCell
        height = 1000.0

        def cell(index, text, l, t, r, b):  # a text cell, TOPLEFT
            return TextCell(index=index, text=text, orig=text, from_ocr=True, rect=BoundingRectangle.from_bounding_box(
                BoundingBox(l=l, t=t, r=r, b=b, coord_origin=CoordOrigin.TOPLEFT)))

        inside = cell(0, "Plain flour 20 kg", 10, 10, 200, 30)
        left_out = cell(1, "Night shift tray 253", 10, 50, 200, 70)
        table_box = BoundingBox(l=0, t=0, r=300, b=100, coord_origin=CoordOrigin.TOPLEFT)
        cluster = Cluster(id=1, label=DocItemLabel.TABLE, bbox=table_box, cells=[inside, left_out])
        clusters = [cluster]
        if mode == "recover_with_picture":
            clusters.append(Cluster(id=2, label=DocItemLabel.PICTURE, bbox=table_box, cells=[left_out]))
        table = Table(label=DocItemLabel.TABLE, id=1, page_no=1, cluster=cluster, otsl_seq=[], num_rows=1, num_cols=1, table_cells=[TableCell(
            text="Plain flour 20 kg", start_row_offset_idx=0, end_row_offset_idx=1, start_col_offset_idx=0,
            end_col_offset_idx=1, bbox=BoundingBox(l=10, t=10, r=200, b=30, coord_origin=CoordOrigin.TOPLEFT))])
        doc = DoclingDocument(name="recover")
        doc.add_page(page_no=1, size=Size(width=300, height=height))
        doc.add_table(data=TableData(num_rows=1, num_cols=1, table_cells=table.table_cells), prov=ProvenanceItem(
            page_no=1, bbox=table_box.to_bottom_left_origin(height), charspan=(0, 1)))
        page = SimpleNamespace(page_no=1, size=SimpleNamespace(width=300, height=height), predictions=SimpleNamespace(
            layout=SimpleNamespace(clusters=clusters), tablestructure=SimpleNamespace(table_map={1: table})))
        found = child["recover_table_text"](doc, [page])
        print(json.dumps({"ok": True, "found": found, "texts": [t.text for t in doc.texts],
                          "order": [item.self_ref for item, _ in doc.iterate_items()]}))
    elif mode.startswith("windows:"):
        import os
        import pypdfium2
        data = open(png_file, "rb").read()
        window = int(mode.split(":")[1])
        document = pypdfium2.PdfDocument(data)
        os.environ["T327_RASTER_GUARD"] = json.dumps({"window_pages": window, "pages": [
            {"width": page.get_size()[0], "height": page.get_size()[1]} for page in (document[i] for i in range(len(document)))]})
        reply = child["extract"]("pdf", data)
        covered = {ref for chunk in reply["chunks"] for ref in chunk}
        print(json.dumps({"ok": True, "ids": [i["id"] for i in reply["items"]],
                          "recovered": [i["id"] for i in reply["items"] if i["location"].get("table_text_for") and i["kind"] == "paragraph"
                                        and not i["id"].endswith(":table-text")],
                          "labels": [i["id"] for i in reply["items"] if i["id"].endswith(":table-text")],
                          "chunked": sorted(covered), "table_text": reply["metrics"].get("table_text")}))
    elif mode == "order":
        def item(ident, kind, top, bottom, **location):
            return {"id": ident, "kind": kind, "text": ident, "location": {"page": 1, "bbox": {
                "l": 10, "r": 590, "t": top, "b": bottom, "coord_origin": "TOPLEFT"}} | location}
        # a recovered line whose box lies above the table: ordered with the page, it would go before the table
        items = [item("#/tables/0", "table", 300, 400), item("#/texts/0", "paragraph", 500, 520),
                 item("#/tables/0:table-text", "paragraph", 300, 400, table_text_for="#/tables/0", supplement="table-text-label"),
                 item("#/texts/1", "paragraph", 50, 70, table_text_for="#/tables/0")]
        metrics = {}
        ordered = child["order_pdf_items"](items, {}, {1: (600, 800)}, metrics)
        print(json.dumps({"ok": True, "order": [i["id"] for i in ordered], "docling_order": metrics["docling_order"]}))
    else:
        raise ValueError(mode)
except Exception as error:  # the driver reports; it never raises
    print(json.dumps({"ok": False, "error": f"{type(error).__name__}:{error}"}))
