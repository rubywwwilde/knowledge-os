"""A renewal replaces a note only by one that has everything the old one had: the text of its pages and pictures, its transcript, its
description. Otherwise the old note stands as it was, and the list of older files says why. "Retry now" and "Enrich again" keep the rules they
have (test_kept_note.py, test_failed_reread.py). Invented files; Docling, speech and the description are doubles, the page model is a loopback
stub."""

import json
import random
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest

from memory_os import door_steps, methods, page_outcomes
from memory_os.converters import docling_comparison
from memory_os.door import DoorError
from memory_os.door_store import DoorStore
from test_a2_later_reading import (OPERATION, convert_stub, described, made_cloud, page, stand,  # noqa: F401 - fixtures
                                   wait_for, without_pages)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_failed_reread import not_described
from test_kept_note import earlier_deck, roles_of, scans
from test_method_marks import first_release  # noqa: F401 - fixture
from test_older_methods import older, ready
from test_waiting_key import keyed, put

INVALID = "model_answer_invalid"
MOVED = {"epoch", "stage_at", "provenance", "publication_seq", "reread_failed", "reread_step"}      # all that a renewal without a gain may change


def next_method(monkeypatch, *kinds):
    for kind in kinds or ("docx",):
        monkeypatch.setitem(methods.READING, kind, 2)


def renew(service, stand, digest, step="full"):  # noqa: F811
    """What a renewal sends for one file; returns when nothing of it is due any more."""
    service.again(digest, 0, OPERATION, step=step, renewal=True)
    item = stand.row(digest)["item_id"]
    wait_for(lambda: item not in service.restarts and "waiting" not in ((row := stand.row(digest))["convert"], row["describe"]))
    with service.changed:
        return stand.row(digest)


def stood(before, after, reason, step="convert"):
    """The note is the one of before, with its description, its counts and its marks, and the reason stands beside it."""
    assert {name for name in after if after[name] != before[name]} == MOVED
    assert (after["reread_failed"], after["reread_step"]) == (reason, step)


def refused(service, digest, step="full"):
    with pytest.raises(DoorError) as error:
        service.again(digest, 0, OPERATION, step=step, renewal=True)
    return error.value.status, error.value.code


# --- a poorer result --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("outcome", [INVALID, "model_abstained"])
def test_a_note_that_was_kept_is_named_and_comes_after_the_files_that_were_not_tried(stand, monkeypatch, outcome):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, first), (_, second)] = ready(stand, service, "a.docx", "b.docx")
    next_method(monkeypatch)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={5: outcome}))
    before = stand.row(first)
    with stand.door() as service:
        stood(before, renew(service, stand, first), outcome)
        assert [(digest, file.get("failed")) for digest, file in older(service).items()] == [(second, None), (first, outcome)]
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub())
        after = renew(service, stand, first)
        assert (after["convert_method"], after["reread_failed"]) == (2, None) and list(older(service)) == [second]


@pytest.mark.parametrize("change", ["page model gone", "another page model"])
def test_the_text_of_pictures_goes_by_no_setting_in_a_renewal(stand, monkeypatch, change):  # noqa: F811
    """The setting changes after the start was allowed; a start that a person chose for the file follows it, as before."""
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest), (_, chosen)] = ready(stand, service, "a.docx", "b.docx")
        before = stand.row(digest)
        next_method(monkeypatch)
        real = convert_stub(script={5: "model_not_configured" if change == "page model gone" else "model_abstained"})

        def prepare(trial, path, kind, digest, epoch, unit, roles, *args, **kwargs):
            service.roles = replace(service.roles, page_role=None if change == "page model gone" else replace(roles.page_role, name="m-other"))
            return real(trial, path, kind, digest, epoch, unit, roles, *args, **kwargs)

        monkeypatch.setattr(docling_comparison, "prepare_office", prepare)
        service.store.older = {}      # it is not asked here whether the file may start
        stood(before, renew(service, stand, digest), "model_not_configured" if change == "page model gone" else "model_abstained")
        service.again(chosen, 0, OPERATION)
        wait_for(lambda: stand.row(chosen)["convert_method"] == 2 and stand.row(chosen)["describe"] == "done")
        assert stand.row(chosen)["note"].count("Visible words.") == (0 if change == "page model gone" else 4)


