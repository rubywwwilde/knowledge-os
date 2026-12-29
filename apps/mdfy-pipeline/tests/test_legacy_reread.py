"""Exercise Enrich again with real legacy readers and receipts, scripted Docling and model replies."""

import base64
from contextlib import closing
from hashlib import sha256
import html
import io
import json
import logging
import unicodedata
from uuid import uuid7

from PIL import Image
import pytest

from memory_os import door_steps, harness_enrich, harness_note_reader, harness_passes, harness_worker, later_reading, methods, not_run
from memory_os.converters import docling_comparison as cmp, docling_route, docx_copy
from memory_os.door_health import CHECK_CODES, summary
from memory_os.door import DoorHooks, Fault
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelError, ModelRoles
from test_docling_default import clause, isolated_route, runtime, word_file  # noqa: F401
from test_docling_one_reading import granite_off, on_granite  # noqa: F401
from test_door import Hold
from test_harness_amendment10 import PAGE, VERSIONS, egress, files, scripted
from test_harness_amendment10_kinds import DRAFTS, csv_worker, measure, profile  # noqa: F401
from test_spec114_describe_again import lines, quiet, refused, row, serving, settle, store_item


def seed(tmp_path, monkeypatch, kind="csv", reason="model_not_configured"):
    instance = tmp_path / "instance"
    instance.mkdir()
    path = tmp_path / f"older.{kind}"
    if kind == "docx":
        data = files.docx(["First paragraph.", "Second paragraph."])
        scripted(monkeypatch, kind, [{"id": f"#/texts/{n}", "kind": "paragraph", "text": text, "location": {}}
                                     for n, text in enumerate(DRAFTS[kind])])
    elif kind == "pdf":
        data = measure.build_pdf(1)
        scripted(monkeypatch, kind, [{"id": "#/texts/0", "kind": "paragraph", "text": "Lamps on the quay.",
            "location": {"page": 1, "bbox": {"l": 50, "t": 40, "r": 300, "b": 60, "coord_origin": "TOPLEFT"}}}])
    else:
        data = b"name,count\nApples,3\nPears,5\n"
        monkeypatch.setattr(cmp, "read_worker", csv_worker)
    path.write_bytes(data)
    digest = sha256(data).hexdigest()
    old = door_steps._earlier_convert({"kind": kind, "source": str(path), "sha256": digest, "epoch": 0},
                                    ModelRoles(), quiet)
    assert old.outcome == "done" and "comparison_receipt_sha256" not in old.provenance
    item_id = store_item(instance, kind, path, digest, old.note, old.provenance)
    with closing(DoorStore(instance)) as store:
        unit = str(uuid7())
        item = store.item(item_id)
        store.started(item, unit, "describe")
        store.finish_description(item, unit, "skipped", reason, None, None, 1)
    return instance, digest, path, old.note


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(harness_worker, "sandbox_rechecked", harness_worker.sandbox_checked)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "2.00")
    monkeypatch.setattr(harness_enrich, "generate", lambda **kw: pytest.fail("unexpected model call"))


def answers(monkeypatch, kind):
    doc, summary = DRAFTS[kind]
    replies = [{"fields": {"doc_type": {"value": "document", "evidence": [doc]},
                           "summary": {"value": "A short note.", "evidence": [summary if kind != "pdf" else doc]}}},
               {"fields": {}, "changed": False}]
    monkeypatch.setattr(harness_enrich, "generate", lambda **kw: replies.pop(0))
    return replies


@pytest.mark.parametrize("kind", ["csv", "docx", "pdf"])
def test_one_explicit_request_publishes_from_a_new_receipt(tmp_path, monkeypatch, runtime, caplog, kind):
    instance, digest, path, old = seed(tmp_path, monkeypatch, kind)
    monkeypatch.setitem(methods.READING, kind, 2)      # a later release reads and describes by another method
    monkeypatch.setitem(methods.DESCRIPTION, "text", (2, "-"))
    replies = answers(monkeypatch, kind)
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(instance, tmp_path) as service:
        before = settle(service, digest)
        assert before["note"] == old and not lines(caplog, "LEGACY_REREAD_STARTED")
        result = service.again(digest, 10, "request", step="describe", names=(path.name,))
        assert result["final"] and result["again"]["step"] == "describe"
        assert result["reason"] == "described" and result["item_id"] == before["item_id"]
        assert len(lines(caplog, "LEGACY_REREAD_STARTED")) == len(lines(caplog, "LEGACY_REREAD_FINISHED")) == 1
        refused(service, digest, 409, "base_unavailable")
    stored = row(instance, digest)
    provenance = json.loads(stored["provenance"])
    assert (before["stages"]["convert"]["method"], "method" in before["stages"]["describe"]) == (1, False)
    assert (stored["convert_method"], stored["describe_method"], stored["describe_rules"]) == (2, 2, harness_passes.rules_sha256(False))
    assert not replies and provenance["epoch"] == result["epoch"] > before["epoch"]
    assert "base_epoch" not in provenance and "reread_epoch" not in provenance
    receipt = instance / docling_route.FOLDER / f"{digest}.{result['epoch']}.json"
    assert sha256(receipt.read_bytes()).hexdigest() == provenance["comparison_receipt_sha256"]
    assert sha256(path.read_bytes()).hexdigest() == digest
    recovered = harness_note_reader.read_note(json.loads(stored["note"])["markdown"].encode())
    assert DRAFTS[kind][0].encode() in recovered["source"]


