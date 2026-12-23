"""SPEC-327 B0, test 19: a local answer model that is slow to reply is served, with its check; a cloud answer job keeps its 30, 15 and 60
seconds. The times are scaled down in the double (the local figures 75, 75 and 160 become 2.5, 2.5 and 6)."""

import pytest

from kos_search.jobs import Timing
from test_answer_graph import FOUR, TIMING, run_case, make, index  # noqa: F401  (fixtures)

SCALED = dict(TIMING, local_answer_deadline=2.5, local_check_deadline=2.5, local_answer_total=6.0)


def test_the_real_figures_are_75_75_and_160_for_a_local_job_and_30_15_and_60_for_a_cloud_one():
    timing = Timing()
    assert (timing.local_answer_deadline, timing.local_check_deadline, timing.local_answer_total) == (75.0, 75.0, 160.0)
    assert (timing.answer_deadline, timing.check_deadline, timing.answer_total) == (30.0, 15.0, 60.0)


def test_a_local_model_that_takes_longer_than_the_cloud_limits_is_answered_with_its_check(make):
    rig = make(local=True, timing=Timing(**SCALED))
    got = run_case(rig, script=[{"delay": 1.5}, {"delay": 1.5}])
    assert got["answer"]["state"] == "answered", got["answer"]
    assert got["answer"]["meaningCheck"]["state"] == "done" and got["answer"]["statements"]


def test_a_local_answer_over_its_limit_is_timed_out(make):
    rig = make(local=True, timing=Timing(**SCALED))
    got = run_case(rig, script=[{"delay": 3.5}])
    assert got["answer"]["state"] == "timed_out", got["answer"]
    assert got["answer"]["passages"]


def test_a_local_check_over_its_limit_rejects_the_answer_as_unavailable(make):
    rig = make(local=True, timing=Timing(**SCALED))
    got = run_case(rig, script=[{}, {"delay": 3.5}])
    assert got["answer"]["state"] == "rejected" and got["answer"]["reason"] == "check_unavailable"
    assert got["answer"]["meaningCheck"]["state"] == "timed_out" and got["answer"]["statements"] == []


def test_the_same_delay_on_a_cloud_answer_job_is_cut_by_its_own_limits(make):
    rig = make(timing=Timing(**SCALED))
    got = run_case(rig, script=[{"delay": 1.5}])
    assert got["answer"]["state"] != "answered"