def test_what_only_the_second_local_reader_had_read_stays_too(stand, monkeypatch):  # noqa: F811
    """A scan that Granite read has no text of a page model, and is text of the file all the same."""
    described(monkeypatch, stand)
    without_pages(stand)

    def scans(read):
        def change(report):
            report["kind"] = "pdf"
            report["office"]["slots"] = [{**slot, "page": slot["picture"], "bbox": dict.fromkeys("ltrb", 0.0)} for slot in report["office"]["slots"]]
            report["office"]["granite"] = {"pages": {str(number): {"outcome": "read"} for number in read}}
            report["items"] = [{"id": f"full-page-scan:{number}", "location": {"page": number, "picture": number}} for number in (1, 2)]
        return convert_stub(pictures=2, script=dict.fromkeys((1, 2), "model_not_configured"), change=change)

    monkeypatch.setattr(docling_comparison, "prepare_office", scans(read=(1, 2)))
    path, digest = stand.source("a.pdf", "%PDF-1.4 fictional")
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        before = stand.row(digest)
        next_method(monkeypatch, "pdf")
    with stand.door() as service:
        monkeypatch.setattr(docling_comparison, "prepare_office", scans(read=(1,)))
        stood(before, renew(service, stand, digest), "model_not_configured")
        monkeypatch.setattr(docling_comparison, "prepare_office", scans(read=(1, 2)))
        assert renew(service, stand, digest)["convert_method"] == 2


# --- a reading that finds fewer of them ---------------------------------------------------------------------------------------------------

FEWER = "text_incomplete"      # nothing is left unread: the new reading does not know of the others


def read_by(version):
    return lambda report: report.update(versions={"docling": version})


@pytest.mark.parametrize("version", ["2.99.0", "3.1.0"])
@pytest.mark.parametrize("found", [3, 1, 0])
def test_a_reading_that_finds_fewer_pictures_takes_the_place_of_no_note(stand, monkeypatch, found, version):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    before = stand.row(digest)
    next_method(monkeypatch)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=found, change=read_by(version)))
    with stand.door() as service:
        stood(before, renew(service, stand, digest), FEWER)
        assert older(service)[digest]["failed"] == FEWER
        service.again(digest, 0, OPERATION)      # the person chose this file: fewer pictures are enough, as before
        wait_for(lambda: stand.row(digest)["convert_method"] == 2 and stand.row(digest)["describe"] == "done")
        assert stand.row(digest)["note"].count("Visible words.") == found


@pytest.mark.parametrize("found", [1, 0])
def test_a_deck_of_the_earlier_reader_keeps_its_note_when_docling_finds_fewer_pictures(stand, monkeypatch, found):  # noqa: F811
    with stand.door() as service:
        digest, before = earlier_deck(stand, monkeypatch, service)
        next_method(monkeypatch, "pptx")
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=found))
        after = renew(service, stand, digest)
        assert (after["note"], after["convert_method"], after["reread_failed"]) == (before["note"], before["convert_method"], FEWER)
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=3))
        assert renew(service, stand, digest)["convert_method"] == 2


@pytest.mark.parametrize("reader, found", [("page model", 1), ("second local reader", 1), ("second local reader", 0)])
def test_the_pages_of_a_scan_stay_whoever_read_them(stand, monkeypatch, reader, found):  # noqa: F811
    described(monkeypatch, stand)
    if reader != "page model":
        without_pages(stand)
    monkeypatch.setattr(docling_comparison, "prepare_office", scans("2.98.0"))
    path, digest = stand.source("a.pdf", "%PDF-1.4 fictional")
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        before = stand.row(digest)
        next_method(monkeypatch, "pdf")

        def fewer(report):
            report["office"]["slots"] = [{**slot, "page": 1, "bbox": dict.fromkeys("ltrb", 0.0)} for slot in report["office"]["slots"]]
            if reader != "page model" and found:
                report["office"]["granite"] = {"pages": {"1": {"outcome": "read"}}}
                report["items"] = [{"id": "full-page-scan:1", "location": {"page": 1, "picture": 1}}]

        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=found, change=fewer))
        stood(before, renew(service, stand, digest), FEWER)