@pytest.mark.parametrize("fault,reason", [("missing", "source_missing"), ("changed", "source_changed"),
    ("worker", "section_map_unavailable"), ("unavailable", "section_map_unavailable"),
    ("description", "attempts_exhausted")])
def test_failure_keeps_the_old_note(tmp_path, monkeypatch, runtime, fault, reason):
    instance, digest, path, old = seed(tmp_path, monkeypatch)
    if fault == "missing":
        path.unlink()
    if fault == "changed":
        path.write_bytes(b"other bytes")
    if fault == "unavailable":
        monkeypatch.delenv("MEMORY_OS_DOCLING_PYTHON")
    if fault == "worker":
        def broken(*args, **kwargs):
            raise cmp.ComparisonError("worker", "comparison_worker_timeout")
        monkeypatch.setattr(cmp, "read_worker", broken)
    if fault == "description":
        def failed(*args, **kwargs):
            raise harness_enrich.HarnessFailure("section_map_invalid", "invalid")
        monkeypatch.setattr(harness_enrich, "run", failed)
    with serving(instance, tmp_path) as service:
        result = service.again(digest, 10, "request", step="describe")
        assert result["final"] and result["reason"] == reason and result["note"] == old
    stored = row(instance, digest)
    assert json.loads(stored["note"]) == old
    assert json.loads(stored["provenance"])["note_sha256"] == old["sha256"]
    assert not (instance / docling_route.FOLDER / f"{digest}.{stored['epoch']}.json").exists()


def test_duplicate_requests_share_one_local_reread_and_the_capped_base_is_reusable(
        tmp_path, monkeypatch, runtime, caplog):
    instance, digest, _, old = seed(tmp_path, monkeypatch, reason="section_map_unavailable")
    hold = Hold()
    answers(monkeypatch, "csv")
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(
            instance, tmp_path, DoorHooks(pre_take=hold)) as service:
        service.fault = Fault(digest, "describe", "cap")
        service.again(digest, 0, "first", step="describe")
        try:
            assert hold.entered.wait(5)
            service.again(digest, 0, "second", step="describe")
            assert len(service.queue) == 1
        finally:
            hold.released.set()
        assert settle(service, digest)["reason"] == "described_capped"
        assert len(lines(caplog, "LEGACY_REREAD_STARTED")) == 1
    stored = row(instance, digest)
    assert json.loads(stored["base_note"])["sha256"] == json.loads(stored["provenance"])["note_sha256"] != old["sha256"]
    monkeypatch.delenv("MEMORY_OS_DOCLING_PYTHON")
    answers(monkeypatch, "csv")
    with serving(instance, tmp_path) as service:
        result = service.again(digest, 10, "finish", step="describe")
        assert result["reason"] == "described"


def test_background_recovery_and_denied_egress_never_reread(tmp_path, monkeypatch, runtime, caplog):
    instance, digest, _, old = seed(tmp_path, monkeypatch, reason="section_map_unavailable")
    with closing(DoorStore(instance)) as store:
        store.reopen_for_description(store.item(digest)["item_id"])
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(instance, tmp_path) as service:
        assert settle(service, digest)["reason"] == "section_map_unavailable"
        assert not lines(caplog, "LEGACY_REREAD_STARTED")
    with serving(instance, tmp_path, rules=egress(["text"], "listed", ["f" * 64])) as service:
        refused(service, digest, 409, "egress_not_allowed")
        assert settle(service, digest)["note"] == old


# --- a base with pictures: text a page model read is not lost, and the count of what nobody read stays true --------------------

