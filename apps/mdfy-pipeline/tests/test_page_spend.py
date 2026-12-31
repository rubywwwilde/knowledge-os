"""Calls that read pictures count toward the spending limit the person set for descriptions (`MEMORY_OS_DSH_PILOT_CAP_USD`): they are booked
before they are sent, settled by what the provider says, and none is sent once the limit has no room. Invented files, models and prices; the
page model is a loopback stub that the models file declares a cloud one."""

import threading
from pathlib import Path
from time import monotonic, sleep
from types import SimpleNamespace

import pytest

import test_harness_spec095
from memory_os import harness_enrich, harness_passes, harness_worker, model_roles, not_run, page_outcomes
from memory_os.converters import docling_comparison, docling_image_trial
from memory_os.door import Door, DoorError
from memory_os.model_roles import ModelError, ModelRoles
from harness_support import fake_generate, good_worker_rows
from test_a2_later_reading import (OPERATION, consistent, convert_stub, described, groups, made_cloud, page, rows_of,  # noqa: F401
                                   stand, wait_for)
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_model_config import HEAD, OPENAI, RULE, load

CAP = "MEMORY_OS_DSH_PILOT_CAP_USD"
DIGEST = "d" * 64


@pytest.fixture(autouse=True)
def nothing_spent(monkeypatch):
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)


def pictures(monkeypatch, count):
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(count))


def converted(stand, service, name="a.docx", text="fictional"):
    path, digest = stand.source(name, text)
    stand.submit(service, path, digest)
    wait_for(lambda: stand.row(digest)["convert"] == "done")
    return digest


def markdown(stand, digest):
    return stand.row(digest)["note"]


def figures(caplog):
    """The line of each file: how many calls, what they cost, and how many of them nobody named a cost for."""
    return [tuple(dict(part.split("=", 1) for part in line.split() if "=" in part)[key] for key in ("count", "cost_usd", "uncertain"))
            for line in caplog.text.splitlines() if "[PICTURE_CALLS_COUNTED]" in line]


def reader(stand):
    return ModelRoles.from_env(stand.env).page_reader(DIGEST, unit="picture")


def reason_of(read, number=1):
    try:
        read(number, b"png", "scan")
    except ModelError as error:
        return error.args[0]
    return "read"


# ---- the worker, from the file to the note --------------------------------------------------------------------------------------