PLACE = {"l": 55.6, "t": 750.1, "r": 539.1, "b": 626.2}


@pytest.mark.parametrize("figure, left_out, kept", [
    ("read", [PLACE], None),
    ("read", [{**PLACE, "r": 539.10004}], None),                    # the layout model's last digits
    ("model_abstained", [PLACE], "model_abstained"),                # the table stands for its own picture and for no other
    ("model_abstained", [PLACE, PLACE], "model_abstained"),
    ("read", [{**PLACE, "t": 400.0, "b": 300.0}], FEWER),           # the table of another place, which nobody had read as a picture
    ("read", [], FEWER)])
def test_a_picture_that_the_note_now_has_as_a_table_is_not_missing(stand, monkeypatch, figure, left_out, kept):  # noqa: F811
    """The pilot read one place of a page as a table and as a picture. This reader leaves such a picture out and says where it was."""
    described(monkeypatch, stand)

    def pdf(places, **office):
        def change(report):
            report["office"]["slots"] = [{**slot, "page": 1, "bbox": place} for slot, place in zip(report["office"]["slots"], places, strict=True)]
            report["office"].update(office)
        return change

    other = {"l": 105.0, "t": 420.0, "r": 491.9, "b": 180.0}
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=2, change=pdf([PLACE, other])))
    path, digest = stand.source("a.pdf", "%PDF-1.4 fictional")
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        before = stand.row(digest)
        next_method(monkeypatch, "pdf")
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(
            pictures=1, script={1: figure}, change=pdf([other], in_tables=[{"page": 1, "bbox": place} for place in left_out])))
        after = renew(service, stand, digest)
        if kept is None:
            assert (after["convert_method"], after["reread_failed"], after["note"].count("Visible words.")) == (2, None, 1)
        else:
            stood(before, after, kept)


@pytest.mark.parametrize("version", ["2.99.0", "3.1.0"])
def test_a_picture_that_is_read_for_the_first_time_makes_up_for_no_other(stand, monkeypatch, version):  # noqa: F811
    """The table's picture is left out now, so every number after it is another one, and the page model has a call to spare: it reads the plan,
    which it did not read before, and finds nothing in the chart, which it did."""
    described(monkeypatch, stand)
    chart, plan = {"l": 105.0, "t": 420.0, "r": 491.9, "b": 180.0}, {"l": 105.0, "t": 170.0, "r": 491.9, "b": 40.0}

    def pdf(*places, **office):
        def change(report):
            report["versions"] = {"docling": version if office else "2.99.0"}
            report["office"]["slots"] = [{**slot, "page": 1, "bbox": place} for slot, place in zip(report["office"]["slots"], places, strict=True)]
            report["office"].update(office)
        return change

    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=3, script={3: "model_budget"}, change=pdf(PLACE, chart, plan)))
    path, digest = stand.source("a.pdf", "%PDF-1.4 fictional")
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        before = stand.row(digest)
        next_method(monkeypatch, "pdf")
        now = pdf(chart, plan, in_tables=[{"page": 1, "bbox": PLACE}])
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=2, script={1: "model_abstained"}, change=now))
        stood(before, renew(service, stand, digest), "model_abstained")
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(pictures=2, change=now))
        assert renew(service, stand, digest)["convert_method"] == 2