READING = "The gauge on the quay reads 4172."
LOST = "page_model_text_would_be_lost"
TEXT_LOST = "text_would_be_lost"
TIMED_OUT = [{"job": "read_pages", "reason": "model_timeout", "units": 1}]
NOT_SET_UP = [{"job": "read_pages", "reason": "model_not_configured", "units": 1}]
BOOKKEEPING = {"epoch", "base_epoch", "reread_epoch"}      # what every describe-only request writes into the provenance


@pytest.fixture
def page_model(monkeypatch):
    """The page model's texts by picture or page, and the code it refuses any other with (`refusals`: its own for one). `asked` holds
    what it was asked for."""
    def page_reader(self, digest, *, unit="page"):
        def read(number, png, mode, **options):
            page_reader.asked.append(number)
            if number not in page_reader.texts:
                raise ModelError(page_reader.refusals.get(number, page_reader.refusal))
            return {"text": page_reader.texts[number], "claims": [], "credits": [], "lines": []}
        return read

    page_reader.texts, page_reader.refusal, page_reader.refusals, page_reader.asked = {1: READING}, "model_timeout", {}, []
    monkeypatch.setattr(ModelRoles, "page_reader", page_reader)
    return page_reader


def drawn(tmp_path, monkeypatch, kind, pictures, roles, *, logo=False, provenance=None, scans=None, turned=(), more=(), table=None):
    """A file with pictures (a PDF: scanned pages, then one of text) as the earlier reader of its kind stored it under `roles`, its
    description skipped. `logo` puts a decorative picture after the others; `provenance` changes what is stored beside the note. Of the
    scanned pages Docling takes those in `scans` for a scan (None: all) and a figure on each other one; those in `turned` stand turned.
    `more` are further paragraphs of a Word file and `table` the rows of its table, each with what Docling returns of it (None: nothing).
    Returns the instance, the digest and the list of the conversions that Docling starts from here on."""
    instance = tmp_path / "instance"
    instance.mkdir()
    path = tmp_path / f"drawn.{kind}"
    if kind == "docx":
        pngs = [files.png(number) for number in range(1, pictures + 1)] + [files.png(99, (40, 40))] * logo
        rows, returned = table or (None, None)
        data = files.docx([*DRAFTS[kind], *[written for written, _ in more]], table=rows, pictures=pngs)
        items = [{"id": f"#/texts/{n}", "kind": "paragraph", "text": text, "location": {}}
                 for n, text in enumerate([*DRAFTS[kind], *[text for _, text in more if text]])]
        if returned:
            items.append({"id": "#/tables/0", "kind": "table", "text": "", "location": {}, "rows": [
                [{"text": html.unescape(text), "rowspan": 1, "colspan": 1, "header": not n} for text in row]
                for n, row in enumerate(returned)]})
            items.append({"id": "#/texts/after", "kind": "paragraph", "text": "After the table.", "location": {}})
        shown = [{"id": f"#/pictures/{n}", "kind": "picture", "text": "", "location": {}} for n in range(len(pngs))]
    else:
        pngs = []                       # a page as the worker sends it: two pixels a point
        for number in range(1, pictures + 1):
            out = io.BytesIO()
            Image.new("L", (1190, 1684), 255 - number).save(out, "PNG")
            pngs.append(out.getvalue())
        data = measure.build_pdf(pictures + 1, scanned=range(1, pictures + 1))
        items = [{"id": "#/texts/0", "kind": "paragraph", "text": DRAFTS[kind][0], "location": {
            "page": pictures + 1, "bbox": {"l": 50, "t": 40, "r": 300, "b": 60, "coord_origin": "TOPLEFT"}}}]
        whole = range(1, pictures + 1) if scans is None else scans
        places = [(f"full-page-scan:{n}", n, (0, 0, 595, 842)) if n in whole else (f"#/pictures/{n}", n, (0, 0, 595, 800))
                  for n in range(1, pictures + 1)]
        if logo:
            pngs.append(files.png(99, (40, 40)))
            places.append(("#/pictures/0", pictures + 1, (400, 40, 440, 60)))
        shown = [{"id": name, "kind": "picture", "text": "", "location": {
            "page": page, "bbox": dict(zip("ltrb", box)) | {"coord_origin": "TOPLEFT"}}} for name, page, box in places]
    for item, png in zip(shown, pngs):
        item["image"] = base64.b64encode(png).decode()
    items = items + shown if kind == "docx" else shown + items
    started = []

    def read_worker(trial, kind_, source, **_):
        started.append(kind_)
        return {"items": json.loads(json.dumps(items)), "chunks": [[item["id"] for item in items]], "versions": VERSIONS,
                "metrics": {"transport_sha256": sha256(source).hexdigest(), **({"turned_pages": list(turned)} if turned else {})}}

    monkeypatch.setattr(cmp, "read_worker", read_worker)
    path.write_bytes(data)
    digest = sha256(data).hexdigest()
    with not_run.collecting() as ledger:
        old = door_steps._earlier_convert({"kind": kind, "source": str(path), "sha256": digest, "epoch": 0}, roles, quiet)
    assert old.outcome == "done" and "comparison_receipt_sha256" not in old.provenance
    item_id = store_item(instance, kind, path, digest, old.note, (provenance or dict)(old.provenance), route=old.route, pages=old.pages,
                         model=old.model, jobs_not_run=not_run.entries(ledger))
    with closing(DoorStore(instance)) as store:
        unit, item = str(uuid7()), store.item(item_id)
        store.started(item, unit, "describe")
        store.finish_description(item, unit, "skipped", "section_map_unavailable", None, None, 1)
    return instance, digest, started


