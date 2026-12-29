"""A person starts a described file again for the pictures nobody read, and the page model cannot be asked: the stored note, which has the
text of the others and the description, stays. A change of the model or of its rule still replaces the text. Invented files; the page
model is a loopback stub; Docling and the description's container are doubles."""

import base64
import hashlib
import json
import shutil
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import docx_fixtures
import pptx_fixtures
import pytest
import sheet_fixtures

import spec118_pictures
import spec121_support
import test_local_document
from memory_os import door_steps, later_reading, model_roles, not_run, page_gate, page_outcomes
from memory_os.converters import docling_comparison, docling_image_trial, docling_input, local_document
from memory_os.door import DoorError, DoorHooks
from memory_os.door_store import DoorStore
from memory_os.notes import render_note
from test_a2_later_reading import (OPERATION, RULE, consistent, convert_stub, described, groups, made_cloud, page,  # noqa: F401
                                   stand, wait_for, without_pages)
from test_door import Hold
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_waiting_key import keyed, put

INVALID = "model_answer_invalid"
MOVED = {"epoch", "stage_at", "provenance", "publication_seq"}      # what a start that changed nothing still moves


def four_read(stand, monkeypatch, *, script=None):
    """A described file: the page model read four of its five pictures and could make nothing of the last one."""
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script=script or {5: INVALID}))
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
    row = stand.row(digest)
    assert row["note"].count("Visible words.") == 4 and "Described." in row["note"] and stand.lost(digest) == {(script or {5: INVALID})[5]: 1}
    return digest, row


def press(service, stand, digest):
    """What "Retry now" of the group sends; returns when the conversion has ended and the description too."""
    before = stand.row(digest)["epoch"]
    service.again(digest, 0, OPERATION)
    wait_for(lambda: (row := stand.row(digest))["epoch"] > before and row["convert"] == "done" and row["describe"] != "waiting")
    with service.changed:      # the files of a conversion that was not published go after the commit, before the worker lets go of this
        pass


def stays(stand, digest, before, reason):
    after = stand.row(digest)
    left = {"convert_jobs_not_run"} if reason not in before["convert_jobs_not_run"] else set()      # the count takes the reason of now
    assert {name for name in after if after[name] != before[name]} == MOVED | left
    assert stand.lost(digest) == {reason: 1}
    old, new = json.loads(before["provenance"]), json.loads(after["provenance"])
    assert new == {**old, "epoch": after["epoch"], "base_epoch": old["epoch"]}
    if "comparison_receipt_sha256" in old:
        consistent(stand, digest)


@pytest.mark.parametrize("away", ["cloud-503", "local-closed", "cloud-401"])
def test_a_note_with_read_pictures_and_a_description_stays_when_the_page_model_is_away(stand, monkeypatch, away):  # noqa: F811
    runs = described(monkeypatch, stand)
    if away.startswith("cloud"):
        made_cloud(stand)
    digest, before = four_read(stand, monkeypatch)
    with stand.door() as service:
        if away == "local-closed":
            stand.page.down()
        else:
            stand.page.status = int(away[-3:])
        press(service, stand, digest)
        stays(stand, digest, before, {"cloud-503": "model_unavailable", "local-closed": "model_unreachable", "cloud-401": "model_refused"}[away])
        assert len(runs) == 1 and [group["count"] for group in groups(service, "pages_unread")] == [1]      # still offered
        # The feed a reader follows: the note that stood is the note of the new epoch, and its description too.
        feed = [(change, fields.get("step"), fields.get("note_sha256"), fields.get("route"), fields.get("outcome"))
                for _, change, fields in stand.events() if fields.get("epoch") == stand.row(digest)["epoch"]]
        base = json.loads(before["provenance"])["note_sha256"]
        assert feed == [("step_started", "convert", None, None, None), ("converted", None, None, None, None), ("note_written", None, base, None, None),
                        ("step_finished", "convert", None, "reused", "done"), ("step_started", "describe", None, None, None),
                        ("described", "describe", None, None, None), ("note_written", "describe", before["note_sha256"], None, None),
                        ("step_finished", "describe", None, None, "done")]
        stand.page.status = 200
        stand.page.up()
        press(service, stand, digest)
        assert stand.read_whole(digest) and stand.row(digest)["note"].count("Visible words.") == 5 and len(runs) == 2
        consistent(stand, digest)


def test_a_press_without_the_page_models_key_is_refused_before_anything_starts(stand, monkeypatch):  # noqa: F811
    runs = described(monkeypatch, stand)
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    put(place, var="PAGES_KEY")
    digest, _ = four_read(stand, monkeypatch)
    asked, events = stand.page.asked, len(stand.events())
    place.unlink()
    before = stand.row(digest), stand.files()
    with stand.door() as service:
        with pytest.raises(DoorError) as refused:
            service.again(digest, 0, OPERATION)
        assert (refused.value.status, refused.value.code) == (409, "key_missing")
    assert (stand.row(digest), stand.files()) == before and (stand.page.asked, len(stand.events()), len(runs)) == (asked, events, 1)


def test_a_file_that_has_nothing_to_lose_may_be_started_without_the_key(stand):  # noqa: F811
    made_cloud(stand)
    keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        before = stand.row(digest)["epoch"]
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.row(digest)["epoch"] > before and stand.lost(digest) == {"key_missing": 5})