@pytest.mark.parametrize("reader", ["page model", "second local reader"])
def test_a_note_whose_receipt_is_gone_is_not_known_to_be_matched(stand, monkeypatch, reader):  # noqa: F811
    """Which pictures had a text stands in the receipt alone. A start that a person chooses goes on as before."""
    described(monkeypatch, stand)
    if reader != "page model":
        without_pages(stand)
    monkeypatch.setattr(docling_comparison, "prepare_office", scans("2.99.0"))
    path, digest = stand.source("a.pdf", "%PDF-1.4 fictional")
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest).get("describe") == "done")
        before = stand.row(digest)
        next_method(monkeypatch, "pdf")
        (stand.instance / "docling" / f"{digest}.{before['epoch']}.json").unlink()
        stood(before, renew(service, stand, digest), FEWER)
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.row(digest)["convert_method"] == 2 and stand.row(digest)["describe"] == "done")


def outcomes(*said, local=(), version="2.99.0", **facts):
    found = {number: page_outcomes._picture(word) for number, word in enumerate(said, 1)}
    found |= {number: page_outcomes._local(found[number]) for number in local}
    return page_outcomes.Outcomes(**{"pictures": found, "places": {}, "numbers": {}, "versions": {"docling": version}, "ready": True} | facts)


def places(*boxes):
    return {number: (page, box) for number, (page, box) in enumerate(boxes, 1)}


GONE, REPEATED = "model_not_configured", "native_text_repeated"


@pytest.mark.parametrize("then, before, now, after, why", [
    # Two pages of the second local reader; now a reader without a receipt, which has none of them.
    (0, outcomes(GONE, GONE, local=(1, 2)), 0, None, FEWER),
    (0, outcomes(GONE, GONE, local=(1, 2)), 2, None, None),
    # A logo on four slides is one text: it does not stand for the two other pictures that the earlier reader had read.
    ({"1": "Logo.", "2": "Seen.", "3": "Seen."}, None, 1, outcomes(*["read"] * 4, digests=dict.fromkeys((1, 2, 3, 4), "logo")), FEWER),
    ({"1": "Logo.", "2": "Seen."}, None, 2, outcomes(*["read"] * 5, digests=dict.fromkeys((1, 2, 3, 4), "logo") | {5: "plan"}), None),
    # The reader of before had the same rule for an answer that only repeats the file's text, so what it kept was more than that.
    (2, outcomes("read", "read"), 1, outcomes("read", REPEATED, version="3.1.0"), REPEATED),
    (1, outcomes("read", REPEATED), 0, outcomes(GONE, REPEATED, version="3.1.0"), GONE),
    # The page model's text is not the second local reader's.
    (1, outcomes("read"), 0, outcomes("model_abstained", local=(1,), version="3.1.0"), "model_abstained"),
    # The bytes of a picture tell it from the others, whatever number each reader gives it and however many it finds.
    (2, outcomes("read", "read", INVALID, digests={1: "a", 2: "b", 3: "c"}), 2,
     outcomes("read", "model_abstained", "read", digests={1: "c", 2: "a", 3: "b"}, version="3.1.0"), "model_abstained"),
    (2, outcomes("read", "read", INVALID, digests={1: "a", 2: "b", 3: "c"}), 2, outcomes("read", "read", digests={1: "b", 2: "c"}), FEWER),
    (2, outcomes("read", "read", INVALID, digests={1: "a", 2: "b", 3: "c"}), 2,
     outcomes(INVALID, "read", "read", digests={1: "c", 2: "a", 3: "b"}, version="3.1.0"), None),
    # In a PDF its page and box do. One that moved a little can be the same: it is counted, and a picture of another place stands for none.
    (1, outcomes("read", INVALID, places=places((1, (0, 0, 90, 90)), (2, (0, 0, 90, 90)))), 1,
     outcomes("read", places=places((2, (0, 0, 90, 90)))), FEWER),
    (1, outcomes("read", places=places((1, (0, 0, 90, 90)))), 1, outcomes("read", places=places((1, (0, 5, 90, 95))), version="3.1.0"), None),
    (1, outcomes("read", places=places((1, (0, 0, 90, 90)))), 1, outcomes("read", places=places((1, (0, 100, 90, 190))), version="3.1.0"), FEWER),
    (1, outcomes("read", places=places((1, (0, 0, 595, 842)))), 1, outcomes("read", places=places((1, (0, 0, 90, 90))), version="3.1.0"), FEWER),
    (1, outcomes("read", places=places((1, (0, 0, 90, 90)))), 1,
     outcomes("model_abstained", "read", places=places((1, (0, 5, 90, 95)), (1, (0, 80, 90, 190))), version="3.1.0"), "model_abstained"),
    ({"1": "Seen.", "2": "Seen."}, None, {"1": "Seen."}, None, FEWER),
    # What was left unread before does not matter, and an outage is named before anything else.
    (2, outcomes("read", "read", INVALID, INVALID), 1, outcomes("read", INVALID), FEWER),
    (3, outcomes("read", "read", "read"), 1, outcomes("read", "model_abstained", "model_unavailable", version="3.1.0"), "model_unavailable"),
    # How many it has is not known, so no reading is known to have as many.
    ("unknown", None, 5, outcomes(*["read"] * 5), FEWER)])