def base_of(stored):
    """What the store holds of the conversion, byte for byte, without the epochs that a request moves."""
    kept = {name: stored[name] for name in ("note", "note_sha256", "note_bytes", "base_note", "convert_pages", "convert_model",
                                            "convert_jobs_not_run")}
    return kept | {"provenance": json.dumps({key: value for key, value in json.loads(stored["provenance"]).items()
                                             if key not in BOOKKEEPING})}


def ledger_of(stored):
    return json.loads(stored["convert_jobs_not_run"]) if stored["convert_jobs_not_run"] else None


def without_answers(provenance):
    return {key: value for key, value in provenance.items() if key != "visual_answers"}


@pytest.mark.parametrize("kind,provenance", [("docx", None), ("pdf", None), ("docx", without_answers)],
                         ids=["docx", "pdf", "not-recorded-what-was-read"])
def test_a_note_with_text_that_a_page_model_read_is_kept_and_the_refusal_says_so(
        tmp_path, monkeypatch, runtime, page_model, caplog, kind, provenance):
    instance, digest, started = drawn(tmp_path, monkeypatch, kind, 2, PAGE, provenance=provenance)
    before, asked = row(instance, digest), list(page_model.asked)
    assert READING in json.loads(before["note"])["markdown"] and before["convert_model"] == "picture" and ledger_of(before) == TIMED_OUT
    replies = answers(monkeypatch, kind)      # a description that would be published, were it asked for
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(instance, tmp_path) as service:
        result = service.again(digest, 10, "request", step="describe")
        [group] = [group for group in summary(service)["groups"] if group["stage"] == "describe"]
    after = row(instance, digest)
    assert READING in result["note"]["markdown"] and base_of(after) == base_of(before)
    assert (after["describe"], result["reason"]) == ("skipped", "section_map_unavailable")
    # The person is told why: the group of the Operations view carries the check, a code that the server knows.
    assert (group["state"], group["reason"], group["check"], group["count"]) == ("skipped", "section_map_unavailable", LOST, 1)
    assert LOST in CHECK_CODES
    [finished] = lines(caplog, "LEGACY_REREAD_FINISHED")
    assert f"outcome=failed reason={LOST}" in finished
    # It is known from the stored base: neither Docling nor a model is asked for anything.
    assert not started and len(replies) == 2 and page_model.asked == asked


def test_a_scan_that_the_local_reader_would_read_in_part_keeps_the_page_models_text(tmp_path, monkeypatch, runtime, page_model):
    page_model.texts[1] = READING + "\nPump 3 is broken.\nThe water level rises."
    instance, digest, _ = drawn(tmp_path, monkeypatch, "pdf", 1, PAGE)
    before = row(instance, digest)
    answers(monkeypatch, "pdf")
    with serving(instance, tmp_path) as service:
        asked = on_granite(monkeypatch, ["The gauge"])      # after the start, which looks for the real one
        result = service.again(digest, 10, "request", step="describe")
    assert "Pump 3 is broken." in result["note"]["markdown"]
    assert base_of(row(instance, digest)) == base_of(before) and not asked


@pytest.mark.parametrize("provenance", [None, lambda stored: stored | {"visual_answers": {"1": " \n"}}], ids=["none-stored", "blank"])
def test_a_picture_in_which_the_page_model_found_no_text_does_not_lock_the_file(
        tmp_path, monkeypatch, runtime, page_model, provenance):
    page_model.texts, page_model.refusal = {}, "model_abstained"
    instance, digest, started = drawn(tmp_path, monkeypatch, "docx", 1, PAGE, provenance=provenance)
    assert page_model.asked and ledger_of(row(instance, digest)) is None
    answers(monkeypatch, "docx")
    with serving(instance, tmp_path) as service:
        assert service.again(digest, 10, "request", step="describe")["reason"] == "described"
    assert started and ledger_of(row(instance, digest)) is None


