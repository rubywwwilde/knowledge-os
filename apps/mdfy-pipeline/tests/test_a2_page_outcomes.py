"""SPEC-327 B2.5: what became of each picture, read from the receipts, and when a later reading may take the place of the stored note.
The table is checked on receipts in the form the converters write; images, a scanned PDF and an Office file also go through the real
converters with a stub for the Docling worker, so the form is the real one. Invented files, no model."""

import base64
import copy
import hashlib
import io
import json

import pytest
from PIL import Image

from memory_os import page_outcomes
from memory_os.converters import docling_comparison as cmp, docling_office_trial as office, granite_route
from memory_os.model_roles import ModelError, Role
from memory_os.not_run import NOT_DUE, collecting
from memory_os.page_gate import OUTAGE
from memory_os.page_outcomes import Verdict, compare
import test_harness_amendment10 as a10
from test_docling_image_trial import granite_off, granite_on, ocr_worker, recorded_roles, run_default, source_image  # noqa: F401 - a fixture
from test_docling_default import isolated_route  # noqa: F401 - a fixture

DIGEST, UNIT, VERSIONS = "d" * 64, "u", {"docling": "2.99.0"}
OFFICE, WEB = ("docx", "pptx", "xlsx", "pdf"), ("html", "epub")
AWAY = "model_unreachable"


def report_of(kind, outcomes, parts=None, granite=()):
    """A receipt with these outcomes in the file's order; an image: `(text, description)` for each of its pictures."""
    report = {"source_sha256": DIGEST, "kind": kind, "epoch": 1, "unit": UNIT, "note_sha256": "n", "status": "ready", "versions": VERSIONS, "items": []}
    if kind == "image":
        report["image"] = {"pixels": {str(n): {} for n in range(1, len(outcomes) + 1)}, "visual": [
            {"picture": n, "mode": mode, "outcome": outcome} for mode, index in (("scan", 0), ("describe", 1))
            for n, pair in enumerate(outcomes, 1) for outcome in [pair[index]]],
            "granite": {"pictures": {str(n): {"outcome": "read"} for n in granite}}}
    elif kind in WEB:
        report["items"] = [{"id": f"i{n}", "location": {"pictures": [{"slot": f"s{n}", "start_byte": n * 10, "outcome":
                           {"text": "words"} if outcome == "read" else {"reason": outcome}}]}} for n, outcome in enumerate(outcomes, 1)]
    else:
        parts = parts or [f"media/{n}.png" for n in range(len(outcomes))]
        report["office"] = {"unread": {}, "slots": [
            {"picture": n, "occurrence": n, "outcome": outcome, "media_part": part,
             **({"page": n, "bbox": {"l": 0, "t": 0, "r": 100, "b": 50}, "media_part": None} if kind == "pdf" else {})}
            for n, (outcome, part) in enumerate(zip(outcomes, parts, strict=True), 1)]}
        if kind == "pdf":
            report["office"]["granite"] = {"pages": {str(n): {"outcome": "read"} for n in granite}}
            report["items"] = [{"id": f"full-page-scan:{n}", "location": {"page": n, "picture": n}} for n in granite]
    return report


def stored(folder, report):
    """Write the receipt and read it back, bound as the note's provenance binds it."""
    data = json.dumps(report).encode()
    (folder / f"{report['source_sha256']}.{report['epoch']}.json").write_bytes(data)
    saved = {"epoch": report["epoch"], "unit": report["unit"], "note_sha256": report["note_sha256"],
             "comparison_receipt_sha256": hashlib.sha256(data).hexdigest()}
    return page_outcomes.read(folder, report["source_sha256"], report["kind"], saved, report["note_sha256"])


def judged(folder, kind, before, after, cut_before=0, cut_now=(), **options):
    return compare(stored(folder, report_of(kind, before, **options)), stored(folder, report_of(kind, after, **options)), cut_before, cut_now)


# --- the table --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", OFFICE + WEB)
def test_5a_the_table_of_states(tmp_path, kind):
    read, three = "read", ["read"] * 3
    away = three + [AWAY] * 2
    assert stored(tmp_path, report_of(kind, away)).outage == 2
    assert judged(tmp_path, kind, away, three + [read, read]) == Verdict(None, 2, 0)
    for lost in ("model_refused", "model_timeout", "model_abstained", "a_reason_of_tomorrow"):
        assert judged(tmp_path, kind, away, [lost, read, read, read, read]) == Verdict("loss", 2, 1)
    assert judged(tmp_path, kind, away, three + [read, AWAY]) == Verdict(None, 1, 0)
    assert judged(tmp_path, kind, away, three + ["model_abstained", AWAY]) == Verdict(None, 1, 0)
    assert judged(tmp_path, kind, away, three + ["model_refused", "model_timeout"]) == Verdict("no_gain", 0, 0)
    assert judged(tmp_path, kind, three + ["model_abstained", AWAY], three + [AWAY, read]) == Verdict("loss", 1, 1)
    assert judged(tmp_path, kind, ["model_abstained", AWAY], [read, read]) == Verdict(None, 1, 0)