def test_a_renewal_accounts_for_each_text_of_the_note(monkeypatch, then, before, now, after, why):
    assert verdict(monkeypatch, "pptx", then, before, now, after) == why


ON_PAGE_3, ON_PAGE_4 = [(3, (50, 450, 500, 700)), (3, (50, 100, 500, 400))], (4, (50, 100, 500, 400))


@pytest.mark.parametrize("now, where, why", [
    (("read", "model_abstained"), ON_PAGE_3, "model_abstained"),
    (("read", "model_budget"), ON_PAGE_3, "model_budget"),
    (("read", "read"), ON_PAGE_3, None),
    (("read", "model_abstained"), [ON_PAGE_3[0], ON_PAGE_4], None)])      # nobody had read page 4
def test_a_page_that_was_read_whole_needs_a_text_in_each_of_its_pictures(monkeypatch, now, where, why):
    """The reader before Docling had one text of page 3. Which of its pictures the text was about is not known."""
    assert verdict(monkeypatch, "pdf", {"3": "The chart and the plan."}, None, now.count("read"), outcomes(*now, places=places(*where))) == why


@pytest.mark.parametrize("kind, then, now, why", [
    ("docx", 2, ("read", "read"), FEWER), ("html", 2, ("read", "read"), FEWER),
    ("pdf", 0, ("read", "read"), FEWER), ("image", 0, ("read", "read"), FEWER),      # what the second local reader had read is counted nowhere else
    ("docx", 0, (INVALID,), None)])                                                  # it has none, so there was no text to lose
def test_a_receipt_that_cannot_be_read_tells_nothing(monkeypatch, kind, then, now, why):
    after = outcomes(*now)
    if kind == "image":
        after = after._replace(pictures={(number, "scan"): picture for number, picture in after.pictures.items()})
    assert verdict(monkeypatch, kind, then, None, now.count("read"), after, {"comparison_receipt_sha256": "2" * 64}) == why


@pytest.mark.parametrize("cut, why", [([(1, "scan")], FEWER), ([(None, "scan")], FEWER), ([(2, "scan")], None)])
def test_a_text_that_is_cut_short_now_is_no_whole_one(monkeypatch, cut, why):
    """As much is left unread as before: the second picture is read for the first time, and one of the two texts is cut short."""
    before, after = outcomes("read", INVALID), outcomes("read", "read")
    assert verdict(monkeypatch, "pptx", 1, before, 2, after, then_left={INVALID: 1}, now_left={"text_incomplete": 1}, cut=cut) == why


