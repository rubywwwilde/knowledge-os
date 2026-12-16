"""SPEC-121 on the host side, with a stubbed worker (AC-5, AC-6's rule, AC-9's receipt and log): what the image route and
`project` do with the rows and the counts a worker replies, with no Docling runtime."""

import pytest

import test_docling_image_trial as base
from memory_os.converters import docling_comparison as common
from memory_os.converters import docling_image_trial as trial

LABEL = "Lines read inside the table above that could not be placed in its cells:"


def box(n):
    return {"page": 1, "bbox": {"l": 10, "r": 60, "t": 10 + 3 * n, "b": 12 + 3 * n, "coord_origin": "TOPLEFT"}}


def row(ref, text, label="text", **extra):
    return {"id": ref, "kind": "paragraph", "label": label, "text": text, "location": box(int(ref.rsplit("/", 1)[1]))} | extra


def table(ref="#/tables/0"):
    return {"id": ref, "kind": "table", "label": "table", "location": box(9),
            "rows": [[{"text": "Flour", "rowspan": 1, "colspan": 1, "header": False}]]}


def stub(monkeypatch, items, chunks, **metrics):
    def worker(cfg, kind, png, **kwargs):
        reply = base.worker_reply(png)
        reply["items"], reply["chunks"] = items, chunks
        reply["metrics"] |= metrics
        return reply

    monkeypatch.setattr(common, "read_worker", worker)


def run(tmp_path, monkeypatch, items, chunks, **metrics):
    stub(monkeypatch, items, chunks, **metrics)
    events = []
    result = base.run(tmp_path, base.source_image(), trace=lambda i, block, **facts: events.append((block, facts)))
    return result, events


# ---- AC-5: a line that is not a heading and in no chunk still fails the receipt ----

def test_ocr_paragraphs_and_no_chunk_fail_comparison_chunks_missing(tmp_path, monkeypatch):
    (note, report, _), events = run(tmp_path, monkeypatch, [row("#/texts/0", "Flour order")], [])
    assert (report["status"], report["reason"]) == ("failed", "comparison_chunks_missing")
    assert [f["outcome"] for b, f in events if b == "DOCLING_COMPARISON_HANDOFF"] == ["failed"]


def test_a_paragraph_no_chunk_names_and_no_supplement_mark_fails_comparison_chunk_coverage_invalid(tmp_path, monkeypatch):
    items = [row("#/texts/0", "Flour order"), row("#/texts/1", "Sugar order")]
    (note, report, _), _ = run(tmp_path, monkeypatch, items, [["#/texts/0"]])
    assert (report["status"], report["reason"]) == ("failed", "comparison_chunk_coverage_invalid")


def test_a_row_marked_a_supplement_that_no_chunk_names_does_not_fail_the_receipt(tmp_path, monkeypatch):
    items = [row("#/texts/0", "Weekly order", "section_header", supplement=True), row("#/texts/1", "Flour order")]
    (note, report, _), _ = run(tmp_path, monkeypatch, items, [["#/texts/1"]])
    assert (report["status"], report["reason"]) == ("ready", None)
    title = next(i for i in report["items"] if i["id"].endswith("#/texts/0"))
    assert title["supplement"] is True
    first = report["chunks"][0]
    assert first["start_byte"] <= title["start_byte"] and title["end_byte"] <= first["end_byte"]


def test_a_reply_whose_every_row_is_a_supplement_and_has_no_chunk_is_ready_with_no_chunk(tmp_path, monkeypatch):
    items = [row("#/texts/0", "Weekly order", "title", supplement=True)]
    (note, report, _), events = run(tmp_path, monkeypatch, items, [])
    assert (report["status"], report["reason"], report["chunks"]) == ("ready", None, [])
    [handoff] = [f for b, f in events if b == "DOCLING_COMPARISON_HANDOFF"]
    assert handoff["outcome"] == "ready" and handoff["count"] == 0 and handoff["reason"] == "-"


def test_a_supplement_mark_that_is_not_a_boolean_ends_the_attempt_item_invalid(tmp_path, monkeypatch):
    with pytest.raises(common.ComparisonError, match="comparison_image_item_invalid"):
        run(tmp_path, monkeypatch, [row("#/texts/0", "Weekly order", supplement="yes")], [])


# ---- the rule of `project` ----

RECORDS = [{"id": "a", "kind": "paragraph", "location": {}, "start_byte": 0, "end_byte": 3, "headings": [], "supplement": True},
           {"id": "b", "kind": "paragraph", "location": {}, "start_byte": 5, "end_byte": 8, "headings": []}]


def test_project_gives_no_chunk_only_when_there_is_no_proposal_and_every_record_is_a_supplement():
    assert common.project("abc\n\nxyz\n", RECORDS[:1], []) == []
    for records in (RECORDS, []):
        with pytest.raises(common.ComparisonError, match="comparison_chunks_missing"):
            common.project("abc\n\nxyz\n", records, [])


# ---- AC-9: the lines the rule recovered and the words it could not are in the receipt and the log ----