def test_the_note_stays_too_when_the_service_was_stopped_after_the_press(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    digest, before = four_read(stand, monkeypatch)
    with closing(DoorStore(stand.instance)) as store:
        for _ in range(2):      # pressed, stopped, pressed again: no conversion has run
            store.restart(before["item_id"])
    stand.page.down()
    hold = Hold()
    with stand.door(hooks=DoorHooks(post_start=hold)) as service:
        assert hold.entered.wait(10)
        assert service.get(digest, 0, OPERATION)["previous_note"] == {"epoch": before["epoch"], "note": json.loads(before["note"])}
        hold.released.set()
        wait_for(lambda: stand.row(digest)["convert"] == "done")
    stays(stand, digest, before, "model_unreachable")


@pytest.mark.parametrize("change", ["another-model", "rule-withdrawn", "job-removed"])
def test_a_change_of_the_model_or_of_its_rule_replaces_the_text(stand, monkeypatch, change):  # noqa: F811
    described(monkeypatch, stand)
    made_cloud(stand)
    digest, _ = four_read(stand, monkeypatch)
    models = Path(stand.env["KOS_MODELS_CONFIG"])
    if change == "another-model":
        models.write_text(models.read_text().replace("cloud_pages:m-page", "cloud_pages:m-other"))
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={2: INVALID}))      # its own word for a picture
    elif change == "rule-withdrawn":
        models.write_text(models.read_text().replace(RULE, RULE.replace('"all"', f'"listed"\nlisted = [{{ sha256 = "{"b" * 64}" }}]')))
    else:
        without_pages(stand)
    with stand.door() as service:
        press(service, stand, digest)
    row = stand.row(digest)
    assert (row["convert_model"], stand.lost(digest), row["note"].count("Visible words.")) == {
        "another-model": ("m-other", {INVALID: 1}, 4), "rule-withdrawn": (None, {"egress_not_allowed": 5}, 0),
        "job-removed": (None, {"model_not_configured": 5}, 0)}[change]
    consistent(stand, digest)


def test_another_model_that_is_away_replaces_nothing(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    made_cloud(stand)
    digest, before = four_read(stand, monkeypatch)
    models = Path(stand.env["KOS_MODELS_CONFIG"])
    models.write_text(models.read_text().replace("cloud_pages:m-page", "cloud_pages:m-other"))
    stand.page.status = 503
    with stand.door() as service:
        press(service, stand, digest)
    stays(stand, digest, before, "model_unavailable")


def test_the_same_model_that_reads_one_picture_more_and_one_less_replaces_nothing(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    made_cloud(stand)
    digest, before = four_read(stand, monkeypatch)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={2: "model_timeout"}))
    with stand.door() as service:
        press(service, stand, digest)
    stays(stand, digest, before, "model_timeout")


SHOWN = {"kind": "scene", "summary": "A scene.", "prose": "It shows a scene.", "nodes": [], "edges": [], "callouts": [],
         "chart": {"unit": "", "categories": [], "series": []}}


def earlier(stand, monkeypatch, service, kind, data, answers=lambda number: None):
    """A file that an earlier reader converted, because Docling's worker fails. `answers(number)`: the reason for which the page model has
    no text for this request, counted from the last conversion on; also returns the list of the requests, which a test may clear."""
    def broken(*_, **__):
        raise docling_comparison.ComparisonError("worker", "comparison_worker_failed")

    for module, name in ((docling_comparison, "prepare_office"), (docling_comparison, "prepare_web"), (docling_image_trial, "prepare")):
        monkeypatch.setattr(module, name, broken)
    monkeypatch.setenv(local_document.SETTING, shutil.which("pandoc") or "")
    real, asked = model_roles.Role.ask, []

    def ask(role, *args, **options):
        asked.append(1)
        if (reason := answers(len(asked))) is not None:
            raise model_roles.ModelError(reason)
        # The stub's words are no answer to the question what a picture shows.
        return SHOWN if "kind" in args[2]["properties"] else real(role, *args, **options)

    monkeypatch.setattr(model_roles.Role, "ask", ask)
    path, digest = stand.root / f"original.{kind}", hashlib.sha256(data).hexdigest()
    path.write_bytes(data)
    service.submit(str(path), 0, "submit", format=kind, expected_sha256=digest)
    wait_for(lambda: stand.row(digest).get("convert") == "done" and stand.row(digest).get("describe") != "waiting")
    return digest, stand.row(digest), asked


def earlier_deck(stand, monkeypatch, service, *, invalid=False):
    """A deck of three pictures. `invalid`: the page model answers each third request with something that cannot be used."""
    digest, row, _ = earlier(stand, monkeypatch, service, "pptx", pptx_fixtures.picture_deck(many=3),
                             lambda number: INVALID if invalid and number % 3 == 0 else None)
    assert type(json.loads(row["provenance"])["readings"]) is dict      # the texts themselves; Docling's reader stores their number
    return digest, row


def test_a_deck_of_the_earlier_reader_keeps_its_note_when_the_page_model_is_away(stand, monkeypatch):  # noqa: F811
    with stand.door() as service:
        digest, before = earlier_deck(stand, monkeypatch, service)
        stand.page.down()
        press(service, stand, digest)
    after = stand.row(digest)
    assert (after["convert"], after["reason"], after["note"]) == ("done", before["reason"], before["note"])
    assert before["note"].count("Visible words.") == 3


def test_a_deck_of_the_earlier_reader_is_read_again_when_one_picture_is_never_understood(stand, monkeypatch):  # noqa: F811
    with stand.door() as service:
        digest, before = earlier_deck(stand, monkeypatch, service, invalid=True)
        assert stand.lost(digest) == {INVALID: 1}
        press(service, stand, digest)
    after = stand.row(digest)
    assert (after["convert"], after["note"].count("Visible words.")) == ("done", 2) and stand.lost(digest) == {INVALID: 1}


