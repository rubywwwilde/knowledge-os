"""The spending limit that pictures share with descriptions, the cases that came after the first round and with 1.0.3: a finished paid
description is not given up for pictures that cannot be paid for, a press goes to pictures that nobody has read before it reads the first 16
of a file again, the reason of the limit stands in the count, a file of pictures alone is still a note, a hold is never above what a fresh
limit has, and a renewal of an older method and the press of Retry now meet the same limit. Invented files, models and prices."""

import json
import threading
from types import SimpleNamespace

import pytest

from docx_support import PageStub, fixtures, read, reading_answer, split
from memory_os import harness_worker, methods, page_spend
from memory_os.converters import pdf_text
from memory_os.door import Door, DoorError
from memory_os.model_roles import ModelError
from memory_os.reader import read_host_pdf
from test_a2_later_reading import OPERATION, described, made_cloud, page, stand, wait_for  # noqa: F401
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_page_spend import CAP, PRICES, converted, markdown, nothing_spent, pictures, reader, reason_of  # noqa: F401
from test_pdf_routes import IMAGE, put
from test_waiting_key import keyed, put as put_key


def gone(service, digest, stand):  # noqa: F811
    """The restart of this file has been taken and nothing waits for it any more."""
    item = stand.row(digest)["item_id"]
    wait_for(lambda: item not in service.restarts and "waiting" not in ((row := stand.row(digest))["convert"], row["describe"]))


def paid(monkeypatch):
    monkeypatch.setattr(Door, "_local_recipient", lambda self: False)      # as if the description model were a cloud one


# ---- a finished paid description (opus-1) ----------------------------------------------------------------------------------------