@pytest.mark.parametrize("kind,pictures,logo,roles,ledger", [
    ("docx", 1, False, ModelRoles(), NOT_SET_UP), ("pdf", 1, False, ModelRoles(), NOT_SET_UP),
    ("docx", 0, True, PAGE, None), ("docx", 1, True, PAGE, TIMED_OUT)],
    ids=["docx-no-page-model", "pdf-no-page-model", "only-a-logo", "a-logo-beside-a-picture-that-timed-out"])
def test_a_published_reread_keeps_the_count_of_what_nobody_read(
        tmp_path, monkeypatch, runtime, page_model, caplog, kind, pictures, logo, roles, ledger):
    page_model.texts.clear()
    instance, digest, started = drawn(tmp_path, monkeypatch, kind, pictures, roles, logo=logo)
    before, asked = row(instance, digest), list(page_model.asked)
    assert ledger_of(before) == ledger
    answers(monkeypatch, kind)
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(instance, tmp_path) as service:
        result = service.again(digest, 10, "request", step="describe")
        assert result["reason"] == "described" and result["stages"]["convert"].get("jobs_not_run") == ledger
    stored = row(instance, digest)
    assert started and page_model.asked == asked and json.loads(stored["provenance"])["reader"] == cmp.READER
    assert stored["convert_jobs_not_run"] == before["convert_jobs_not_run"]
    # Neither is a fact of the new base: no page model took part in it, and the pages were counted by the earlier reader.
    assert (stored["convert_pages"], stored["convert_model"]) == (None, None)
    # What the app shows today, without a page model and with one that may read the whole file.
    with closing(DoorStore(instance)) as store:
        without, today = later_reading.load(store.db), later_reading.load(store.db, reads_whole=lambda digest: True)
    assert [entry.units for entry in without.values()] == ([1] if ledger == TIMED_OUT else [])
    assert [(entry.units, entry.group) for entry in today.values()] == ([(1, True)] if ledger else [])


@pytest.mark.parametrize("refusals,options,granite,left", [
    ({1: "model_timeout"}, {}, False, ["model_timeout"]), ({1: "model_timeout"}, {}, True, []),
    ({1: "model_timeout"}, {"logo": True}, True, []), ({1: "model_timeout", 2: "model_timeout"}, {"scans": [1]}, True, ["model_timeout"]),
    ({1: "native_text_repeated", 2: "model_timeout"}, {"scans": [2]}, True, ["native_text_repeated"]),
    ({1: "model_timeout", 2: "egress_not_allowed"}, {"scans": [2]}, True, ["model_timeout"]),
    ({1: "model_abstained", 2: "model_timeout"}, {"scans": [1]}, True, ["model_timeout"])],
    ids=["granite-off", "granite", "granite-beside-a-logo", "a-figure-timed-out-too", "a-page-without-a-loss-first",
         "a-figure-timed-out-and-the-scan-was-not-allowed", "the-scan-was-judged-empty-and-a-figure-timed-out"])
def test_a_page_that_the_second_local_reader_read_leaves_the_count(
        tmp_path, monkeypatch, runtime, page_model, refusals, options, granite, left):
    page_model.texts, page_model.refusals = {}, refusals
    instance, digest, _ = drawn(tmp_path, monkeypatch, "pdf", len(refusals), PAGE, **options)
    due = [reason for reason in refusals.values() if reason != "model_abstained"]      # what the model looked at and left is not counted
    assert ledger_of(row(instance, digest)) == [{**TIMED_OUT[0], "reason": reason, "units": due.count(reason)} for reason in dict.fromkeys(due)]
    answers(monkeypatch, "pdf")
    with serving(instance, tmp_path) as service:
        asked = on_granite(monkeypatch, ["The gauge"]) if granite else []      # after the start, which looks for the real one
        assert service.again(digest, 10, "request", step="describe")["reason"] == "described"
        groups = [(group["reason"], group["count"]) for group in summary(service)["groups"]]
    stored = row(instance, digest)
    assert len(asked) == granite and ("The gauge" in json.loads(stored["note"])["markdown"]) == granite
    assert ledger_of(stored) == ([{**TIMED_OUT[0], "reason": reason} for reason in left] or None)
    assert groups == [("pages_unread", 1)] * ("model_timeout" in left)      # no reading by a page model is offered for a page that was read


