"""SPEC-091 AC-B3: the answer settles on the declared figure, never on a zero `usage.cost`, and both caps bind on it. The stub is
declared as Go (`settled_cost`, `drawn_allowance`) in separate data directories; the ledger is read from its file."""
import sqlite3

import pytest

from kos_search.answer import Answerer
from kos_search.models import Models
from test_answer import GOOD, OP, rig  # noqa: F401

GO = {"settled_cost": "usage.opencode.list_cost", "drawn_allowance": "usage.opencode.allowance", "session_header": "x-opencode-session"}


def go_rig(rig, usage, **options):
    made, stub = rig(lambda body: GOOD, provider_extra=GO, **options)
    stub.chat_usage = usage
    return made, stub


def booked(tmp_path):
    with sqlite3.connect(tmp_path / "index" / "answer_spend.sqlite3") as db:
        return [row[0] for row in db.execute("SELECT amount FROM spend ORDER BY id")]


def test_b3_1_the_day_cap_binds_on_the_declared_figure_and_the_provider_call_line_carries_it(tmp_path, rig, capfd):
    made, stub = go_rig(rig, {"completion_tokens": 50, "cost": 0, "opencode": {"list_cost": 0.0008, "allowance": 0.0005}},
                        caps={"spend_cap_per_day": 0.003})                # an answer is the writer's call and the check's: 0.0016
    assert made.ask()["answer"]["state"] == "answered" and made.ask()["answer"]["state"] == "answered"
    third = made.ask()
    assert (third["answer"]["state"], third["answer"]["reason"]) == ("refused", "daily_cap_reached")
    assert len(stub.writes()) == 2
    made.close()
    restarted = Answerer.configure(Models(made.env), tmp_path / "index", timing=made.timing)
    restarted.start()
    try:
        assert restarted.answer({"query": "When?"}, OP, made.search)["answer"]["reason"] == "daily_cap_reached"
    finally:
        restarted.stop()
    assert len(stub.writes()) == 2 and booked(tmp_path) == [pytest.approx(0.0008)] * 4
    calls = [line for line in capfd.readouterr().err.splitlines() if "PROVIDER_CALL" in line and "job=answer" in line]
    assert len(calls) == 4 and all("cost=0.0008" in line and "allowance=0.0005" in line for line in calls)


@pytest.mark.parametrize("usage", [{"completion_tokens": 50, "cost": 0},
                                   {"completion_tokens": 50, "cost": 0, "opencode": {"list_cost": 0, "allowance": 0}}])
def test_b3_2_3_an_unknown_or_zero_figure_with_output_books_the_per_answer_cap(tmp_path, rig, usage):
    made, _ = go_rig(rig, usage)
    assert made.ask()["answer"]["state"] == "answered"
    assert booked(tmp_path) == [pytest.approx(0.02)] * 2            # the writer's call and the check's


def test_b3_4_a_429_books_nothing_and_the_answer_fails_rate_limited(tmp_path, rig):
    made, stub = go_rig(rig, {"completion_tokens": 50, "cost": 0})
    stub.mode = {"status": 429}
    got = made.ask()
    assert got["answer"]["reason"] == "rate_limited" and got["answer"]["passages"]        # the results stand
    assert booked(tmp_path) == [0.0]