def test_twenty_pictures_stop_at_the_limit_and_the_file_is_a_note_that_waits_for_a_person(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    made_cloud(stand)
    pictures(monkeypatch, 20)
    monkeypatch.setenv(CAP, "0.10")
    stand.page.usage = {"cost": .03, "prompt_tokens": 900, "completion_tokens": 300}
    with stand.door() as service:
        digest = converted(stand, service)
        assert stand.page.asked == 3
        assert stand.lost(digest) == {"harness_budget": 17}
        assert "Picture 3: Visible words." in markdown(stand, digest) and "The words of the file." in markdown(stand, digest)
        assert harness_worker.PILOT_CHARGED == pytest.approx(.09)
        assert figures(caplog) == [("3", "0.090000", "0")]
        wait_for(lambda: rows_of(service, digest).get("unread_pages") == "person")
        assert [(g["stage"], g["count"]) for g in groups(service, "pages_unread")] == [("convert", 1)]
        sleep(.4)                                            # several rechecks: nothing asks again by itself
        assert stand.page.asked == 3 and stand.outcomes() == []

        # A press while there is no room is refused beforehand, and the note stands.
        before = stand.row(digest)
        with pytest.raises(DoorError) as refused:
            service.again(digest, 0, OPERATION)
        assert refused.value.code == "model_budget" and stand.row(digest) == before and stand.page.asked == 3

        # Room for one picture only: what was read stays.
        monkeypatch.setenv(CAP, "0.14")
        service.again(digest, 20, OPERATION)
        wait_for(lambda: stand.row(digest)["epoch"] > before["epoch"] and stand.row(digest)["convert"] == "done")
        assert stand.page.asked == 4 and "Picture 3: Visible words." in markdown(stand, digest)
        assert stand.lost(digest) == {"harness_budget": 17}

        # Room again, by a higher limit here and by the next day under `owner`: the press reads what one conversion may read.
        monkeypatch.setenv(CAP, "2.00")
        epoch = stand.row(digest)["epoch"]
        service.again(digest, 20, OPERATION)
        wait_for(lambda: stand.row(digest)["epoch"] > epoch and stand.row(digest)["convert"] == "done")
        assert stand.page.asked == 20 and stand.lost(digest) == {"model_budget": 4}
        assert "Picture 16: Visible words." in markdown(stand, digest)
        consistent(stand, digest)


def test_pictures_past_the_number_that_is_read_are_a_loss_and_nothing_asks_for_the_first_ones_again(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setattr(docling_comparison, "prepare_office", convert_stub(20, dict.fromkeys(range(17, 21), "picture_count_limit")))
    stand.page.usage = {"cost": .02}
    with stand.door() as service:
        digest = converted(stand, service)
        sleep(.4)                                            # several rechecks
        assert stand.lost(digest) == {"picture_count_limit": 4} and groups(service, "pages_unread") == []
        assert stand.page.asked == 16 and stand.outcomes() == []


def test_two_files_in_a_row_share_the_limit(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    made_cloud(stand)
    monkeypatch.setenv(CAP, "0.15")
    stand.page.usage = {"cost": .02}
    with stand.door() as service:
        first, second = converted(stand, service), converted(stand, service, "b.docx", "another")
        assert (stand.lost(first), stand.lost(second)) == ({}, {"harness_budget": 3}) and stand.page.asked == 7
    assert figures(caplog) == [("5", "0.100000", "0"), ("2", "0.040000", "0")]


@pytest.mark.parametrize("limit", [None, "0.01"])
def test_a_local_page_model_is_never_held_up(stand, monkeypatch, caplog, limit):  # noqa: F811
    caplog.set_level("INFO")
    if limit is not None:
        monkeypatch.setenv(CAP, limit)
    stand.page.usage = {"cost": 3.0}
    with stand.door() as service:
        assert stand.lost(converted(stand, service)) == {}
    assert stand.page.asked == 5 and harness_worker.PILOT_CHARGED == 0. and figures(caplog) == [("5", "0.000000", "0")]


def test_a_provider_that_names_no_cost_is_counted_at_the_reservation(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    made_cloud(stand)
    monkeypatch.setenv(CAP, "0.10")
    with stand.door() as service:
        assert stand.lost(converted(stand, service)) == {"harness_budget": 1}
    assert stand.page.asked == 4 and harness_worker.PILOT_CHARGED == pytest.approx(.08) and figures(caplog) == [("4", "0.080000", "4")]


def test_without_a_limit_a_cloud_model_reads_as_before_and_the_figure_is_said(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    made_cloud(stand)
    with stand.door() as service:
        assert stand.lost(converted(stand, service)) == {}
    assert stand.page.asked == 5 and figures(caplog) == [("5", "0.100000", "5")]


def test_a_limit_that_cannot_be_read_is_not_taken_for_no_limit(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setenv(CAP, "2,00")
    with stand.door() as service:
        assert stand.lost(converted(stand, service)) == {"harness_budget_config": 5}
    assert stand.page.asked == 0


@pytest.mark.parametrize("paid", [True, False])
def test_a_finished_description_is_not_given_up_for_a_press_without_room(stand, monkeypatch, paid):  # noqa: F811
    runs = described(monkeypatch, stand)
    made_cloud(stand)
    if paid:
        monkeypatch.setattr(Door, "_local_recipient", lambda self: False)      # as if its model were a cloud one
    monkeypatch.setenv(CAP, "0.01")                          # not one picture: a cent is always kept back
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["describe"] == "done")
        before = stand.row(digest)
        if paid:
            with pytest.raises(DoorError) as refused:
                service.again(digest, 0, OPERATION)
            assert refused.value.code == "model_budget" and stand.row(digest) == before and len(runs) == 1
        else:                                                # one on this computer costs nothing and is made again
            service.again(digest, 20, OPERATION)
            wait_for(lambda: len(runs) == 2 and stand.row(digest)["describe"] == "done")
    assert stand.page.asked == 0


# ---- one call -------------------------------------------------------------------------------------------------------------------


def test_calls_at_the_same_time_cannot_pass_the_limit_together(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setenv(CAP, "0.05")
    stand.page.usage = {"cost": .02}
    go, answers = threading.Event(), []
    stand.page.on_ask = lambda number: go.wait(20)
    files = [reader(stand) for _ in range(4)]
    threads = [threading.Thread(target=lambda read=read: answers.append(reason_of(read))) for read in files]
    for thread in threads:
        thread.start()
    try:
        wait_for(lambda: len(answers) == 2)                  # refused while the first two have no answer yet
        assert answers == ["harness_budget"] * 2 and harness_worker.PILOT_CHARGED == pytest.approx(.04)
    finally:
        go.set()
        for thread in threads:
            thread.join(20)
    assert sorted(answers) == ["harness_budget", "harness_budget", "read", "read"] and stand.page.asked == 2


def test_an_answer_that_never_comes_stays_booked(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setenv(CAP, "1.00")
    monkeypatch.setattr(model_roles, "CALL_SECONDS", 1.5)
    go = threading.Event()
    stand.page.on_ask = lambda number: go.wait(20)
    try:
        assert reason_of(reader(stand)) == "model_timeout"
    finally:
        go.set()
    assert harness_worker.PILOT_CHARGED == pytest.approx(.02)


@pytest.mark.parametrize("status", [401, 429, 500, None])
def test_a_call_that_the_provider_did_not_take_costs_nothing(stand, monkeypatch, status):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setenv(CAP, "1.00")
    read = reader(stand)
    if status is None:
        stand.page.down()
    else:
        stand.page.status = status
    assert reason_of(read) in {"model_refused", "model_unavailable", "model_unreachable"}      # no key is named here: 401 is a refusal
    assert harness_worker.PILOT_CHARGED == pytest.approx(0.)


PRICES = '[jobs.read_pages.listed_prices]\ncloud_pages = { input = 2.0, output = 8.0, listed_on = "2026-12-01" }\n'
PATHS = 'settled_cost = "usage.plan.cost"\ndrawn_allowance = "usage.plan.drawn"\n'
TOKENS = {"prompt_tokens": 1000, "completion_tokens": 1000}


@pytest.mark.parametrize("extra, usage, charged", [
    ("", {"cost": .004, **TOKENS}, .004),                                  # what the provider says, before any price
    (PRICES, {"cost": .004, **TOKENS}, .004),
    (PRICES, TOKENS, .010),                                                # tokens times the listed price
    (PRICES, {"prompt_tokens": 1000}, .084),                               # not both counts: the reservation of listed prices
    (PATHS, {"cost": .004, "plan": {"cost": .006, "drawn": .001}}, .006),  # the provider's own field, as for descriptions
    (PATHS, {"plan": {"drawn": .001}}, .001),
    (PATHS, {"plan": {"cost": 0, "drawn": 0}, **TOKENS}, .02),             # a zero beside output tokens is no price
    ("", {"cost": "free"}, .02),
])
def test_what_a_call_costs(stand, monkeypatch, extra, usage, charged):  # noqa: F811
    made_cloud(stand)
    path = Path(stand.env["KOS_MODELS_CONFIG"])
    text = path.read_text()
    path.write_text(text.replace("[providers.cloud_pages]\n", "[providers.cloud_pages]\n" + extra) if extra == PATHS else text + extra)
    monkeypatch.setenv(CAP, "1.00")
    stand.page.usage = usage
    assert reason_of(reader(stand)) == "read" and harness_worker.PILOT_CHARGED == pytest.approx(charged)


def test_a_dearer_call_raises_the_next_reservation(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setenv(CAP, "0.25")
    stand.page.usage = {"cost": .11}
    read = reader(stand)
    assert [reason_of(read, number) for number in (1, 2, 3)] == ["read", "read", "harness_budget"]
    assert harness_worker.PILOT_CHARGED == pytest.approx(.22)


def test_pictures_and_descriptions_have_one_count_and_a_new_day_starts_it_anew(stand, monkeypatch):  # noqa: F811
    made_cloud(stand)
    day = ["2026-12-01"]
    monkeypatch.setattr(harness_worker, "_utc_day", lambda: day[0])
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "owner")
    monkeypatch.setenv(CAP, "0.10")
    stand.page.usage = {"cost": .03}
    read = reader(stand)
    assert [reason_of(read, number) for number in range(1, 5)] == ["read"] * 3 + ["harness_budget"]
    assert harness_worker.ceiling_left() < harness_passes.MIN_CEILING       # a description starts no pass: `model_budget`, as before
    day[0] = "2026-12-02"
    assert reason_of(read, 5) == "read" and harness_worker.PILOT_CHARGED == pytest.approx(.03)


@pytest.mark.parametrize("free", [False, True])
def test_a_description_meets_the_limit_that_pictures_used_up_as_before_and_a_local_one_does_not(stand, monkeypatch, free):  # noqa: F811
    made_cloud(stand)
    monkeypatch.setenv(CAP, "0.10")
    stand.page.usage = {"cost": .03}
    read = reader(stand)
    assert [reason_of(read, number) for number in range(1, 5)] == ["read"] * 3 + ["harness_budget"]
    keys = harness_enrich.Keys(("k1", "k2"))
    keys.recipient = {**test_harness_spec095.KEYS.recipient, "free": free}
    monkeypatch.setattr(test_harness_spec095, "KEYS", keys)
    run = test_harness_spec095.Run(monkeypatch, test_harness_spec095.BASE, [test_harness_spec095.good(), {"fields": {}, "changed": False}])
    if free:
        run.run()
        assert [call["limit"] for call in run.calls] == [pytest.approx(.09)] * 2
        fake_generate(monkeypatch, good_worker_rows(), [{"event": "request", "request": 1, "charged_upper_usd": .07, "request_bytes": 9}])
        harness_worker.generate(view=b"VIEW", prompt="p", boundaries=None, key="k", recipient=keys.recipient, deadline=monotonic() + 100,
                                cancelled=None, event=lambda name, **facts: None, limit=.09, uncertain_margin=.10, long_overlay=True, seconds=50)
    else:
        with pytest.raises(harness_enrich.HarnessFailure) as stopped:
            run.run()
        assert (stopped.value.reason, stopped.value.detail) == ("model_budget", "harness_budget") and not run.calls
    assert harness_worker.PILOT_CHARGED == pytest.approx(.09)


# ---- the reason, where a picture is counted and compared --------------------------------------------------------------------------


def test_a_scan_left_for_the_limit_is_not_called_a_page_without_text():
    with not_run.collecting() as ledger:
        docling_comparison.note_unread_crops(SimpleNamespace(default=True), "pdf", {1: "harness_budget", 2: "model_abstained"}, no_text={1, 2})
    assert ledger == {"harness_budget": 1, "no_ocr": 1}
    with not_run.collecting() as ledger:
        docling_image_trial.note_unread_pictures([1], {}, [{"picture": 1, "mode": "scan", "outcome": "harness_budget"}], no_text={1})
    assert ledger == {"harness_budget": 1}


def test_another_models_partial_reading_does_not_take_the_place_of_texts_the_limit_kept_it_from():
    def outcomes(*reasons):
        found = {number: page_outcomes._picture(reason) for number, reason in enumerate(reasons, 1)}
        return page_outcomes.Outcomes(found, {}, {}, {}, True)

    assert page_outcomes.text_lost(outcomes("read", "read"), outcomes("read", "harness_budget"), same_model=False) == "harness_budget"
    assert page_outcomes.text_lost(outcomes("read", "read"), outcomes("read", "model_refused"), same_model=False) is None


# ---- the models file --------------------------------------------------------------------------------------------------------------


def test_the_page_job_takes_listed_prices_of_its_providers(tmp_path):
    job = '[jobs.read_pages]\nuse = ["openai:m-page"]\n'
    row = '{ input = 2.5, output = 10.0, listed_on = "2026-12-01" }'
    routed = '[jobs.read_pages.request]\nprovider = { order = ["Alpha", "Beta"] }\n'
    table = "[jobs.read_pages.listed_prices]\n"
    good = load(tmp_path, HEAD + OPENAI + RULE + job + table + f"openai = {row}\n", {"STUB_KEY": "k" * 8})
    assert good.valid and good.jobs["read_pages"].listed_prices == (("openai", 2.5, 10., "2026-12-01"),)
    pinned = load(tmp_path, HEAD + OPENAI + RULE + job + routed + table + f"alpha = {row}\nbeta = {row}\n", {"STUB_KEY": "k" * 8})
    assert [name for name, *_ in pinned.jobs["read_pages"].listed_prices] == ["alpha", "beta"]
    for rows, expected in ((f"other = {row}\n", "unknown_key"), ("openai = { input = 0, output = 1.0, listed_on = \"2026-12-01\" }\n", "field_type_invalid")):
        bad = load(tmp_path, HEAD + OPENAI + RULE + job + table + rows, {"STUB_KEY": "k" * 8})
        assert expected in [error.reason for error in bad.errors]
