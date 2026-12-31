"""The day's spending limit is one a UTC day, whatever happens to the process: what was spent, and what a request that was under way may
have spent, is on the disk beside the store before the request is sent. Invented files, models and prices; the page model is a loopback
stub that the models file declares a cloud one."""

import json
import signal
import subprocess
import sys

import pytest

from memory_os import harness_worker
from memory_os.door import DoorError
from service_env import clean_environment
from test_a2_later_reading import (OPERATION, made_cloud, page, stand, wait_for)  # noqa: F401 - fixtures
from test_docling_default import isolated_route, runtime  # noqa: F401 - fixtures
from test_page_spend import CAP, converted, pictures

PROFILE = harness_worker.PROFILE_ENV
COUNT = "spending.json"


@pytest.fixture(autouse=True)
def owners_day(monkeypatch):
    monkeypatch.setenv(PROFILE, "owner")
    restarted(monkeypatch)


def restarted(monkeypatch, day=None):
    """What a new process knows: nothing. `day` moves the clock."""
    for name, value in (("PILOT_CHARGED", 0.), ("PILOT_DAY", None), ("PILOT_DEAREST", 0.), ("PILOT_HELD", {})):
        monkeypatch.setattr(harness_worker, name, value)
    if day is not None:
        monkeypatch.setattr(harness_worker, "_utc_day", lambda: day)


def count(stand):
    return json.loads((stand.instance / COUNT).read_text())


def lines(caplog, block):
    return [dict(part.split("=", 1) for part in line.split() if "=" in part) for line in caplog.messages if f"[{block}]" in line]


def refused(service, digest):
    with pytest.raises(DoorError) as error:
        service.again(digest, 0, OPERATION)
    return error.value.code


def spent(stand, monkeypatch, limit="0.10", cost=.02):
    """Twenty pictures at `cost` each stop at the limit; then the app is closed."""
    made_cloud(stand)
    pictures(monkeypatch, 20)
    monkeypatch.setenv(CAP, limit)
    stand.page.usage = {"cost": cost}
    with stand.door() as service:
        digest = converted(stand, service)
        wait_for(lambda: stand.row(digest)["convert"] == "done")
    return digest


def test_a_restart_on_the_same_day_does_not_give_the_limit_again(stand, monkeypatch):  # noqa: F811
    digest = spent(stand, monkeypatch)
    asked = stand.page.asked
    assert asked == 4                                        # 0.08 is spent, and a cent of the limit is never reached
    restarted(monkeypatch)
    with stand.door() as service:
        assert refused(service, digest) == "model_budget" and stand.page.asked == asked
        other = converted(stand, service, "b.docx", "another file")
        assert stand.page.asked == asked and stand.lost(other) == {"harness_budget": 20}