# A word under a reading aid, which neither reader keeps, and a link to a web page, whose address only the earlier reader writes.
RUBY = ("Before </w:t></w:r><w:r><w:ruby><w:rubyPr/><w:rt><w:r><w:t>furigana</w:t></w:r></w:rt><w:rubyBase><w:r><w:t>kanjiword</w:t></w:r>"
        "</w:rubyBase></w:ruby></w:r><w:r><w:t>after.")
LINK = ('The </w:t></w:r><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> HYPERLINK "https://prices.example.com/list?a=1" '
        '</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>price list</w:t></w:r><w:r>'
        '<w:fldChar w:fldCharType="end"/></w:r><w:r><w:t> holds.')
ROWS = [["Item", "Count"], ["Steel", "10"], ["Iron", "20"], ["Steel", "20"]]
MARKS = [["R&amp;D", "Count"], *ROWS[1:]]      # the new note writes a sign in a table as HTML does


@pytest.mark.parametrize("options", [
    {"more": [("Pump 3 is broken.", None)]}, {"more": [(LINK, "The price list holds."), (LINK, None)]}, {"table": (ROWS, ROWS[:-1])},
    {"table": ([["10", "10"], ["20", "20"]], [["10"], ["20"]])},
    {"more": [(RUBY, "Before after."), ("Term.", "10.1 Term.")], "table": (ROWS, [*ROWS[:1], ["Steel", ""], *ROWS[2:]])}],
    ids=["a-paragraph", "one-of-two-equal-lines-with-a-link", "a-row-whose-values-stand-in-other-rows", "a-column-equal-to-another",
         "a-number-that-the-number-of-a-clause-contains"])
def test_a_reread_that_leaves_out_text_of_the_note_is_not_published_and_the_refusal_says_so(
        tmp_path, monkeypatch, runtime, page_model, caplog, options):
    page_model.texts.clear()
    instance, digest, started = drawn(tmp_path, monkeypatch, "docx", 1, PAGE, **options)
    before = row(instance, digest)
    assert ledger_of(before) == TIMED_OUT
    replies = answers(monkeypatch, "docx")      # a description that would be published, were it asked for
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(instance, tmp_path) as service:
        assert service.again(digest, 10, "request", step="describe")["reason"] == "section_map_unavailable"
        [group] = [group for group in summary(service)["groups"] if group["stage"] == "describe"]
    after = row(instance, digest)
    assert base_of(after) == base_of(before)
    assert (group["state"], group["reason"], group["check"], group["count"]) == ("skipped", "section_map_unavailable", TEXT_LOST, 1)
    assert TEXT_LOST in CHECK_CODES
    [finished] = lines(caplog, "LEGACY_REREAD_FINISHED")
    assert f"outcome=failed reason={TEXT_LOST}" in finished
    assert started and len(replies) == 2 and not (instance / docling_route.FOLDER / f"{digest}.{after['epoch']}.json").exists()


def no_copy(*_):
    raise ValueError("invented")


@pytest.mark.parametrize("kind,options,copy", [
    ("docx", {"more": [(RUBY, "Before after.")]}, None),
    ("docx", {"more": [(RUBY, "Before after."), (LINK, "The price list holds.")], "table": (MARKS, MARKS)}, None),
    ("docx", {"table": (ROWS, ROWS)}, no_copy), ("pdf", {"turned": [1]}, None)],
    ids=["a-word-that-both-readers-lose", "the-same-beside-a-table-and-a-link", "the-copy-for-docling-failed", "a-scan-that-stands-turned"])
def test_a_reread_that_loses_nothing_of_the_note_is_published_and_counts_what_it_left_out(
        tmp_path, monkeypatch, runtime, page_model, kind, options, copy):
    instance, digest, _ = drawn(tmp_path, monkeypatch, kind, 1, ModelRoles(), **options)
    assert ledger_of(row(instance, digest)) == NOT_SET_UP and "kanjiword" not in row(instance, digest)["note"]
    if copy:
        monkeypatch.setattr(docx_copy, "word_copy", copy)
    answers(monkeypatch, kind)
    with serving(instance, tmp_path) as service:
        assert service.again(digest, 10, "request", step="describe")["reason"] == "described"
    assert ledger_of(row(instance, digest)) == [*NOT_SET_UP, {"job": "read_pages", "reason": "text_incomplete", "units": 1}]
    with closing(DoorStore(instance)) as store:      # the file is "Partly read", and no reading by a page model is offered for it
        assert [(entry.units, entry.cut, entry.group) for entry in later_reading.load(store.db).values()] == [(1, 1, False)]