@pytest.mark.parametrize("away", ["down", "one-page-less", "started-without-the-key"])
def test_a_scan_of_the_earlier_reader_keeps_every_page_that_was_read(stand, monkeypatch, away):  # noqa: F811
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    put(place, var="PAGES_KEY")
    less = []      # of three pages, two requests each: first the text of every page, then the descriptions
    with stand.door() as service:
        digest, before, asked = earlier(stand, monkeypatch, service, "image", spec118_pictures.small_pages(3),
                                        lambda number: INVALID if number in less else None)
        assert before["note"].count("Visible words.") == 3 and stand.lost(digest) == {}
        if away == "down":
            stand.page.down()
        elif away == "one-page-less":
            asked.clear()
            less.extend((2, 5))
        if away != "started-without-the-key":
            press(service, stand, digest)
    if away == "started-without-the-key":      # pressed, stopped before the conversion, and the key is gone at the next start
        with closing(DoorStore(stand.instance)) as store:
            store.restart(before["item_id"])
        place.unlink()
        with stand.door():
            wait_for(lambda: stand.row(digest)["convert"] == "done")
    after = stand.row(digest)
    assert (after["note"], stand.lost(digest)) == (before["note"], {}) and after["epoch"] > before["epoch"]
    assert json.loads(after["provenance"])["readings"] == json.loads(before["provenance"])["readings"]


def test_a_web_page_of_the_earlier_reader_takes_the_pictures_that_come_and_leaves_the_one_that_never_does(stand, monkeypatch):  # noqa: F811
    if shutil.which("pandoc") is None:
        pytest.skip("requires an installed Pandoc")
    away = {2: "model_unavailable", 3: "model_unavailable"}
    pictures = "".join(f'<p>Words {n}.</p><img src="data:image/png;base64,{base64.b64encode(pptx_fixtures.digits_png(str(n))).decode()}">'
                       for n in range(1, 5))
    with stand.door() as service:
        digest, before, asked = earlier(stand, monkeypatch, service, "html", f"<html><body>{pictures}</body></html>".encode(),
                                        lambda number: INVALID if number % 4 == 0 else away.get(number))
        assert before["note"].count("Visible words.") == 1 and stand.lost(digest) == {"model_unavailable": 2, INVALID: 1}
        away.clear()
        asked.clear()
        press(service, stand, digest)
    after = stand.row(digest)
    assert (after["convert"], after["note"].count("Visible words.")) == ("done", 3) and stand.lost(digest) == {INVALID: 1}


ENTRY = {"transcription": None, "description": None, "reason": None, "structure": None}
READ, LEFT, NAMED = {"text": "Seen."}, {"reason": INVALID}, {"epoch": 0, "note_sha256": "0" * 64}
# Where each reader of this pipeline keeps what the page model read, in a library of today and of every earlier release: the provenance as
# it is stored (JSON), the model beside it, and the number of texts. None: it cannot be told.
FORMS = {
    "pdf-by-page": ({"spans": [], "visual_answers": {"1": "Seen.", "2": " ", "7": "Seen."}, "visual_evidence": {}}, "m", 2),
    "pdf-with-a-text-layer": ({"spans": [], "visual_answers": {}, "visual_evidence": {}}, None, 0),
    "pdf-without-an-answer": ({"spans": [], "visual_answers": None, "visual_evidence": {}}, None, 0),
    "docx": ({"spans": [], "visual_answers": {"1": "Seen.", "3": "Seen."}, "not_read": [2]}, "m", 2),
    "pptx": ({"spans": [], "readings": {"1": "Seen."}, "unread": {"2": INVALID}}, "m", 1),
    "xlsx": ({"spans": [], "readings": {"1": "Seen.", "2": "Seen."}, "unread": {}}, "m", 2),
    "csv": ({"spans": []}, None, 0),
    "image": ({"spans": [], "readings": {"1": {**ENTRY, "transcription": "Seen.", "description": "Shown."}, "2": {**ENTRY, "reason": INVALID},
                                         "3": {**ENTRY, "transcription": "", "description": "Shown."}}, "visual_evidence": {}}, "m", 3),
    "image-read-by-nobody": ({"spans": [], "readings": {"1": {**ENTRY, "reason": INVALID}}, "visual_evidence": {}}, None, 0),
    "html-epub": ({"reader": "pandoc_local_document", "outcomes": [READ, LEFT, READ], "spans": []}, "m", 2),
    "docling-pilot": ({"reader": "docling", "readings": [READ, LEFT]}, "m", 1),
    "docling": ({"reader": "docling", "unit": "u", "comparison_receipt_sha256": "0" * 64, "readings": 4}, "m", 4),
    "docling-read-by-nobody": ({"reader": "docling", "unit": "u", "comparison_receipt_sha256": "0" * 64, "readings": 0}, None, 0),
    "docling-csv": ({"unit": "u", "comparison_receipt_sha256": "0" * 64}, None, 0),
    "text": ({}, None, 0),
    "speech": ({"transcript_sha256": "0" * 64, "timeline_sha256": "0" * 64}, None, 0),
    "described-anew": ({"base_epoch": 0, "reader": "docling", "readings": 4}, "m", 4),
    "unknown-place": ({"page_texts": ["Seen."]}, "m", None),
    "unknown-entry": ({"readings": {"1": {"words": "Seen."}}}, "m", None),
    "unknown-kind": ({"readings": "Seen."}, "m", None),
    "unknown-beside": ({"readings": {"1": "Seen."}, "unread": ["2"], "not_read": 3}, "m", 1),
}