def test_a_raised_limit_gives_the_difference_and_the_next_day_the_whole(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    digest = spent(stand, monkeypatch)
    monkeypatch.setenv(CAP, "0.15")
    restarted(monkeypatch)
    with stand.door() as service:
        epoch = stand.row(digest)["epoch"]
        service.again(digest, 20, OPERATION)
        wait_for(lambda: stand.row(digest)["epoch"] > epoch and stand.row(digest)["convert"] == "done")
        assert stand.page.asked == 4 + 3                     # 0.08 and 0.06: the limit now is 0.15
    assert lines(caplog, "SPENDING_COUNT_STARTED")[-1] | {"operation": ""} == {
        "operation": "", "outcome": "kept", "cost_usd": "0.080000"}
    restarted(monkeypatch, "2999-01-01")
    with stand.door() as service:
        epoch = stand.row(digest)["epoch"]
        service.again(digest, 20, OPERATION)
        wait_for(lambda: stand.row(digest)["epoch"] > epoch and stand.row(digest)["convert"] == "done")
        assert stand.page.asked == 7 + 7
    assert lines(caplog, "SPENDING_COUNT_STARTED")[-1]["outcome"] == "new_day"
    assert count(stand)["day"] == "2999-01-01" and count(stand)["charged_usd"] == pytest.approx(.14)


def test_a_kill_in_the_middle_of_a_request_leaves_its_room_taken(tmp_path, monkeypatch):
    program = ("import os, signal, sys\nfrom memory_os import harness_worker\n"
               "harness_worker.configure_count(sys.argv[1], lambda *args, **facts: None)\n"
               "with harness_worker._reserve(.5) as budget:\n    budget.requests[1] = .5\n    budget.outcomes[1] = .1\n"
               "with harness_worker._reserve(.3) as budget:\n    os.kill(os.getpid(), signal.SIGKILL)\n")
    ended = subprocess.run([sys.executable, "-c", program, str(tmp_path)], env=clean_environment(**{PROFILE: "owner", CAP: "1.00"}), timeout=60)
    assert ended.returncode == -signal.SIGKILL
    assert json.loads((tmp_path / COUNT).read_text())["charged_usd"] == pytest.approx(.4)
    monkeypatch.setenv(CAP, "1.00")
    harness_worker.configure_count(tmp_path, lambda *args, **facts: None)
    assert harness_worker.ceiling_left() == pytest.approx(.59)


def test_a_model_known_to_cost_more_is_booked_at_that_after_a_restart_too(stand, monkeypatch):  # noqa: F811
    digest = spent(stand, monkeypatch, limit="0.20", cost=.06)
    assert stand.page.asked == 3
    monkeypatch.setenv(CAP, "0.23")
    restarted(monkeypatch)
    with stand.door() as service:
        assert refused(service, digest) == "model_budget"    # 0.04 are left: a call of 0.06 does not fit
    assert stand.page.asked == 3


@pytest.mark.parametrize("left", ["", "{\"day\": ", "[1]", "{\"day\": 3, \"charged_usd\": 0}", "{\"day\": \"2026-02-02\"}",
                                  "{\"day\": \"2026-02-02\", \"charged_usd\": NaN}", "{\"day\": \"2026-02-02\", \"charged_usd\": -5}"])
def test_a_damaged_count_is_taken_as_a_limit_used_up_today_and_says_so(stand, monkeypatch, caplog, left):  # noqa: F811
    caplog.set_level("INFO")
    digest = spent(stand, monkeypatch)
    (stand.instance / COUNT).write_text(left)
    restarted(monkeypatch)
    with stand.door() as service:
        assert refused(service, digest) == "model_budget" and stand.page.asked == 4
    said = lines(caplog, "SPENDING_COUNT_STARTED")[-1]
    assert (said["outcome"], said["cost_usd"]) == ("damaged", "0.100000")
    # A higher limit gives the difference, and the next day starts clean, also when the file is still the damaged one.
    monkeypatch.setenv(CAP, "0.15")
    restarted(monkeypatch)
    with stand.door() as service:
        assert harness_worker.ceiling_left() == pytest.approx(.04)
    (stand.instance / COUNT).write_text(left)
    restarted(monkeypatch, "2999-01-01")
    with stand.door() as service:
        assert harness_worker.ceiling_left() == pytest.approx(.14)


def test_a_missing_count_starts_at_nothing_and_says_so(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    spent(stand, monkeypatch)
    assert lines(caplog, "SPENDING_COUNT_STARTED")[0]["outcome"] == "missing"


def test_what_cannot_be_written_down_is_not_sent(stand, monkeypatch, caplog):  # noqa: F811
    caplog.set_level("INFO")
    made_cloud(stand)
    pictures(monkeypatch, 3)
    monkeypatch.setenv(CAP, "1.00")
    (stand.instance / (COUNT + ".tmp")).mkdir()
    with stand.door() as service:
        digest = converted(stand, service)
    assert stand.page.asked == 0 and stand.lost(digest) == {"harness_budget": 3}
    assert harness_worker.PILOT_CHARGED == 0. and lines(caplog, "SPENDING_COUNT_NOT_WRITTEN")


def test_a_local_model_is_free_and_nothing_is_written(stand, monkeypatch):  # noqa: F811
    monkeypatch.setenv(CAP, "0.01")
    (stand.instance / COUNT).write_text("damaged")
    stand.page.usage = {"cost": 3.}
    with stand.door() as service:
        assert stand.lost(converted(stand, service)) == {}
    assert stand.page.asked == 5 and (stand.instance / COUNT).read_text() == "damaged"


def test_without_the_owners_profile_the_count_is_the_process_own(stand, monkeypatch):  # noqa: F811
    monkeypatch.delenv(PROFILE)
    digest = spent(stand, monkeypatch)
    assert not (stand.instance / COUNT).exists() and stand.lost(digest) == {"harness_budget": 16}