def verdict(monkeypatch, kind, then, before, now, after, named=None, *, then_left=None, now_left=None, cut=()):
    """What a renewal decides over a note with `then` and a reading with `now` in their provenance, and these receipts beside them."""
    receipts = {"0" * 64: before, "1" * 64: after}
    monkeypatch.setattr(page_outcomes, "read", lambda *of: receipts[of[4]])

    def provenance(readings, note):
        return {"epoch": 0, "note_sha256": note} | ({"page_texts": ["Seen."]} if readings == "unknown" else {"readings": readings})

    def left(found):
        return [{"job": "read_pages", "reason": reason, "units": units} for reason, units in (found or {}).items()] or None

    kept = {"provenance": json.dumps(provenance(then, "0" * 64) | (named or {})), "convert_model": "m" if then else None,
            "convert_jobs_not_run": json.dumps(left(then_left)), "convert_pages": None}
    result = door_steps.StepResult("done", note={"sha256": "1" * 64}, model="m" if now else None, provenance=provenance(now, "1" * 64),
                                   jobs_not_run=left(now_left))
    return door_steps.page_text_lost({"kind": kind, "sha256": "0" * 64}, kept, roles_of("m"), result, lambda *_, **__: None, renewal=True, cut=cut)


# ---- the rule over readings that nobody chose ---------------------------------------------------------------------------------------------

WORDS = ["read"] * 6 + ["model_abstained", INVALID, "model_budget", REPEATED, "model_unavailable"]


def reading(chance, kind, true, known):
    """One reading of a file whose pictures are `true`: which it finds, in which order, how it numbers them and what becomes of each. The boxes
    of a PDF stand in a grid with gaps, and move by less than a gap. `known`: this reader tells a picture's place or bytes."""
    found = [one for one in true if chance.random() < .9]
    if chance.random() < .3:
        chance.shuffle(found)
    said = {one: chance.choice(WORDS) for one in found}
    left_out = {one for one in found if kind == "pdf" and chance.random() < .2}
    numbers = dict(enumerate((one for one in found if one not in left_out), 1))

    where = {one: chance.choice([0, 0, 0, .4, 6]) for one in found}

    def place(one):
        return one // 4, (0.0, one % 4 * 100 + where[one], 80.0, one % 4 * 100 + 80 + where[one])

    pictures = {number: page_outcomes._picture(said[one]) for number, one in numbers.items()}
    local = {number for number in pictures if kind == "pdf" and chance.random() < .1}
    pictures |= {number: page_outcomes._local(pictures[number]) for number in local if pictures[number].state != "read"}
    facts = {} if not known else {"places": {number: place(one) for number, one in numbers.items()},
                                  "in_tables": tuple(map(place, left_out))} if kind == "pdf" else {"digests": {n: str(one) for n, one in numbers.items()}}
    has = {one: pictures[number].page_model for number, one in numbers.items() if pictures[number].state == "read"}
    return outcomes(pictures=pictures, version=chance.choice(["2.99.0", "3.1.0"]), **facts), has, left_out if known else set(), where


@pytest.mark.parametrize("kind, known", [("pdf", True), ("pptx", True), ("html", True), ("pptx", False)])
def test_no_reading_takes_the_place_of_a_note_that_has_a_text_it_has_not(monkeypatch, kind, known):
    """4,000 pairs of readings. A note gives way only when each of its texts is there, or stands in a table, and every such note does. Where the
    pictures cannot be told apart, only their number is known: no fewer than before."""
    chance, gave_way = random.Random(20261229), 0
    for _ in range(4000):
        true = range(chance.randint(1, 9))
        (before, had, _, was), (after, has, tables, where) = reading(chance, kind, true, known), reading(chance, kind, true, known)
        lost = [one for one, page_model in had.items() if one not in tables and not (one in has and has[one] >= page_model)]
        why = verdict(monkeypatch, kind, sum(had.values()), before, sum(has.values()), after)
        case = before, after, lost, why
        if known:
            assert not (lost and why is None), case
            assert lost or why is None or kind == "pdf" and any(abs(was[one] - where[one]) > 1 for one in had), case      # one that moved is only counted
        else:
            assert why is not None or len(has) >= len(had) and sum(has.values()) >= sum(had.values()), case
        gave_way += why is None
    assert 400 < gave_way < 3600


