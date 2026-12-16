"""SPEC-121 through the office route for PDFs (AC-2, AC-3, AC-6, AC-7): the pinned worker reads invented scanned pages
(`prepare_office` as SPEC-117's route tests call it, the profile on, no page model), and spies the worker's reply."""

import re
import hashlib
from collections import Counter

import pytest

import spec121_support as support
import test_docling_holds_a10 as a10
import test_spec117_route as route
from memory_os.converters import docling_comparison as cmp
from memory_os.notes import split_note
from test_spec117_copy import A3, A4, annotated, raw_pdf, scan_pdf

pytestmark = [a10.needs_worker, support.needs_fonts]
# the receipts' note SHA-256 of the code before SPEC-121 for the same input (measured on 2026-12-16)
OLD_NOTE = {
    "a4_heading": "6a6336776994823a3146e54cd158f807666f782a348aedda1004a18cf1716e51",
    "a3_heading": "2d6933cd0b1f937fb15a3bbf1a63dfdd6f0f92a596b7b945f399d14be1423089",
    "a3_square": "f87646704c14305b0a8b07a2fcfcfc6f4d6cbaca1f7f47725f4eb4996a135682",
    "a4_text": "b9583705c348323f5d2ddccacefd7e5e5439b067d580344aa241cd2ec6ac4ab0",
}


# the blank A4 scan's body (digests masked) as the code before SPEC-121 wrote it, measured on 2026-12-16
OLD_BLANK_BODY = "c89c240642e87d138dfe6d43b24192d20d1e241b3eff6f87bea0f4507d8674c5"


def convert(tmp_path, data, monkeypatch):
    """The route's result and the worker's reply (spied)."""
    replies = []
    real = cmp.read_worker
    monkeypatch.setattr(cmp, "read_worker", lambda *a, **k: (lambda r: (replies.append(r), r)[1])(real(*a, **k)))
    markdown, receipt, events, ledger, error = route.convert(tmp_path, data, monkeypatch)
    monkeypatch.setattr(cmp, "read_worker", real)
    assert error is None, error
    return markdown, receipt, events, replies[-1]


def lost_and_added(reply):
    want, have = Counter(), Counter()
    for region in reply["metrics"]["ocr_regions"]:
        want += support.count_words(region["text"])
    for item in reply["items"]:
        if item["kind"] == "table":
            for row in item["rows"]:
                for cell in row:
                    have += support.count_words(cell["text"])
        elif item["kind"] != "picture" and item["location"].get("supplement") != "table-text-label":
            have += support.count_words(item.get("text", ""))
    return sum((want - have).values()), sum((have - want).values())


def kinds(receipt):
    return [(item["id"], item["kind"]) for item in receipt["items"]
            if not item["location"].get("table_text_for")]


# ---- AC-2: a scanned page whose table loses lines keeps every line, and nothing else moves ----

CASES = {"shot4": lambda: support.picture_pdf(support.screenshot(4)), "shot5": lambda: support.picture_pdf(support.screenshot(5)),
         "below": support.fixture_pdf}


@pytest.mark.parametrize("name", ["shot4", "shot5", "below"])
def test_a_scanned_page_whose_table_loses_lines_keeps_all_of_them_after_the_table_under_one_label(tmp_path, monkeypatch, name):
    lines, _ = support.PDF_LOSS[name]
    markdown, receipt, events, reply = convert(tmp_path, CASES[name](), monkeypatch)
    assert receipt["status"] == "ready" and events.of("PDF_PAGES_SCALED")
    assert lost_and_added(reply) == (0, 0)
    items = receipt["items"]
    label = [i for i, item in enumerate(items) if item["id"].endswith(":table-text")]
    assert len(label) == 1
    at = label[0]
    assert items[at - 1]["kind"] == "table" and items[at]["supplement"] is True
    assert items[at]["location"]["supplement"] == "table-text-label" and items[at]["location"]["page"] == 1
    recovered = items[at + 1:at + 1 + lines]
    assert all(item["location"]["table_text_for"] == items[at - 1]["id"] for item in recovered)
    assert not items[at + 1 + lines:][:1] or not items[at + 1 + lines]["location"].get("table_text_for")
    assert receipt["metrics"]["table_text"] == [{"page": 1, "table": items[at - 1]["id"], "lines": lines}]
    assert len([c for c in markdown.split("\n\n") if support.norm(c) == support.LABEL]) == 1
    [recovery] = events.of("DOCLING_TABLE_TEXT_RECOVERED")
    assert recovery == {"kind": "pdf", "pages": 1, "tables": 1, "lines": lines, "dropped": 0}
    names = [name for name, _ in events.lines]
    assert names.index("PDF_PAGES_SCALED") < names.index("DOCLING_TABLE_TEXT_RECOVERED") < names.index("DOCLING_COMPARISON_HANDOFF")
    chunked = receipt["chunks"]
    assert all(any(c["start_byte"] <= item["start_byte"] and item["end_byte"] <= c["end_byte"] for c in chunked)
               for item in recovered)