@pytest.mark.parametrize("kind", OFFICE + WEB)
def test_only_an_outage_makes_a_file_a_candidate(tmp_path, kind):
    for outcome in ["read", "model_refused", "model_abstained", "model_budget", "egress_not_allowed", *NOT_DUE]:
        assert stored(tmp_path, report_of(kind, [outcome])).outage == 0, outcome
    for outcome in OUTAGE:
        assert stored(tmp_path, report_of(kind, [outcome])).outage == 1


@pytest.mark.parametrize("kind", ("pptx", "xlsx"))
def test_5a_a_repeated_picture_has_the_state_of_its_twin(tmp_path, kind):
    twice = {"parts": ["media/a.png", "media/a.png"]}
    assert judged(tmp_path, kind, [AWAY, "read"], ["read", "not_issued"], **twice) == Verdict(None, 1, 0)
    assert judged(tmp_path, kind, ["read", "not_issued"], [AWAY, "not_issued"], **twice) == Verdict("loss", 0, 2)
    assert stored(tmp_path, report_of(kind, [AWAY, "not_issued"], **twice)).outage == 2
    # A picture of its own that was not asked for is unread, whatever stands beside it.
    assert judged(tmp_path, kind, ["read", AWAY], ["not_issued", "read"]) == Verdict("loss", 1, 1)


@pytest.mark.parametrize("kind", ("docx", "pdf"))
def test_a_picture_that_was_not_asked_for_has_no_twin_in_these_kinds(tmp_path, kind):
    options = {"parts": ["media/a.png", "media/a.png"]} if kind == "docx" else {}
    assert judged(tmp_path, kind, ["read", AWAY], ["not_issued", "read"], **options) == Verdict("loss", 1, 1)


def test_5a_a_scan_that_the_second_reader_read_is_read(tmp_path):
    entry = stored(tmp_path, report_of("pdf", [AWAY], granite=[1]))
    assert entry.outage == 0 and entry.pictures[1].state == "read"
    before = stored(tmp_path, report_of("pdf", ["read", AWAY]))
    after = stored(tmp_path, report_of("pdf", [AWAY, "read"], granite=[1]))
    assert compare(before, after) == Verdict("loss", 1, 1)      # from the page model's text to the second reader's alone


@pytest.mark.parametrize("kind", OFFICE + WEB)
def test_5a_a_text_that_is_now_cut_short_is_a_loss(tmp_path, kind):
    before, after = ["read", AWAY], ["read", "read"]
    assert judged(tmp_path, kind, before, after, 0, [(1, "scan")]) == Verdict("loss", 1, 1)
    assert judged(tmp_path, kind, before, after, 1, [(1, "scan")]) == Verdict(None, 1, 0)      # it was cut short before
    assert judged(tmp_path, kind, before, after, 0, [(2, "scan")]) == Verdict(None, 1, 0)      # a gain, although it is cut short
    assert judged(tmp_path, kind, before, after, 0, [(None, "scan")]).refusal == "loss"        # one that is not known counts


def test_5a_an_images_text_and_description_are_judged_apart(tmp_path):
    case = lambda before, after, **options: judged(tmp_path, "image", [before], [after], **options)   # noqa: E731
    assert stored(tmp_path, report_of("image", [("read", AWAY)])).outage == 1
    assert stored(tmp_path, report_of("image", [(AWAY, "read")])).outage == 1
    assert stored(tmp_path, report_of("image", [(AWAY, AWAY)], granite=[1])).outage == 1
    assert stored(tmp_path, report_of("image", [(AWAY, "read")], granite=[1])).outage == 0
    assert stored(tmp_path, report_of("image", [("read", "model_refused")])).outage == 0
    assert case((AWAY, "read"), ("read", "model_refused")) == Verdict("loss", 1, 1)
    assert case((AWAY, "read"), ("read", "read")) == Verdict(None, 1, 0)
    assert case(("read", AWAY), (AWAY, "read")) == Verdict("loss", 1, 1)
    assert case(("read", AWAY), ("read", "read")) == Verdict(None, 1, 0)
    assert case((AWAY, AWAY), ("model_refused", "read"), granite=[1]) == Verdict(None, 1, 0)   # the second reader's text stands


# --- 5c: what cannot be judged ------------------------------------------------------------------------------------------------------

