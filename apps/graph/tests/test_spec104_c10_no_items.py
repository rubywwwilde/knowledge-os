"""SPEC-104 C10.1, C10.2 and C10.4 (AC-38, the route half): a stopped pass whose kept part holds no object and no link describes
nothing, so the pass ends `no_output` with the stop's reason and the note run ends `not_done`; a pass that ended by itself, or a part
with one object, is published as before. The fake runner stands for the worker, the broker's stop is a recorded repeat. Invented data."""
import pytest

from extraction_support import obj
from harness_support import events, items
from staged_support import proposal
from test_amendment4 import CIDS
from test_harness_budget import decided, process, stand  # noqa: F401
from test_harness_cut import Steps, ended, reviewed
from test_harness_repeat import stop_repeat
from test_extraction_cli import QUOTE

from kos_graph.harness import runner
from kos_graph.store import Store

THREE = items(proposal("p1", "root", "Warehouse", "A building where goods are kept.", QUOTE),
              proposal("p2", "link", "supplies", "One party supplies another.", QUOTE),
              proposal("p3", "link", "stores", "One party keeps something of another.", QUOTE))
ONE_OBJECT = items(obj("o1", "organization", "Kestrel Shelving Ltd", QUOTE), proposal("p1", "root", "Warehouse", "A building.", QUOTE))


def finished(err):
    return [line for line in err.splitlines() if "NOTE_RUN_FINISHED" in line][-1]


def entries(data):
    return Store.open(data, write=False).q("SELECT * FROM inbox_entries")


def test_38_a_stopped_pass_that_kept_three_proposals_and_nothing_else_describes_nothing(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat([THREE]))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="0.10")
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert (checked["proposed"], checked["kept"], checked["proposals"], checked["objects"], checked["refused"]) == ("3", "3", "3", "0", "no_items")
    assert ended(err) == [("1", "no_output", "harness_repeat")]
    assert decided(err)[0]["reason"] == "none_kept" and decided(err)[0]["published"] == "0"
    assert "result=not_done" in finished(err) and "reason=harness_repeat" in finished(err)
    assert "PROPOSALS_FOUND" not in err and entries(data) == []
    assert code == 7


def test_38_the_note_is_read_again_by_the_next_process(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    process(lake, data, capsys, monkeypatch, Steps(stop_repeat([THREE])), CIDS[0], cap="0.10")
    second = Steps(stop_repeat([THREE]))
    code, out, err = process(lake, data, capsys, monkeypatch, second, CIDS[0], cap="0.10")
    assert len(second.specs) == 1 and ended(err) == [("1", "no_output", "harness_repeat")]      # not skipped as `unchanged`


def test_38_a_stopped_part_with_one_object_besides_is_published_described_and_the_note_is_done(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(stop_repeat([ONE_OBJECT]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert "refused" not in checked and checked["objects"] == "1"
    assert ended(err)[0] == ("1", "described", "-") and decided(err)[0]["published"] == "1"
    assert "result=done" in finished(err) and code == 0


def test_38_a_pass_that_ended_by_itself_with_proposals_only_is_published_as_today(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, monkeypatch, Steps(reviewed(THREE), reviewed(items(changed=False))), CIDS[0], cap="1.0")
    assert "refused" not in events(err, "HARNESS_PASS_CHECKED")[0]
    assert ended(err)[0] == ("1", "described", "-") and "result=done" in finished(err)


def test_38_a_pass_that_ended_by_itself_and_found_nothing_is_a_valid_answer(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    code, out, err = process(lake, data, capsys, monkeypatch, Steps(reviewed(items()), reviewed(items(changed=False))), CIDS[0], cap="1.0")
    assert "refused" not in events(err, "HARNESS_PASS_CHECKED")[0]
    assert ended(err)[0] == ("1", "described", "-") and "result=done" in finished(err)



def stopped_review(text, reason="harness_repeat", kind="repeat"):
    """A review whose answer reached the check with a stop's reason (a stopped review normally exports nothing; this is the case C10.1 judges)."""
    return lambda spec: runner.Result(outcome="answered", answer=text.encode(), limit=spec.limit, bound_reason=reason, stop_kind=kind,
                                      requests=[{"n": 1, "bytes": 100, "status": 200, "provider": "wafer", "tokens_in": 1, "tokens_out": 1,
                                                 "cost": 0.01, "charged": 0.01}])


@pytest.mark.parametrize("reason, kind", [("harness_repeat", "repeat"), ("harness_no_progress", "no_progress")])
def test_38_a_stopped_review_that_kept_only_proposals_is_not_kept_and_the_previous_answer_stands(stand, capsys, monkeypatch, reason, kind):  # noqa: F811
    lake, data, tmp = stand
    script = Steps(reviewed(ONE_OBJECT), stopped_review(THREE, reason, kind), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert ended(err)[:2] == [("1", "described", "-"), ("2", "no_output", reason)]
    assert events(err, "HARNESS_PASS_CHECKED")[1]["refused"] == "no_items"
    assert decided(err)[0]["published"] == "1" and "result=done" in finished(err)        # the draft stays published


def test_38_when_the_review_would_replace_items_with_nothing_the_nothing_kept_reason_wins(stand, capsys, monkeypatch):  # noqa: F811
    lake, data, tmp = stand
    empty = items(changed=True)
    script = Steps(reviewed(ONE_OBJECT), stopped_review(empty), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="1.0")
    assert ended(err)[:2] == [("1", "described", "-"), ("2", "unchanged", "-")]      # A4: an empty change set is a review that changed nothing
    assert "refused" not in events(err, "HARNESS_PASS_CHECKED")[1]