def test_the_numbers_that_the_earlier_reader_gave_a_list_are_no_text_to_lose(tmp_path):
    path = tmp_path / "clauses.docx"
    path.write_bytes(word_file(clause("Subject"), "<w:p><w:r><w:t>Plain between</w:t></w:r></w:p>", clause("Liability")))
    old = door_steps._earlier_convert({"kind": "docx", "source": str(path), "sha256": sha256(path.read_bytes()).hexdigest(), "epoch": 0},
                                      ModelRoles(), quiet)
    item, text = {"note": json.dumps(old.note), "provenance": json.dumps(old.provenance)}, old.note["markdown"]
    assert "1. Liability" in text      # it counts each run of clauses from 1; in the file this is clause 2
    assert not door_steps._loses_text(item, {"markdown": text.replace("1. Liability", "2. Liability")})
    assert door_steps._loses_text(item, {"markdown": text.replace("Liability", "")})


@pytest.mark.parametrize("mark", ["- ", "## "])
def test_a_numbered_line_of_digits_only_is_not_lost_when_the_new_note_marks_it_otherwise(tmp_path, mark):
    path = tmp_path / "years.docx"
    path.write_bytes(word_file(clause("2023"), "<w:p><w:r><w:t>Plain between</w:t></w:r></w:p>", clause("2024")))
    old = door_steps._earlier_convert({"kind": "docx", "source": str(path), "sha256": sha256(path.read_bytes()).hexdigest(), "epoch": 0},
                                      ModelRoles(), quiet)
    item, text = {"note": json.dumps(old.note), "provenance": json.dumps(old.provenance)}, old.note["markdown"]
    assert "1. 2023" in text and "1. 2024" in text
    new = text.replace("1. 2023", mark + "1. 2023").replace("1. 2024", mark + "2. 2024")
    assert mark + "2. 2024" in new and not door_steps._loses_text(item, {"markdown": new})
    assert door_steps._loses_text(item, {"markdown": new.replace("2. 2024", "2. ")})


@pytest.mark.parametrize("typed,earlier,docling", [
    ("<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>1. Subject</w:t></w:r></w:p>", "**1\\. Subject**", "1\\. Subject"),
    ('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>1.2. Subject</w:t></w:r></w:p>', "# 1\\.2. Subject", "# 1.2. Subject")],
    ids=["a-bold-paragraph", "a-heading"])
def test_a_number_that_a_person_typed_is_not_lost_when_the_two_readers_mark_it_differently(tmp_path, typed, earlier, docling):
    path = tmp_path / "contract.docx"
    path.write_bytes(word_file("<w:p><w:r><w:t>Plain before</w:t></w:r></w:p>", typed, "<w:p><w:r><w:t>Plain after</w:t></w:r></w:p>"))
    old = door_steps._earlier_convert({"kind": "docx", "source": str(path), "sha256": sha256(path.read_bytes()).hexdigest(), "epoch": 0},
                                      ModelRoles(), quiet)
    item, text = {"note": json.dumps(old.note), "provenance": json.dumps(old.provenance)}, old.note["markdown"]
    assert text.count(earlier) == 1
    assert not door_steps._loses_text(item, {"markdown": text.replace(earlier, docling)})
    assert door_steps._loses_text(item, {"markdown": text.replace(earlier, "")})


def test_a_short_word_is_looked_for_as_a_whole_one(tmp_path):
    path = tmp_path / "answers.docx"
    path.write_bytes(word_file(*(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in ("Agreed", "No", "Signed in Oslo", "Мой край"))))
    old = door_steps._earlier_convert({"kind": "docx", "source": str(path), "sha256": sha256(path.read_bytes()).hexdigest(), "epoch": 0},
                                      ModelRoles(), quiet)
    item, text = {"note": json.dumps(old.note), "provenance": json.dumps(old.provenance)}, old.note["markdown"]
    assert "\nNo\n" in text
    lost = text.replace("\nNo\n", "\nNotes of the meeting\n")
    assert door_steps._loses_text(item, {"markdown": lost})                                         # "No" is not in "Notes"
    assert not door_steps._loses_text(item, {"markdown": lost.replace("Notes", "No: notes")})       # but it may stand in a longer line,
    assert not door_steps._loses_text(item, {"markdown": text.replace("\nNo\n", "\nN o\n").replace("in Oslo", "inOslo by both")})    # or be spaced otherwise
    assert not door_steps._loses_text(item, {"markdown": unicodedata.normalize("NFD", text).replace("\nNo\n", "\nNo.\n")})