def test_5c_what_cannot_be_judged_is_not_comparable(tmp_path):
    good = report_of("pdf", ["read", AWAY])
    before = stored(tmp_path, good)

    def other(change):
        report = copy.deepcopy(report_of("pdf", ["read", "read"]))
        change(report)
        return compare(before, stored(tmp_path, report)).refusal

    assert other(lambda report: None) is None
    assert other(lambda report: report.update(versions={"docling": "3"})) == "not_comparable"
    assert other(lambda report: report.update(status="held")) == "not_comparable"
    assert other(lambda report: report["office"]["slots"].pop()) == "not_comparable"
    assert other(lambda report: report["office"]["slots"][0].update(page=2)) == "not_comparable"
    assert other(lambda report: report["office"]["slots"][0]["bbox"].update(r=140)) == "not_comparable"
    assert other(lambda report: report["office"]["slots"][0]["bbox"].update(r=100.0004)) is None    # the layout model's last digits
    assert compare(None, before).refusal == compare(before, None).refusal == "not_comparable"


@pytest.mark.parametrize("what", ["absent", "changed", "not json", "another note", "another unit", "the earlier reader", "no provenance"])
def test_5c_a_receipt_that_is_not_the_notes_is_no_receipt(tmp_path, what):
    report = report_of("docx", [AWAY])
    data = json.dumps(report).encode()
    path = tmp_path / f"{DIGEST}.1.json"
    path.write_bytes(data)
    saved = {"epoch": 1, "unit": UNIT, "note_sha256": "n", "comparison_receipt_sha256": hashlib.sha256(data).hexdigest()}
    look = lambda note="n": page_outcomes.read(tmp_path, DIGEST, "docx", saved, note)   # noqa: E731
    assert look().outage == 1
    note = "n"
    if what == "absent":
        path.unlink()
    elif what == "changed":
        path.write_bytes(data + b" ")
    elif what == "not json":
        path.write_bytes(b"{")
        saved["comparison_receipt_sha256"] = hashlib.sha256(b"{").hexdigest()
    elif what == "another note":
        note = "m"
    elif what == "another unit":
        saved["unit"] = "v"
    elif what == "the earlier reader":
        saved = {"reader": "docx", "epoch": 1}
    else:
        saved = None
    assert look(note) is None


def test_the_receipt_of_a_description_alone_is_the_one_of_its_base(tmp_path):
    report = report_of("docx", [AWAY])
    stored(tmp_path, report)
    data = (tmp_path / f"{DIGEST}.1.json").read_bytes()
    saved = {"epoch": 9, "base_epoch": 1, "unit": UNIT, "note_sha256": "n", "comparison_receipt_sha256": hashlib.sha256(data).hexdigest()}
    assert page_outcomes.read(tmp_path, DIGEST, "docx", saved, "n").outage == 1


# --- the real converters ------------------------------------------------------------------------------------------------------------

TEXT = {"text": "Page model words", "claims": [], "credits": []}
SCENE = {"kind": "scene", "summary": "", "prose": "Two blue rectangles.", "nodes": [], "edges": [], "callouts": [],
         "chart": {"unit": "", "categories": [], "series": []}}


def photo(tmp_path, monkeypatch, name, scan, describe):
    """One photo with printed words through the image route: what each of its two requests answers, or the reason it fails with."""
    answers = [scan, describe]

    def ask(self, *args, **kwargs):
        answer = answers.pop(0)
        if isinstance(answer, str):
            raise ModelError(answer)
        return copy.deepcopy(answer)

    monkeypatch.setattr(Role, "ask", ask)
    with collecting() as counted:
        note, report, proof = run_default(tmp_path / name, source_image(), recorded_roles())
    found = page_outcomes.read(tmp_path / name, report["source_sha256"], "image", proof, report["note_sha256"])
    assert found is not None
    return note, found, dict(counted)


@pytest.fixture(params=[False, True], ids=["ocr", "granite"])
def second_reader(request, monkeypatch):
    ocr_worker(monkeypatch)
    if request.param:
        granite_on(monkeypatch)
    return request.param


def test_a_photo_that_arrives_during_an_outage_is_counted_and_a_reading_brings_both(tmp_path, monkeypatch, second_reader):
    note, before, counted = photo(tmp_path, monkeypatch, "before", AWAY, AWAY)
    assert ("Granite reading" in note) == second_reader
    assert counted == {AWAY: 1} and before.outage == (1 if second_reader else 2)
    note, after, counted = photo(tmp_path, monkeypatch, "after", TEXT, SCENE)
    assert counted == {} and compare(before, after) == Verdict(None, 1 if second_reader else 2, 0)
    # A reading that brings the description keeps the text that was there.
    _, refused, _ = photo(tmp_path, monkeypatch, "refused", "model_refused", SCENE)
    assert compare(before, refused) == Verdict(None, 1, 0)
    if second_reader:
        granite_route.reset()
        _, without, _ = photo(tmp_path, monkeypatch, "without", "model_refused", SCENE)
        assert compare(before, without) == Verdict("loss", 1, 1)