def test_the_receipt_and_the_log_carry_the_workers_counts_and_no_text(tmp_path, monkeypatch):
    items = [table(), row("#/texts/0", "Night shift", table_text_for="#/tables/0"), row("#/texts/1", "tray", table_text_for="#/tables/0")]
    (note, report, _), events = run(tmp_path, monkeypatch, items, [["#/tables/0", "#/texts/0", "#/texts/1"]],
                                    table_text_recovered=2, table_text_dropped=3, table_text_tables=1)
    pixels = report["image"]["pixels"]["1"]
    assert (pixels["table_text_recovered"], pixels["table_text_dropped"]) == (2, 3)
    [fact] = [f for b, f in events if b == "DOCLING_TABLE_TEXT_RECOVERED"]
    assert fact == {"kind": "image", "pictures": 1, "tables": 1, "lines": 2, "dropped": 3}
    names = [b for b, _ in events]
    assert names.index("DOCLING_TABLE_TEXT_RECOVERED") < names.index("DOCLING_COMPARISON_HANDOFF")
    blocks = [b for b in note.split("\n\n")]
    assert LABEL in blocks and blocks.index(LABEL) == blocks.index(next(b for b in blocks if b.startswith("<table>"))) + 1
    label = next(i for i in report["items"] if i["id"].endswith(":table-text"))
    assert label["supplement"] is True and label["location"]["table_text_for"] == "picture-1/#/tables/0"


def test_only_dropped_words_are_counted_in_the_receipt_and_the_log_without_a_label(tmp_path, monkeypatch):
    (note, report, _), events = run(tmp_path, monkeypatch, [table(), row("#/texts/0", "Flour order")],
                                    [["#/tables/0", "#/texts/0"]], table_text_dropped=4, table_text_tables=1)
    pixels = report["image"]["pixels"]["1"]
    assert pixels["table_text_dropped"] == 4 and "table_text_recovered" not in pixels
    assert LABEL not in note
    assert [f for b, f in events if b == "DOCLING_TABLE_TEXT_RECOVERED"] == [
        {"kind": "image", "pictures": 1, "tables": 1, "lines": 0, "dropped": 4}]


@pytest.mark.parametrize("target", ["#/texts/5", "#/texts/0"])
def test_a_line_that_names_no_table_of_its_reply_ends_the_attempt_ref_invalid(tmp_path, monkeypatch, target):
    items = [row("#/texts/0", "Night shift", table_text_for=target)]
    with pytest.raises(common.ComparisonError, match="comparison_image_ref_invalid"):
        run(tmp_path, monkeypatch, items, [["#/texts/0"]], table_text_recovered=1, table_text_tables=1)


@pytest.mark.parametrize("name,value", [("table_text_recovered", -1), ("table_text_dropped", "3"), ("table_text_tables", 1.5)])
def test_a_count_that_is_not_a_natural_number_ends_the_attempt_binding_invalid(tmp_path, monkeypatch, name, value):
    with pytest.raises(common.ComparisonError, match="comparison_image_binding_invalid"):
        run(tmp_path, monkeypatch, [row("#/texts/0", "Flour order")], [["#/texts/0"]], **{name: value})


def test_a_recovered_line_or_a_count_without_its_table_ends_the_attempt_binding_invalid(tmp_path, monkeypatch):
    with pytest.raises(common.ComparisonError, match="comparison_image_binding_invalid"):
        run(tmp_path, monkeypatch, [row("#/texts/0", "Flour order")], [["#/texts/0"]], table_text_recovered=1)


@pytest.mark.parametrize("item,label", [(table() | {"supplement": True}, "table"),
                                        (row("#/texts/0", "Night shift", table_text_for="#/tables/0", supplement=True), "text"),
                                        (row("#/texts/0", "Flour order", "code", supplement=True), "code")])
def test_a_supplement_mark_on_a_table_a_recovered_line_or_another_label_ends_the_attempt_item_invalid(tmp_path, monkeypatch, item, label):
    items = [table(), item] if item["kind"] != "table" else [item]
    with pytest.raises(common.ComparisonError, match="comparison_image_item_invalid"):
        run(tmp_path, monkeypatch, items, [], table_text_recovered=1, table_text_tables=1)


def test_the_label_carries_a_docling_ref_so_the_harness_masks_it_with_its_lines(tmp_path, monkeypatch):
    from memory_os import harness_structured

    items = [table(), row("#/texts/0", "Night shift", table_text_for="#/tables/0")]
    (note, report, _), _ = run(tmp_path, monkeypatch, items, [["#/tables/0", "#/texts/0"]], table_text_recovered=1, table_text_tables=1)
    label = next(i for i in report["items"] if i["id"].endswith(":table-text"))
    line = next(i for i in report["items"] if i["id"].endswith("#/texts/0"))
    assert "docling_ref" in label["location"] and "docling_ref" in line["location"]
    scan = {"id": "picture-1/scan", "kind": "paragraph", "location": {"picture": 1, "origin": "page_model", "mode": "scan"}}
    masked = harness_structured._duplicate_readings({"kind": "image", "items": [*report["items"], scan]})
    assert {label["id"], line["id"]} <= masked


@pytest.mark.parametrize("label", ["footnote", "formula", "code"])
def test_a_text_inside_a_picture_is_a_supplement_whatever_its_label(tmp_path, monkeypatch, label):
    items = [row("#/texts/0", "Flour 20 kg", label, supplement=True, in_picture=True)]
    (note, report, _), _ = run(tmp_path, monkeypatch, items, [])
    assert (report["status"], report["reason"], report["chunks"]) == ("ready", None, [])