@pytest.mark.parametrize("weaker, reason", [("described_capped", "description_cap"), ("described_unreviewed", "model_budget")])
def test_a_description_that_was_cut_short_takes_the_place_of_no_whole_one(stand, monkeypatch, weaker, reason):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    before = stand.row(digest)
    next_method(monkeypatch)
    described(monkeypatch, stand, weaker)
    with stand.door() as service:
        stood(before, renew(service, stand, digest), reason, "describe")
        service.again(digest, 0, OPERATION)
        wait_for(lambda: stand.row(digest)["describe_reason"] == weaker)
        next_method(monkeypatch)
        assert older(service) == {}
    monkeypatch.setitem(methods.READING, "docx", 3)
    with stand.door() as service:
        assert renew(service, stand, digest)["convert_method"] == 3      # one that was cut short gives way to another such


def test_a_failed_description_gives_the_note_back_whatever_became_of_the_original_meanwhile(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(path, digest)] = ready(stand, service, "a.docx")
    before = stand.row(digest)
    next_method(monkeypatch)
    with stand.door() as service:
        not_described(monkeypatch, "model_key_refused", before=lambda: Path(path).write_bytes(b"other words"))
        stood(before, renew(service, stand, digest), "model_key_refused", "describe")


def test_a_file_that_used_up_its_starts_is_named_with_the_reason_they_met(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    before = stand.row(digest)
    next_method(monkeypatch)
    not_described(monkeypatch, *["model_unreachable"] * 3)
    with stand.door() as service:
        stood(before, renew(service, stand, digest), "model_unreachable", "describe")


def test_a_failed_description_alone_leaves_the_description_that_was_there(stand, monkeypatch):  # noqa: F811
    """A description that a cap cut short is made again from the text kept beside it, and the note with it is the one that stands meanwhile."""
    described(monkeypatch, stand, "described_capped")
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    before = stand.row(digest)
    assert before["base_note"] is not None
    monkeypatch.setitem(methods.DESCRIPTION, "text", (2, "3" * 64))
    with stand.door() as service:
        assert older(service)[digest]["step"] == "describe"
        not_described(monkeypatch, "model_key_refused")
        stood(before, renew(service, stand, digest, "describe"), "model_key_refused", "describe")
        receipt = json.loads(stand.row(digest)["provenance"])["base_epoch"]
        assert f"{digest}.{receipt}.json" in stand.files()      # the files of the text that stands
        after = renew(service, stand, digest, "describe")
        assert (after["describe_method"], after["reread_failed"], after["previous_note"]) == (2, None, None)


# --- before a start ---------------------------------------------------------------------------------------------------------------------

def test_a_file_whose_text_needs_a_model_that_is_not_there_is_not_started(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    next_method(monkeypatch)
    without_pages(stand)
    before = stand.row(digest), stand.files()
    with stand.door() as service:
        assert older(service)[digest] | {"epoch": 0} == {"epoch": 0, "older": "convert", "step": "full", "pages": True,
                                                         "refused": "model_not_configured", "refused_part": "pages"}
        assert refused(service, digest) == (409, "model_not_configured") and (stand.row(digest), stand.files()) == before
        service.again(digest, 0, OPERATION)      # the person chose this file: the text goes with the setting, as before
        wait_for(lambda: stand.row(digest)["convert_method"] == 2 and stand.row(digest)["describe"] == "done")
        assert "Visible words." not in stand.row(digest)["note"]


def test_the_key_and_the_rule_of_the_page_model_are_asked_before_a_start(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    put(place, var="PAGES_KEY")
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    next_method(monkeypatch)
    place.unlink()
    with stand.door() as service:
        assert (older(service)[digest]["refused"], refused(service, digest)) == ("key_missing", (409, "key_missing"))
    models = Path(stand.env["KOS_MODELS_CONFIG"])
    models.write_text(models.read_text().replace('sources = "all"', f'sources = "listed"\nlisted = [{{ sha256 = "{"0" * 64}" }}]'))
    with stand.door() as service:
        assert (older(service)[digest]["refused"], older(service)[digest]["refused_part"]) == ("egress_not_allowed", "pages")


def test_a_described_file_waits_for_the_model_of_the_description(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest), (_, plain)] = ready(stand, service, "a.docx", "b.docx")
    stand.write("UPDATE items SET describe = 'skipped', describe_reason = 'model_not_configured', describe_method = NULL WHERE sha256 = ?", (plain,))
    next_method(monkeypatch)
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
    with stand.door() as service:
        files = older(service)
        assert (files[digest]["refused"], files[digest]["refused_part"]) == ("model_not_configured", "description")
        assert "refused" not in files[plain]      # it has no description to lose


def test_an_original_with_other_bytes_costs_the_file_nothing(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(path, digest)] = ready(stand, service, "a.docx")
    next_method(monkeypatch)
    words, before = Path(path).read_bytes(), (stand.row(digest), stand.files())
    with stand.door() as service:
        Path(path).write_bytes(b"other words")
        assert "refused" not in older(service)[digest]      # the list reads no original
        renew(service, stand, digest)
        assert (stand.row(digest), stand.files()) == before
        assert (older(service)[digest]["refused"], older(service)[digest]["refused_part"]) == ("source_changed", "original")
        assert refused(service, digest) == (409, "source_changed")
        Path(path).write_bytes(words)
        assert "refused" not in older(service)[digest]
        assert renew(service, stand, digest)["convert_method"] == 2


# --- while it is made -------------------------------------------------------------------------------------------------------------------

def test_while_the_new_text_waits_for_its_description_the_answers_say_that_it_is_a_renewal(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest), (_, chosen)] = ready(stand, service, "a.docx", "b.docx")
        before = {one: stand.row(one)["note_sha256"] for one in (digest, chosen)}
        next_method(monkeypatch)
        seen, real = {}, door_steps.describe

        def describe(item, *args, **kwargs):
            [row], reply = service.lookup([item["sha256"]], OPERATION)["rows"], service.get(item["sha256"], 0, OPERATION)
            seen[item["sha256"]] = row.get("renewing"), reply.get("renewing"), row["previous_note"]["sha256"], reply["previous_note"]["note"]["sha256"]
            return real(item, *args, **kwargs)

        monkeypatch.setattr(door_steps, "describe", describe)
        after = renew(service, stand, digest)
        service.again(chosen, 0, OPERATION)
        wait_for(lambda: chosen in seen and stand.row(chosen)["describe"] == "done")
        assert seen == {digest: (True, True, before[digest], before[digest]), chosen: (None, None, before[chosen], before[chosen])}
        assert after["previous_note"] is None and "renewing" not in service.get(digest, 0, OPERATION)


def test_a_person_who_chooses_the_file_meanwhile_gets_an_ordinary_start(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
        next_method(monkeypatch)
        monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={5: "egress_not_allowed"}))
        with service.changed:      # the worker cannot take the request while the test holds the condition
            service.again(digest, 0, OPERATION, renewal=True)
            service.again(digest, 0, OPERATION)
            assert service.again(digest, 0, OPERATION, renewal=True)["again"]["outcome"] == "queued"
        wait_for(lambda: stand.row(digest)["convert_method"] == 2 and stand.row(digest)["describe"] == "done")
        assert stand.row(digest)["note"].count("Visible words.") == 4


def test_a_renewal_goes_on_as_one_after_a_stop_of_the_service(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    with stand.door() as service:
        [(_, digest)] = ready(stand, service, "a.docx")
    before = stand.row(digest)
    next_method(monkeypatch)
    with closing(DoorStore(stand.instance)) as store:
        store.restart(before["item_id"], renewal=True)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(script={5: "egress_not_allowed"}))
    with stand.door():
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        stood(before, stand.row(digest), "egress_not_allowed")
