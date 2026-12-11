"""SPEC-081 amendment 10, F1: the worker's process total exists only when the instance sets the variable."""
import threading

import pytest

from memory_os import harness_worker

CAP = harness_worker.PILOT_CAP_ENV


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.delenv(CAP, raising=False)
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)


def _spend(limit, charge):
    with harness_worker._reserve(limit) as budget:
        budget.requests["r"] = charge
        budget.outcomes["r"] = charge


def test_ac67_f1_a_the_hidden_constant_is_gone():
    assert not hasattr(harness_worker, "MAX_PILOT_SPEND")


def test_ac67_f1_b_ten_units_in_one_process_with_the_variable_unset():
    for _ in range(10):
        _spend(.10, .10)
    assert harness_worker.PILOT_CHARGED == 0.


def test_ac67_f1_c_unset_keeps_no_total_and_takes_no_lock(monkeypatch):
    class Boom:
        def __enter__(self):
            raise AssertionError("lock taken")

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(harness_worker, "PILOT_LOCK", Boom())
    with harness_worker._reserve(1.5) as budget:
        assert isinstance(budget, harness_worker._PilotBudget) and budget.limit == 1.5




def test_ac67_f1_e_a_set_variable_is_a_process_ceiling(monkeypatch):
    monkeypatch.setenv(CAP, "0.20")
    _spend(.10, .10)
    _spend(.10, .10)
    with pytest.raises(RuntimeError, match="harness_budget$"):
        with harness_worker._reserve(.10):
            pass
    assert harness_worker.PILOT_CHARGED == pytest.approx(.20)


def test_ac67_f1_f_a_set_variable_above_the_old_bound_is_accepted(monkeypatch):
    monkeypatch.setenv(CAP, "5")
    with harness_worker._reserve(.5):
        pass


def test_ac67_f1_g_two_threads_share_the_ceiling(monkeypatch):
    monkeypatch.setenv(CAP, "0.20")
    done, refused, gate = [], [], threading.Barrier(2)

    def run():
        gate.wait()
        try:
            with harness_worker._reserve(.15) as budget:
                done.append(1)
                budget.requests["r"] = .15
                budget.outcomes["r"] = .15
                threading.Event().wait(.05)
        except RuntimeError as error:
            refused.append(str(error))

    threads = [threading.Thread(target=run) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(done) == 1 and refused == ["harness_budget"]


@pytest.mark.parametrize("value", ["0", "0.0", "-1", "abc", "1e3", "", " 1", "1" * 65])
def test_ac67_f1_h_a_bad_value_fails_the_config(monkeypatch, value):
    monkeypatch.setenv(CAP, value)
    with pytest.raises(RuntimeError, match="harness_budget_config"):
        with harness_worker._reserve(.1):
            pass