def test_a_photo_whose_description_alone_was_lost_is_counted(tmp_path, monkeypatch, second_reader):
    _, before, counted = photo(tmp_path, monkeypatch, "before", TEXT, AWAY)
    assert counted == {AWAY: 1} and before.outage == 1
    _, after, _ = photo(tmp_path, monkeypatch, "after", TEXT, SCENE)
    assert compare(before, after) == Verdict(None, 1, 0)
    _, worse, _ = photo(tmp_path, monkeypatch, "worse", "model_timeout", SCENE)
    assert compare(before, worse) == Verdict("loss", 1, 1)      # also where the second reader read it: the page model's text is gone


def test_a_photo_whose_text_alone_was_lost_is_counted_unless_the_second_reader_read_it(tmp_path, monkeypatch, second_reader):
    _, before, counted = photo(tmp_path, monkeypatch, "before", AWAY, SCENE)
    assert (counted, before.outage) == (({}, 0) if second_reader else ({AWAY: 1}, 1))
    if not second_reader:
        _, worse, _ = photo(tmp_path, monkeypatch, "worse", TEXT, "model_refused")
        assert compare(before, worse) == Verdict("loss", 1, 1)
        _, after, _ = photo(tmp_path, monkeypatch, "after", TEXT, SCENE)
        assert compare(before, after) == Verdict(None, 1, 0)


@pytest.mark.parametrize("answer", ["model_refused", "model_abstained"])
def test_a_working_model_that_refuses_or_says_nothing_starts_no_reading(tmp_path, monkeypatch, second_reader, answer):
    _, found, counted = photo(tmp_path, monkeypatch, "before", TEXT, answer)
    assert found.outage == 0 and not OUTAGE & counted.keys()


def away(*args, **kwargs):
    raise ModelError(AWAY)


def test_a_full_page_scan_that_the_second_reader_read_waits_for_nothing(tmp_path, monkeypatch, isolated_route):  # noqa: F811
    """A scanned PDF page through the real route during an outage: with the second reader nothing is left, without it one picture is."""
    from test_scan_merge import original
    from test_harness_amendment10_kinds import EPOCH, quiet, receipts, written
    png, source = original("pdf", ["Fictional line"])
    page = io.BytesIO()
    Image.open(io.BytesIO(png)).resize((1190, 1684)).save(page, "PNG")      # the worker's crop has two pixels to a point
    path, digest = written(tmp_path, "scan.pdf", source)
    place = lambda top, bottom: {"page": 1, "bbox": {"l": 0, "r": 595, "t": top, "b": bottom, "coord_origin": "TOPLEFT"}}   # noqa: E731

    def worker(trial, kind, raw, **options):
        items = [{"id": "full-page-scan:1", "kind": "picture", "supplement": True, "image": base64.b64encode(page.getvalue()).decode(), "location": place(0, 842)},
                 {"id": "#/texts/0", "kind": "paragraph", "text": "Fictional line", "location": place(10, 32)}]
        return {"items": items, "chunks": [[item["id"]] for item in items], "versions": a10.VERSIONS,
                "metrics": {"transport_sha256": hashlib.sha256(raw).hexdigest()}}

    monkeypatch.setattr(cmp, "read_worker", worker)
    monkeypatch.setattr(Role, "ask", away)
    for second in (False, True):
        if second:
            granite_on(monkeypatch)
        folder = receipts(tmp_path)
        trial = cmp.Trial(folder, folder / "python", folder / "tokenizer", office.MODE, default=True)
        with collecting() as counted:
            note, _, proof = cmp.prepare_office(trial, path, "pdf", digest, EPOCH, a10.UNIT, recorded_roles(), quiet)
        found = page_outcomes.read(folder, digest, "pdf", proof, hashlib.sha256(note.encode()).hexdigest())
        assert ("Granite reading" in note) == second
        assert (dict(counted), found.outage) == (({}, 0) if second else ({AWAY: 1}, 1))


def test_an_office_receipt_of_the_real_route_is_understood(tmp_path, monkeypatch, isolated_route):  # noqa: F811
    data = a10.files.docx(["First paragraph.", "Second paragraph."], pictures=[a10.files.png(1)])
    answers = {"before": away, "after": lambda *a, **k: copy.deepcopy(TEXT)}
    found = {}
    for name, ask in answers.items():
        monkeypatch.setattr(Role, "ask", ask)
        with collecting() as counted:
            row, _, folder = a10.stored(tmp_path, monkeypatch, "docx", data, a10.docx_items(), roles=recorded_roles())
        assert dict(counted) == ({AWAY: 1} if name == "before" else {})
        found[name] = page_outcomes.read(folder, row["sha256"], "docx", json.loads(row["provenance"]), row["note_sha256"])
    assert found["before"].outage == 1 and compare(found["before"], found["after"]) == Verdict(None, 1, 0)