# the ids and order the code before SPEC-121 gave on the route (measured on 2026-12-16), and an empty `docling_order`
OLD_ORDER = {"shot4": ["#/texts/0", "full-page-scan:1", "#/texts/1", "#/tables/0"],
             "shot5": ["#/texts/0", "full-page-scan:1", "#/texts/1", "#/tables/0"],
             "below": ["full-page-scan:1", "#/tables/0", "#/texts/0"]}


@pytest.mark.parametrize("name", ["shot4", "shot5", "below"])
def test_with_the_label_and_the_recovered_lines_removed_the_items_keep_todays_ids_and_order(tmp_path, monkeypatch, name):
    markdown, receipt, events, reply = convert(tmp_path, CASES[name](), monkeypatch)
    items = receipt["items"]
    ids = [item["id"] for item in items]
    table = ids.index("#/tables/0")
    lines = support.PDF_LOSS[name][0]
    after = items[table + 1:table + 2 + lines]
    assert after[0]["id"].endswith(":table-text") and all(i["location"]["table_text_for"] == "#/tables/0" for i in after)
    assert [i for j, i in enumerate(ids) if not table < j <= table + 1 + lines] == OLD_ORDER[name]
    assert receipt["metrics"]["docling_order"] == {}
    # the recovered lines are numbered after every other text
    others = [int(i.rsplit("/", 1)[1]) for i in OLD_ORDER[name] if i.startswith("#/texts/")]
    assert all(int(i["id"].rsplit("/", 1)[1]) > max(others) for i in after[1:])


# ---- AC-3: where nothing was left out, the note is the same bytes and nothing is logged ----

@pytest.mark.parametrize("name,build", [
    ("a4_text", lambda: raw_pdf(A4)),
    ("a4_heading", lambda: raw_pdf(A4, text="Weekly Order")),
    ("a3_heading", lambda: raw_pdf(A3, text="Weekly Order")),
])
def test_a_pdf_that_loses_nothing_keeps_its_note_bytes_and_logs_no_recovery(tmp_path, monkeypatch, name, build):
    markdown, receipt, events, reply = convert(tmp_path, build(), monkeypatch)
    assert receipt["note_sha256"] == OLD_NOTE[name]
    assert support.LABEL not in markdown and not events.of("DOCLING_TABLE_TEXT_RECOVERED")
    assert "table_text" not in receipt["metrics"]
    assert not any(item["location"].get("table_text_for") for item in receipt["items"])


# ---- AC-6: a PDF page with nothing to chunk has a ready receipt with no chunk ----

@pytest.mark.parametrize("name,build", [
    ("a4_heading", lambda: raw_pdf(A4, text="Weekly Order")),
    ("a3_heading", lambda: raw_pdf(A3, text="Weekly Order")),
    ("a3_square", lambda: annotated("appearance")),
    ("blank_a4", lambda: scan_pdf(A4, blank=True)),
])
def test_a_pdf_with_nothing_to_chunk_is_ready_with_no_chunk_and_the_same_note(tmp_path, monkeypatch, name, build):
    markdown, receipt, events, reply = convert(tmp_path, build(), monkeypatch)
    assert (receipt["status"], receipt["reason"], receipt["chunks"]) == ("ready", None, [])
    if name in OLD_NOTE:
        assert receipt["note_sha256"] == OLD_NOTE[name]
    else:
        # the blank scan's PDF carries Pillow's build date, so its source digest (and the note's header and asset names)
        # differ per run: its body, with every 64-hex digest masked, is compared with the one the code before the change wrote
        body = re.sub(r"[0-9a-f]{64}", "D", split_note(markdown)[1])
        assert hashlib.sha256(body.encode()).hexdigest() == OLD_BLANK_BODY
    [handoff] = events.of("DOCLING_COMPARISON_HANDOFF")
    assert handoff["outcome"] == "ready" and handoff["count"] == 0


def test_the_worker_and_the_host_hold_the_same_label_words():
    import runpy
    from pathlib import Path

    from memory_os.converters import docling_image_trial as trial

    worker = runpy.run_path(str(Path(cmp.__file__).with_name("docling_structured_child.py")))
    assert worker["TABLE_TEXT_LABEL"] == trial.TABLE_TEXT_LABEL == support.LABEL


@pytest.mark.parametrize("entry", [{"page": 1, "table": "x", "lines": 1}, {"page": 1, "table": 3, "lines": 1},
                                   {"page": 1, "table": "#/tables/0", "lines": -1}, {"page": "1", "table": "#/tables/0", "lines": 1}])
def test_a_table_text_entry_that_is_not_a_page_a_table_or_counts_ends_the_attempt_reply_invalid(tmp_path, monkeypatch, entry):
    real = cmp.read_worker

    def altered(*args, **kwargs):
        reply = real(*args, **kwargs)
        reply["metrics"]["table_text"] = [entry]
        return reply

    monkeypatch.setattr(cmp, "read_worker", altered)
    # the route's helper then looks for a receipt the failed attempt never wrote: the cause is the reply's refusal
    with pytest.raises(FileNotFoundError) as caught:
        route.convert(tmp_path, support.picture_pdf(support.screenshot(4)), monkeypatch)
    cause = caught.value.__context__
    assert isinstance(cause, cmp.ComparisonError) and "comparison_reply_invalid" in str(cause)