@pytest.mark.parametrize("form", FORMS)
def test_the_texts_of_the_page_model_are_counted_in_every_form_of_a_stored_note(form):
    provenance, model, texts = FORMS[form]
    row = {"provenance": json.dumps(NAMED | provenance), "convert_model": model}
    assert door_steps.page_model_texts(NAMED | provenance, model) == texts
    assert door_steps.has_page_model_text(row) is (texts != 0)      # what cannot be counted is not taken for nothing


def test_a_note_from_before_the_provenance_is_known_to_have_texts_by_its_model_alone():
    assert [door_steps.page_model_texts(None, model) for model in ("m", None)] == [None, 0]


@pytest.mark.parametrize("kind", ["pdf", "docx", "pptx", "xlsx", "image", "html", "epub"])
def test_what_each_earlier_reader_writes_today_is_counted(page, tmp_path, monkeypatch, kind):  # noqa: F811
    if kind in ("html", "epub"):
        monkeypatch.setenv(local_document.SETTING, shutil.which("pandoc") or pytest.skip("requires an installed Pandoc"))
    path = tmp_path / f"original.{kind}"
    if kind == "docx":
        docx_fixtures.pictures(path, only=True)
    else:
        path.write_bytes({"pdf": lambda: spec121_support.picture_pdf(spec121_support.title_only_picture()),
                          "pptx": lambda: pptx_fixtures.picture_deck(many=3), "xlsx": lambda: sheet_fixtures.picture_workbook(many=3),
                          "image": lambda: spec118_pictures.small_pages(3)}.get(kind, lambda: test_local_document._original(kind))())
    item = {"kind": kind, "source": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "epoch": 0}
    roles = model_roles.ModelRoles(model_roles.Role("m-page", f"http://127.0.0.1:{page.port}/v1", ""))
    result = door_steps._earlier_convert(item, roles, lambda *_, **__: None)
    stored = json.loads(json.dumps(result.provenance))
    seen = result.note["markdown"].count("Visible words.")
    assert result.model == "m-page" and seen and door_steps.page_model_texts(stored, result.model) == seen


def other_form(stand, digest, unread):
    """The stored note as a reader that this code does not know would have left it: the texts under another name, `unread` pictures."""
    saved = json.loads(stand.row(digest)["provenance"])
    stand.write("UPDATE items SET provenance = ?, convert_jobs_not_run = ? WHERE sha256 = ?",
                (json.dumps({"epoch": saved["epoch"], "note_sha256": saved["note_sha256"], "page_texts": ["Seen."] * (5 - unread)}),
                 json.dumps([{"job": "read_pages", "reason": INVALID, "units": unread}]), digest))
    return stand.row(digest)


@pytest.mark.parametrize("unread, script, published", [(1, {4: INVALID, 5: INVALID}, False), (1, {5: "model_unavailable"}, False), (1, {}, True),
                                                       (1, {5: INVALID}, True), (3, {5: INVALID}, True)],
                         ids=["more-left", "away", "all-read", "as-many", "fewer-left"])
def test_a_form_that_is_not_known_gives_way_only_to_a_reading_that_leaves_no_more(stand, monkeypatch, caplog, unread, script, published):  # noqa: F811
    described(monkeypatch, stand)
    digest, _ = four_read(stand, monkeypatch)
    before = other_form(stand, digest, unread)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script=script))
    caplog.set_level("INFO")
    with stand.door() as service:
        press(service, stand, digest)
    said = [line for line in caplog.messages if "STORED_TEXTS_NOT_COUNTED" in line]
    assert len(said) == 1 and "reason=provenance_form_unknown" in said[0]
    if published:
        assert stand.row(digest)["note"].count("Visible words.") == 5 - len(script) and "page_texts" not in stand.row(digest)["provenance"]
        consistent(stand, digest)
    else:
        stays(stand, digest, before, script[5])