@pytest.mark.parametrize("written, earlier, docling, other", [
    (["第一行", "第二行"], "第一行\n\n第二行", "第一行第二行", "第一行第三行"),                                     # no spaces in this script
    (["บรรทัดหนึ่ง", "บรรทัดสอง"], "บรรทัดหนึ่ง\n\nบรรทัดสอง", "บรรทัดหนึ่งบรรทัดสอง", "บรรทัดหนึ่ง"),
    (["перено-</w:t></w:r><w:r><w:br/></w:r><w:r><w:t>сить"], "перено-\\\nсить", "переносить", "переносчик"),
    (["No"], "\nNo\n", "\nNotes: No\n", "\nNotes, Nora\n")], ids=["chinese", "thai", "a-word-broken-by-a-hyphen", "a-later-whole-word"])
def test_the_ends_of_a_word_are_asked_for_only_where_words_have_ends(tmp_path, written, earlier, docling, other):
    path = tmp_path / "lines.docx"
    path.write_bytes(word_file(*(f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>" for text in ("Before", *written, "After"))))
    old = door_steps._earlier_convert({"kind": "docx", "source": str(path), "sha256": sha256(path.read_bytes()).hexdigest(), "epoch": 0},
                                      ModelRoles(), quiet)
    item, text = {"note": json.dumps(old.note), "provenance": json.dumps(old.provenance)}, old.note["markdown"]
    assert earlier in text and not door_steps._loses_text(item, {"markdown": text.replace(earlier, docling)})
    assert door_steps._loses_text(item, {"markdown": text.replace(earlier, other)})


@pytest.mark.parametrize("after", [f"<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>Total</w:t></w:r></w:p>", clause("Total"),
                                   '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>Total</w:t></w:r></w:p>'],
                         ids=["bold", "list-item", "heading"])
def test_a_line_that_ends_with_a_hyphen_takes_no_line_after_it_that_only_one_reader_marks(tmp_path, after):
    path = tmp_path / "act.docx"
    path.write_bytes(word_file("<w:p><w:r><w:t>Work done in the year-</w:t></w:r></w:p>", after, "<w:p><w:r><w:t>Signed</w:t></w:r></w:p>"))
    old = door_steps._earlier_convert({"kind": "docx", "source": str(path), "sha256": sha256(path.read_bytes()).hexdigest(), "epoch": 0},
                                      ModelRoles(), quiet)
    item, text = {"note": json.dumps(old.note), "provenance": json.dumps(old.provenance)}, old.note["markdown"]
    marked = next(line for line in text.splitlines() if "Total" in line)
    assert marked != "Total" and not door_steps._loses_text(item, {"markdown": text.replace(marked, "Total")})
    assert door_steps._loses_text(item, {"markdown": text.replace(marked, "")})


def test_a_failed_description_after_a_reread_keeps_the_old_base_and_its_ledger(tmp_path, monkeypatch, runtime, page_model, caplog):
    page_model.texts.clear()
    instance, digest, _ = drawn(tmp_path, monkeypatch, "docx", 1, PAGE)
    before = row(instance, digest)
    assert ledger_of(before) == TIMED_OUT

    def failed(*args, **kwargs):
        raise harness_enrich.HarnessFailure("section_map_invalid", "invalid")

    monkeypatch.setattr(harness_enrich, "run", failed)
    monkeypatch.setitem(methods.READING, "docx", 2)
    with caplog.at_level(logging.INFO, logger="memory_os.door"), serving(instance, tmp_path) as service:
        assert service.again(digest, 10, "request", step="describe")["reason"] == "attempts_exhausted"
    assert "outcome=done" in lines(caplog, "LEGACY_REREAD_FINISHED")[0]
    after = row(instance, digest)
    assert base_of(after) == base_of(before)
    assert (after["convert_method"], after["describe_method"], after["describe_rules"]) == (1, None, None)      # the text that stays, its mark


def test_the_base_that_a_capped_description_keeps_has_its_ledger_too(tmp_path, monkeypatch, runtime, page_model):
    page_model.texts.clear()
    instance, digest, _ = drawn(tmp_path, monkeypatch, "docx", 1, PAGE)
    answers(monkeypatch, "docx")
    with serving(instance, tmp_path) as service:
        service.fault = Fault(digest, "describe", "cap")
        assert service.again(digest, 10, "first", step="describe")["reason"] == "described_capped"
        capped = row(instance, digest)
        assert capped["base_note"] is not None and ledger_of(capped) == TIMED_OUT
        service.fault = None
        answers(monkeypatch, "docx")
        assert service.again(digest, 10, "second", step="describe")["reason"] == "described"
    assert ledger_of(row(instance, digest)) == TIMED_OUT