def test_a_finished_paid_description_is_kept_when_the_limit_cannot_pay_for_a_new_one(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    runs = described(monkeypatch, stand)
    made_cloud(stand)
    pictures(monkeypatch, 5)
    monkeypatch.setenv(CAP, "2.00")
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        paid(monkeypatch)
        # Other files took the room after the press was accepted: room for a picture, none for the description (0.05 at the least).
        monkeypatch.setattr(Door, "_check_whole", lambda *args: None)
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
        monkeypatch.setenv(CAP, "0.04")
        before, asked = stand.row(digest), stand.page.asked
        service.again(digest, 0, OPERATION)
        gone(service, digest, stand)
        row = stand.row(digest)
        assert stand.page.asked == asked and len(runs) == 1                      # no picture was paid for, no description made
        assert row["note"] == before["note"] and row["describe"] == "done" and "Described." in markdown(stand, digest)
        assert harness_worker.PILOT_CHARGED == 0. and harness_worker.PILOT_HELD == {}
    assert "last_reason=harness_budget" in caplog.text and "[PUBLICATION_REFUSED]" in caplog.text


def test_the_press_asks_for_the_room_of_a_description_too_and_a_local_one_needs_none(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    made_cloud(stand)
    pictures(monkeypatch, 5)
    monkeypatch.setenv(CAP, "2.00")
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
        monkeypatch.setenv(CAP, "0.04")                       # room for a picture, not for a description
        before = stand.row(digest)
        service.again(digest, 20, OPERATION)                  # a description on this computer costs nothing: the press is taken
        gone(service, digest, stand)
        assert stand.row(digest)["epoch"] > before["epoch"]
        paid(monkeypatch)
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
        before, asked = stand.row(digest), stand.page.asked
        with pytest.raises(DoorError) as refused:
            service.again(digest, 0, OPERATION)
        assert refused.value.code == "model_budget" and stand.row(digest) == before and stand.page.asked == asked


def test_what_is_held_for_a_description_is_given_back_when_it_starts_and_when_the_service_stops(stand, monkeypatch):  # noqa: F811
    runs = described(monkeypatch, stand)
    made_cloud(stand)
    pictures(monkeypatch, 5)
    monkeypatch.setenv(CAP, "2.00")
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        paid(monkeypatch)
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
        held = []
        real = page_spend.hold
        monkeypatch.setattr(page_spend, "hold", lambda item_id: (real(item_id), held.append(dict(harness_worker.PILOT_HELD)))[0])
        service.again(digest, 0, OPERATION)
        wait_for(lambda: len(runs) == 2 and stand.row(digest)["describe"] == "done")
        assert held and held[0] == {stand.row(digest)["item_id"]: pytest.approx(.05)}      # booked before the first picture
        assert harness_worker.PILOT_HELD == {}
        # A hold that nobody will use is given back by the worker, however its file ended.
        harness_worker.PILOT_HELD["a-file-that-is-gone"] = .05
        with service.changed:
            service.changed.notify_all()
        wait_for(lambda: harness_worker.PILOT_HELD == {})


# ---- every press moves forward (opus-6) --------------------------------------------------------------------------------------------


def test_a_press_reads_pictures_that_nobody_has_read_before_it_reads_the_first_16_of_a_file_again(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    pictures(monkeypatch, 20)
    stand.page.usage = {"cost": .02}
    monkeypatch.setenv(CAP, "0.70")
    first, second, third = (converted_in_turn := ("a.docx", "first"), ("b.docx", "second"), ("c.docx", "third"))
    with stand.door() as service:
        digests = [converted(stand, service, name, text) for name, text in (first, second, third)]
        assert [stand.lost(digest) for digest in digests] == [{"model_budget": 4}, {"model_budget": 4}, {"harness_budget": 18}] or \
            [stand.lost(digest) for digest in digests][2].get("harness_budget", 0) > 0
        texts = lambda digest: markdown(stand, digest).count("Visible words.")        # noqa: E731
        before = [texts(digest) for digest in digests]
        # The next day: room for 16 calls. All three are pressed while the worker waits, in the order of the files.
        monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
        monkeypatch.setenv(CAP, "0.34")
        asked = stand.page.asked
        with service.changed:
            for digest in digests:
                service.again(digest, 0, OPERATION)
        for digest in digests:
            gone(service, digest, stand)
        after = [texts(digest) for digest in digests]
        assert stand.page.asked - asked == 16
        assert after[0] == before[0] and after[1] == before[1] and after[2] > before[2]


# ---- the reason of the limit stands in the count (opus-2) --------------------------------------------------------------------------


def test_a_reading_that_ends_for_the_limit_after_a_missing_key_names_the_limit(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    place = keyed(stand, ("cloud_pages",), var="PAGES_KEY")
    monkeypatch.setenv(CAP, "0.01")                           # a cent is always kept back: no room for a picture
    path, digest = stand.source()
    with stand.door() as service:
        stand.submit(service, path, digest)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
        assert stand.lost(digest) == {"key_missing": 5}
        put_key(place, var="PAGES_KEY")
        wait_for(lambda: stand.outcomes() == ["no_gain"])
        assert stand.lost(digest) == {"harness_budget": 5} and stand.page.asked == 0


# ---- a file of pictures alone is still a note (opus-3) ----------------------------------------------------------------------------


@pytest.mark.parametrize("reason", ["harness_budget", "model_unreachable"])
def test_a_docx_of_pictures_alone_is_a_note_that_says_what_was_not_read(monkeypatch, reason):
    from memory_os.model_roles import ModelRoles
    monkeypatch.setattr(ModelRoles, "page_limit_reached", lambda self, beside=0.: reason if reason == "harness_budget" else None)
    stub = PageStub(lambda number, body: reading_answer("A fictional chart."))
    if reason != "harness_budget":
        stub.server.shutdown()
        monkeypatch.setattr(stub, "endpoint", "http://127.0.0.1:9/v1")
    result = read("pictures-only.docx", roles=stub.roles())
    assert result.outcome == "done"
    assert reason in {picture["reason"] for picture in result.pictures}
    _, body = split(result.markdown)
    assert f"the picture could not be read ({reason})" in body


def test_a_docx_of_pictures_alone_without_a_page_model_still_fails_as_before():
    assert (read("pictures-only.docx").outcome, read("pictures-only.docx").reason) == ("failed", "visual_unread")


def test_a_scan_the_limit_left_unread_is_a_note_and_a_scan_a_setting_left_is_not(tmp_path):
    source = put(tmp_path, [IMAGE])

    def refused(reason):
        def read(number, png, mode, **options):
            raise ModelError(reason)
        return read_host_pdf(*source, page_reader=read)

    left = refused("harness_budget")
    assert left.reason is None and "Page 1 \u00b7 not read" in left.markdown and "harness_budget" in left.markdown
    assert left.pages["visual_unread"] == 1
    assert refused("egress_not_allowed").reason == "visual_unread"      # SPEC-090, control (d): a call that a rule refuses


# ---- a hold is never above what a fresh limit has (opus-5) -------------------------------------------------------------------------


def test_one_call_always_goes_with_a_fresh_limit_however_dear_the_listed_prices(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    path = stand.root / "prices"
    text = stand.env["KOS_MODELS_CONFIG"]
    from pathlib import Path
    models = Path(text)
    models.write_text(models.read_text() + PRICES.replace("input = 2.0, output = 8.0", "input = 5.0, output = 25.0"))
    monkeypatch.setenv(CAP, "0.25")                           # a call is held at 0.25 by these prices; the limit has 0.24 to give
    stand.page.usage = {"cost": .05}
    read_page = reader(stand)
    assert reason_of(read_page) == "read" and harness_worker.PILOT_CHARGED == pytest.approx(.05)


def test_a_dear_figure_is_forgotten_when_the_day_changes(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    day = ["2026-12-01"]
    monkeypatch.setattr(harness_worker, "_utc_day", lambda: day[0])
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "owner")
    monkeypatch.setenv(CAP, "2.00")
    stand.page.usage = {"cost": 1.995}
    read_page = reader(stand)
    assert reason_of(read_page, 1) == "read" and reason_of(read_page, 2) == "harness_budget"
    day[0] = "2026-12-02"
    assert reason_of(read_page, 3) == "read"


# ---- the older method and Retry now meet the same limit ----------------------------------------------------------------------------


def renewal(service, digest):
    return service.again(digest, 0, OPERATION, renewal=True)


def test_a_renewal_that_the_limit_cannot_pay_is_not_started_and_costs_the_note_nothing(stand, monkeypatch):  # noqa: F811
    described(monkeypatch, stand)
    made_cloud(stand)
    pictures(monkeypatch, 5)
    monkeypatch.setenv(CAP, "2.00")
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
    monkeypatch.setitem(methods.READING, "docx", 2)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    monkeypatch.setenv(CAP, "0.01")
    before, asked = stand.row(digest), stand.page.asked
    with stand.door() as service:
        with pytest.raises(DoorError) as refused:
            renewal(service, digest)
        assert refused.value.code == "model_budget"
    assert stand.row(digest) == before and stand.page.asked == asked and harness_worker.PILOT_HELD == {}


def test_a_renewal_that_meets_the_limit_in_the_middle_keeps_every_text_and_the_description(stand, monkeypatch):  # noqa: F811
    runs = described(monkeypatch, stand)
    made_cloud(stand)
    pictures(monkeypatch, 5)
    monkeypatch.setenv(CAP, "2.00")
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
    monkeypatch.setitem(methods.READING, "docx", 2)
    paid(monkeypatch)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    monkeypatch.setenv(CAP, "0.10")                           # the description's 0.05 is held first: two pictures fit, not five
    before = stand.row(digest)
    with stand.door() as service:
        renewal(service, digest)
        gone(service, digest, stand)
        row = stand.row(digest)
        assert row["note"] == before["note"] and row["describe"] == "done" and len(runs) == 1
        assert "Picture 5: Visible words." in markdown(stand, digest) or "Picture 5:" in markdown(stand, digest)
        assert row["reread_failed"] == "harness_budget"
        assert harness_worker.PILOT_HELD == {}