def test_a_note_without_a_provenance_that_a_page_model_read_stays_too(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    digest, _ = four_read(stand, monkeypatch)
    stand.write("UPDATE items SET provenance = NULL WHERE sha256 = ?", (digest,))
    before = stand.row(digest)
    stand.page.down()
    with stand.door() as service:
        press(service, stand, digest)
    after = stand.row(digest)
    assert (after["note"], after["provenance"], after["describe"]) == (before["note"], None, "done") and stand.lost(digest) == {"model_unreachable": 1}


def roles_of(model, pages=None):
    """The page model `model` or none at all; `pages`: the rule lets only these go to it."""
    listed = {} if pages is None else {"allowed_digest": "0" * 64, "allowed_pages": frozenset(pages)}
    return model_roles.ModelRoles(model and model_roles.Role(model, "http://127.0.0.1:9/v1", ""), **listed)


@pytest.mark.parametrize("described, scan, model, lost", [
    ("read", "read", "m", None), ("model_timeout", "read", "m", "model_timeout"), ("model_abstained", "read", "m", "model_abstained"),
    ("read", "native_text_repeated", "m", None), ("egress_not_allowed", "egress_not_allowed", None, None), ("model_timeout", "read", "other", "model_timeout"),
    ("model_answer_invalid", "read", "other", None), ("read", "read", "m", None)])
def test_a_text_and_a_description_are_two_texts_of_one_scan(monkeypatch, described, scan, model, lost):
    """A frame with one of the two is counted as unread nowhere, so the reason comes from Docling's receipt; the earlier image reader has none."""
    entry = {**ENTRY, "transcription": "Seen.", "description": "Shown."}
    kept = {"provenance": json.dumps(NAMED | {"readings": {"1": entry}}), "convert_model": "m", "convert_jobs_not_run": None, "convert_pages": None}
    now = page_outcomes.Outcomes({(1, "scan"): page_outcomes._picture(scan), (1, "describe"): page_outcomes._picture(described)}, {}, {}, {}, True)
    monkeypatch.setattr(page_outcomes, "read", lambda *of: now if type(of[3].get("readings")) is int else None)

    def verdict(readings):
        return door_steps.page_text_lost(
            {"kind": "image", "sha256": "0" * 64}, kept, roles_of(model),
            door_steps.StepResult("done", note={"sha256": "1" * 64}, model=model, provenance=NAMED | {"readings": readings}), lambda *_, **__: None)

    assert verdict([described, scan].count("read")) == lost
    if scan == "read" and model == "m":
        assert verdict({"1": {**entry, "description": "Shown." if described == "read" else None}}) == (None if described == "read" else "description_unread")
    # A whole reading takes the place of a note whose texts cannot be counted too.
    kept["provenance"] = None
    assert model != "m" or [described, scan] != ["read", "read"] or verdict(2) is verdict({"1": entry}) is None


def test_a_comparison_that_cannot_be_made_keeps_the_note_and_is_logged(stand, monkeypatch, caplog):  # noqa: F811
    described(monkeypatch, stand)
    digest, before = four_read(stand, monkeypatch)

    def broken(*_):
        raise TypeError("invented")

    monkeypatch.setattr(door_steps, "page_text_lost", broken)
    caplog.set_level("INFO")
    with stand.door() as service:
        press(service, stand, digest)
    stays(stand, digest, before, INVALID)
    line = next(line for line in caplog.messages if "PUBLICATION_REFUSED" in line)
    assert "last_reason=unexpected" in line and "error_class=TypeError" in line and "invented" not in caplog.text


@pytest.mark.parametrize("left", ["native_text_repeated", "picture_beside"])
def test_pictures_nobody_read_keep_a_reason_that_shows_them(stand, monkeypatch, left):  # noqa: F811
    described(monkeypatch, stand)
    digest, before = four_read(stand, monkeypatch, script={5: "model_unavailable"})
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={1: left}))
    with stand.door() as service:
        press(service, stand, digest)
        stays(stand, digest, before, "model_unavailable")
        assert [group["count"] for group in groups(service, "pages_unread")] == [1]


@pytest.mark.parametrize("reason, nothing_read, said", [
    ("model_refused", True, "model_refused"), ("model_refused", False, INVALID), ("key_missing", True, "key_missing"),
    ("key_missing", False, "key_missing"), ("model_abstained", True, INVALID), ("region_geometry_unsupported", False, INVALID),
    ("unexpected", True, INVALID)])
def test_only_what_the_model_did_not_answer_takes_the_place_of_the_old_reason(reason, nothing_read, said):
    assert later_reading.still_unread([{"job": "read_pages", "reason": INVALID, "units": 2}], reason, nothing_read=nothing_read) == [
        {"job": "read_pages", "reason": said, "units": 2}]


def test_a_refusal_of_one_picture_is_not_said_of_those_that_an_outage_left(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={4: "model_unavailable", 5: "model_unavailable"}))
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        assert stand.lost(digest) == {"model_unavailable": 2}
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={2: "model_refused"}))
        press(service, stand, digest)
        assert stand.lost(digest) == {"model_unavailable": 2} and stand.row(digest)["note"].count("Visible words.") == 3
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
        press(service, stand, digest)
        assert stand.read_whole(digest)


# ---- the rule, over every form of a stored note and of the reading that would take its place --------------------------------------

def earlier_form(kind, said):
    """What the earlier reader of this kind stores: `said` holds, for each page, picture, frame or place from 1 on, "read" or the reason."""
    read, left = ({str(number): word for number, word in enumerate(said, 1) if (word == "read") is taken} for taken in (True, False))
    if kind == "image":
        return {"readings": {str(number): ENTRY | ({"transcription": "Seen.", "description": "Shown."} if word == "read" else {"reason": word})
                             for number, word in enumerate(said, 1)}}
    if kind == "html":
        return {"outcomes": [READ if word == "read" else {"reason": word} for word in said]}
    if kind in ("pdf", "docx"):
        blank = [int(number) for number, word in left.items() if word == "model_abstained"]
        return {"visual_answers": dict.fromkeys(read, "Seen.")} | ({"not_read": blank} if kind == "docx" and blank else {})
    return {"readings": dict.fromkeys(read, "Seen."), "unread": left}


def receipt_of(kind, said, version="2.99.0"):
    modes = {number: [(number, "scan"), (number, "describe")] if kind == "image" else [number] for number in range(1, len(said) + 1)}
    pictures = {key: page_outcomes._picture(said[number - 1]) for number, keys in modes.items() for key in keys}
    return page_outcomes.Outcomes(pictures, {}, {}, {"docling": version}, True)


# A note of (left) and a new reading by (right): a reader of this pipeline, Docling with a receipt, or a form that this code does not know.
PAIRS = {
    "a": {"docling": ("docx", "docling", "docling")},
    "b": {**{f"{kind}-earlier": (kind, "earlier", "earlier") for kind in ("pdf", "docx", "pptx", "xlsx", "image", "html")},
          "image-then-docling": ("image", "earlier", "docling"), "image-of-another-docling": ("image", "docling-2.98.0", "docling"),
          "image-docling-then-earlier": ("image", "docling", "earlier")},
    "c": {"another-docling": ("docx", "docling-2.98.0", "docling"), "pdf-then-docling": ("pdf", "earlier", "docling"),
          "pdf-docling-then-earlier": ("pdf", "docling", "earlier"),
          "wordless-then-docling": ("pdf", "earlier", "docling"), "wordless-of-another-docling": ("pdf", "docling-2.98.0", "docling"),
          "wordless-docling-then-earlier": ("pdf", "docling", "earlier"),
          "unknown-form": ("docx", "unknown", "docling"), "no-provenance": ("docx", "nothing", "docling")},
}
AWAY, BLANK, KEPT_BACK, NO_MODEL = "model_unavailable", "model_abstained", "page_not_authorized", "model_not_configured"
# What became of three pages before and now, the page model of now, and whether the new reading takes the note's place: (a) for receipts
# that can be compared, (b) by the number of each page, (c) by how many there are.
TABLE = {
    "gain": (["read", "read", INVALID], ["read", "read", "read"], "m", (True, True, True)),
    "equal": (["read", "read", INVALID], ["read", "read", INVALID], "m", (True, True, True)),
    "loss": (["read", "read", "read"], ["read", INVALID, "read"], "m", (False, False, False)),
    "loss-beside-one-never-read": (["read", "read", INVALID], ["read", INVALID, INVALID], "m", (False, False, False)),
    "one-more-one-less": (["read", "read", INVALID], [INVALID, "read", "read"], "m", (False, False, True)),      # (c): the named limit
    "outage": (["read", "read", INVALID], ["read", AWAY, INVALID], "m", (False, False, False)),
    "outage-and-as-many": (["read", "read", INVALID], ["read", AWAY, "read"], "m", (False, False, False)),
    "outage-of-one-never-read": (["read", "read", INVALID], ["read", "read", AWAY], "m", (True, True, False)),
    "outage-and-more": (["read", INVALID, INVALID], ["read", "read", AWAY], "m", (True, True, True)),
    "outage-each-time-and-more": (["read", INVALID, INVALID, INVALID, INVALID], ["read", "read", "read", AWAY, AWAY], "m", (True, True, True)),
    "outages-and-one-more": (["read", INVALID, INVALID, INVALID], ["read", "read", AWAY, AWAY], "m", (True, True, False)),
    "key-gone": (["read", "read", INVALID], ["key_missing"] * 3, "m", (False, False, False)),
    "shows-nothing-now": (["read", "read", INVALID], ["read", BLANK, INVALID], "m", (False, False, False)),
    "shows-nothing-at-all-now": (["read", "read", INVALID], [BLANK] * 3, "m", (False, False, False)),
    "blank-as-before": (["read", "read", BLANK], ["read", "read", BLANK], "m", (True, True, True)),
    "out-of-reach-now": (["read", "read", INVALID], ["read", "picture_beside", INVALID], "m", (False, False, True)),
    "rule-narrowed": (["read", "read", INVALID], ["read", KEPT_BACK, KEPT_BACK], "m", (True, True, True)),
    "rule-narrowed-and-outage": (["read", "read", INVALID], [AWAY, KEPT_BACK, KEPT_BACK], "m", (False, False, False)),
    "page-model-removed": (["read", "read", INVALID], [NO_MODEL] * 3, None, (True, True, True)),
    "another-model": (["read", "read", INVALID], ["read", INVALID, INVALID], "other", (True, True, True)),
    "another-model-away": (["read", "read", INVALID], ["read", AWAY, INVALID], "other", (False, False, False)),
    "another-model-reads-nothing": (["read", "read", INVALID], [INVALID] * 3, "other", (False, False, False)),
}
# How many a note of such a form has is not known, so a picture that is left by an outage, or in which the model finds nothing, may be one that had a text.
NOT_KNOWN = {(case, form) for case in ("blank-as-before", "outage-and-more", "outage-each-time-and-more") for form in ("unknown-form", "no-provenance")}


@pytest.mark.parametrize("case", TABLE)
@pytest.mark.parametrize("branch, pair", [(branch, pair) for branch, pairs in PAIRS.items() for pair in pairs])
def test_a_reading_takes_the_place_of_a_note_only_when_it_is_shown_to_be_no_poorer(monkeypatch, branch, pair, case):
    kind, before, after = PAIRS[branch][pair]
    then, now, model, published = TABLE[case]
    receipts, stored = {}, {}
    for name, form, said in (("0" * 64, before, then), ("1" * 64, after, now)):
        count = said.count("read") * (2 if kind == "image" else 1)
        stored[name] = {"epoch": 0, "note_sha256": name} | (
            earlier_form(kind, said) if form == "earlier" else {"page_texts": ["Seen."]} if form == "unknown" else {"readings": count})
        receipts[name] = receipt_of(kind, said, form.partition("-")[2] or "2.99.0") if form.startswith("docling") else None
    monkeypatch.setattr(page_outcomes, "read", lambda *of: receipts[of[4]] if of[4] else None)

    def unread(said, form):
        if pair.startswith("wordless") and form.startswith("docling"):       # scans in which the OCR finds no word, as that reader counts them
            left = {number: word for number, word in enumerate(said, 1) if word != "read"}
            with not_run.collecting() as ledger:
                docling_comparison.note_unread_crops(SimpleNamespace(default=True), "pdf", left, no_text=set(left), scans=set(range(1, len(said) + 1)))
            return not_run.entries(ledger)
        counted = [word for word in said if word not in ("read", BLANK)]
        return [{"job": "read_pages", "reason": word, "units": counted.count(word)} for word in dict.fromkeys(counted)]

    def pages(said):
        return {"model_read": said.count("read"), "visual_unread": len(said) - said.count("read")}

    kept = {"provenance": None if before == "nothing" else json.dumps(stored["0" * 64]), "convert_model": "m",
            "convert_jobs_not_run": json.dumps(unread(then, before)), "convert_pages": json.dumps(pages(then))}
    result = door_steps.StepResult("done", note={"sha256": "1" * 64}, model=model if "read" in now else None, provenance=stored["1" * 64],
                                   jobs_not_run=tuple(unread(now, after)), pages=pages(now))
    roles = roles_of(model, pages=(1,) if KEPT_BACK in now else None)
    lost = door_steps.page_text_lost({"kind": kind, "sha256": "0" * 64}, kept, roles, result, lambda *_, **__: None)
    assert (lost is None) is (published["abc".index(branch)] and (case, pair) not in NOT_KNOWN), lost
    if AWAY in now and lost is not None:
        assert lost in page_gate.OUTAGE


def texts_of(row):
    return door_steps.page_model_texts(json.loads(row["provenance"]), row["convert_model"])


def refused_for(caplog):
    return [line.partition("last_reason=")[2].split()[0] for line in caplog.messages if "PUBLICATION_REFUSED" in line]


@pytest.mark.parametrize("reason", ["model_timeout", BLANK])
@pytest.mark.parametrize("kind", ["pptx", "image", "html"])
def test_a_text_of_an_earlier_reader_goes_only_when_its_own_place_has_one_again(stand, monkeypatch, caplog, kind, reason):  # noqa: F811
    """One of three was left by an outage. Retry now reads it, and has nothing for another one."""
    if kind == "html" and shutil.which("pandoc") is None:
        pytest.skip("requires an installed Pandoc")
    pictures = "".join(f'<p>Words {n}.</p><img src="data:image/png;base64,{base64.b64encode(pptx_fixtures.digits_png(str(n))).decode()}">'
                       for n in range(1, 4))
    data = {"pptx": lambda: pptx_fixtures.picture_deck(many=3), "image": lambda: spec118_pictures.small_pages(3),
            "html": lambda: f"<html><body>{pictures}</body></html>".encode()}[kind]()
    # Of an image the model is asked for the text of each frame, then for the descriptions; of a web page's picture in which it finds
    # nothing, once more at once.
    away = dict.fromkeys((3, 6), "model_unavailable")
    whole = 6 if kind == "image" else 3
    caplog.set_level("INFO")
    with stand.door() as service:
        digest, before, asked = earlier(stand, monkeypatch, service, kind, data, away.get)
        assert texts_of(before) == whole // 3 * 2 and stand.lost(digest) == {"model_unavailable": 1}
        asked.clear()
        away.clear()
        away.update(dict.fromkeys((1, 2) if kind == "html" and reason == BLANK else (1, 4) if kind == "image" else (1,), reason))
        press(service, stand, digest)
        after = stand.row(digest)
        assert (after["convert"], after["note"], refused_for(caplog)) == ("done", before["note"], [reason])
        assert {**json.loads(after["provenance"]), "epoch": 0, "base_epoch": 0} == {**json.loads(before["provenance"]), "epoch": 0, "base_epoch": 0}
        asked.clear()
        away.clear()
        press(service, stand, digest)      # the way out: once more
    assert (texts_of(stand.row(digest)), stand.lost(digest)) == (whole, {})


def scans(version):
    """Docling's conversion of a scanned PDF of two pages. A page that the page model does not read, the second local reader (Granite) reads."""
    def prepare_office(trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None):
        _, identity = docling_input.read_verified_input(str(path), digest, 10**7)
        read, body, unread = roles.page_reader(digest, unit="page"), [], {}
        for number in (1, 2):
            try:
                body.append(f"Page {number}: {read(number, b'png', 'scan')['text']}")
            except model_roles.ModelError as error:
                unread[number] = error.args[0]
                body.append(f"Page {number}: words of the second reader.")
        docling_comparison.note_unread_crops(SimpleNamespace(default=True), "pdf", unread, local=frozenset(unread), scans=frozenset({1, 2}))
        markdown = render_note("\n\n".join(body) + "\n", digest, identity[2], docling_comparison.READER, kind=kind)
        note_sha = hashlib.sha256(markdown.encode()).hexdigest()
        receipt = json.dumps({
            "source_sha256": digest, "kind": kind, "epoch": epoch, "unit": unit, "note_sha256": note_sha, "status": "ready",
            "versions": {"docling": version}, "items": [{"id": f"full-page-scan:{n}", "location": {"picture": n, "page": n}} for n in (1, 2)],
            "office": {"slots": [{"picture": n, "occurrence": n, "media_part": None, "outcome": unread.get(n, "read"), "page": n,
                                  "bbox": dict(zip("ltrb", (0.0, 0.0, 100.0, 100.0)))} for n in (1, 2)], "unread": {},
                       "granite": {"pages": {str(n): {"outcome": "read"} for n in unread}}}}).encode()
        (trial.directory / f"{digest}.{epoch}.json").write_bytes(receipt)
        return markdown, identity, {"reader": docling_comparison.READER, "epoch": epoch, "unit": unit, "note_sha256": note_sha,
                                    "comparison_receipt_sha256": hashlib.sha256(receipt).hexdigest(), "readings": 2 - len(unread)}

    return prepare_office


@pytest.mark.parametrize("away", ["503", "started-without-the-key"])
def test_what_the_second_local_reader_read_during_an_outage_replaces_nothing(stand, monkeypatch, caplog, away):  # noqa: F811
    """The two receipts cannot be compared, and such a page is counted as unread nowhere."""
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    put(place, var="PAGES_KEY")
    monkeypatch.setattr(docling_comparison, "prepare_office", scans("2.98.0"))
    path, digest = stand.source("a.pdf", "%PDF-1.4 fictional")
    caplog.set_level("INFO")
    with stand.door() as service:
        service.submit(path, 0, "submit")
        wait_for(lambda: stand.row(digest).get("convert") == "done" and stand.row(digest)["describe"] != "waiting")
        before = stand.row(digest)
        assert texts_of(before) == 2
        monkeypatch.setattr(docling_comparison, "prepare_office", scans("2.99.0"))
        if away == "503":
            stand.page.status = 503
            press(service, stand, digest)
    if away != "503":      # pressed, stopped before the conversion, and the key is gone at the next start
        with closing(DoorStore(stand.instance)) as store:
            store.restart(before["item_id"])
        place.unlink()
        with stand.door():
            wait_for(lambda: stand.row(digest)["convert"] == "done")
    assert stand.row(digest)["note"] == before["note"] and refused_for(caplog) == ["model_unavailable" if away == "503" else "key_missing"]
    stand.page.status = 200
    put(place, var="PAGES_KEY")
    with stand.door() as service:      # the way out: the model or its key is back, and once more
        press(service, stand, digest)
    after = stand.row(digest)
    assert after["note"].count("Visible words.") == texts_of(after) == 2 and "base_epoch" not in json.loads(after["provenance"])


def test_a_description_that_an_outage_left_keeps_the_note_whatever_the_rule_left_out(stand, monkeypatch, caplog):  # noqa: F811
    """The rule lets two of three pages go. That the third one stays unread is the owner's choice; what the outage left is not."""
    made_cloud(stand)
    data = spec118_pictures.small_pages(3)
    models, digest = Path(stand.env["KOS_MODELS_CONFIG"]), hashlib.sha256(data).hexdigest()
    whole = models.read_text()

    def let_go(*pages):
        models.write_text(whole.replace(RULE, RULE.replace('"all"', f'"listed"\nlisted = [{{ sha256 = "{digest}", pages = {list(pages)} }}]')))

    let_go(1, 2)
    away = []
    caplog.set_level("INFO")
    with stand.door() as service:
        _, before, asked = earlier(stand, monkeypatch, service, "image", data, lambda number: "model_unavailable" if away and number > 2 else None)
        assert texts_of(before) == 4 and stand.lost(digest) == {"egress_not_allowed": 1}
        asked.clear()
        away.append(1)      # after the two transcriptions
        press(service, stand, digest)
        assert stand.row(digest)["note"] == before["note"] and refused_for(caplog) == ["description_unread"]
        away.clear()
        press(service, stand, digest)
        assert texts_of(stand.row(digest)) == 4 and len(refused_for(caplog)) == 1
    let_go(1)
    with stand.door() as service:
        press(service, stand, digest)
    assert texts_of(stand.row(digest)) == 2 and len(refused_for(caplog)) == 1      # the owner's choice replaces the text


def image_by_docling(described):
    """Docling's conversion of a scan whose second page is blank; the visual description of the first page ends as `described`."""
    def prepare(trial, path, digest, epoch, unit, roles, trace, *, confirm_attempt=None, deadline=None):
        _, identity = docling_input.read_verified_input(str(path), digest, 10**8)
        ledger = [{"picture": 1, "mode": "scan", "outcome": "accepted"}, {"picture": 2, "mode": "scan", "outcome": BLANK},
                  {"picture": 1, "mode": "describe", "outcome": described}, {"picture": 2, "mode": "describe", "outcome": BLANK}]
        readings = {(entry["picture"], entry["mode"]): "Seen by Docling." for entry in ledger if entry["outcome"] == "accepted"}
        docling_image_trial.note_unread_pictures((1, 2), readings, ledger, {2})
        markdown = render_note("\n\n".join(readings.values()) + "\n", digest, identity[2], docling_comparison.READER, kind="image")
        note_sha = hashlib.sha256(markdown.encode()).hexdigest()
        receipt = json.dumps({"source_sha256": digest, "epoch": epoch, "unit": unit, "kind": "image", "note_sha256": note_sha, "items": [],
                              "status": "ready", "versions": {}, "image": {"pixels": {"1": "x", "2": "y"}, "unread": {}, "visual": ledger}}).encode()
        (trial.directory / f"{digest}.{epoch}.json").write_bytes(receipt)
        return markdown, identity, {"reader": docling_comparison.READER, "epoch": epoch, "unit": unit, "note_sha256": note_sha,
                                    "comparison_receipt_sha256": hashlib.sha256(receipt).hexdigest(), "readings": len(readings)}

    return prepare


def test_a_blank_page_neither_hides_a_lost_description_nor_holds_the_note(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    with stand.door() as service:
        digest, before, _ = earlier(stand, monkeypatch, service, "image", spec118_pictures.small_pages(2),
                                    lambda number: BLANK if number % 2 == 0 else None)
        assert texts_of(before) == 2
        monkeypatch.setattr(docling_image_trial, "prepare", image_by_docling(INVALID))
        press(service, stand, digest)
        assert stand.row(digest)["note"] == before["note"] and refused_for(caplog) == [INVALID]
        monkeypatch.setattr(docling_image_trial, "prepare", image_by_docling("accepted"))
        press(service, stand, digest)
    after = stand.row(digest)
    assert texts_of(after) == after["note"].count("Seen by Docling.") == 2 and stand.lost(digest) == {"no_ocr": 1}
