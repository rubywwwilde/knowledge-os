"""SPEC-096 Amendment (b), AC-13: a cut reply keeps the draft's finished parts and never an incomplete review. A scripted worker (the carrier
and broker lines `AttemptState` reads) with a fake runner for the route; the broker itself in-process with a fake upstream. No network, no key."""

import base64
import http.client
import json
import socket
import tempfile
import threading
import time
from pathlib import Path

import pytest

from extraction_support import obj
from harness_support import events, items
from test_amendment4 import CIDS
from test_extraction_cli import QUOTE
from test_harness_broker import Stand, Upstream, message  # noqa: F401
from test_harness_budget import decided, process, stand  # noqa: F401

from kos_graph.harness import broker, inputs, passes, pins, runner
from kos_graph.harness.runner import AttemptState
from kos_graph.store import Store

DIGEST = "d" * 64
CAP = pins.MAX_OUTPUT_TOKENS


def b64(data) -> str:
    return base64.b64encode(data if isinstance(data, bytes) else data.encode()).decode()


def part(first: int, count: int, **more) -> str:
    return items(*[obj(f"o{n}", "organization", f"Company {n}", QUOTE) for n in range(first, first + count)], **more)


def broker_rows(*outs, status=200, quota=False):
    """One request and its outcome for each of `outs` (output tokens), the outcomes arriving in the order given by `order`."""
    rows = []
    for n, tokens in enumerate(outs, 1):
        rows.append({"event": "request", "request": n, "request_bytes": 1000, "charged_upper_usd": 0.01, "temperature": 0, "thinking": "disabled"})
    for n, tokens in reversed(list(enumerate(outs, 1))):             # out of request order, as parallel helpers' replies come
        rows.append({"event": "outcome", "request": n, "status": status, "provider": "wafer", "input_tokens": 1000, "output_tokens": tokens,
                     "cost_usd": 0.005, "reserved_usd": 0.01, "charged_upper_usd": 0.005, "finish": "max_tokens" if tokens >= CAP else "tool_use",     # SPEC-104 C12.6: a cut is how the reply ended
                     **({"quota": True} if quota else {})})
    return rows


def worker(parts, outs, *, returncode=1, single=None, status=200, quota=False, spec=None):
    """The result of a worker that wrote `parts` (texts) or `single`, got replies of `outs` tokens and exited with `returncode`."""
    state = AttemptState(DIGEST)
    for row in broker_rows(*outs, status=status, quota=quota):
        state.receive_broker(row)
    if single is not None:
        state.receive_worker({"carrier_answer": b64(single), "bundle_sha256": DIGEST, "bundle_bytes": 1})
    elif parts:
        state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    result = state.result(returncode=returncode, seconds=5.0)
    if spec is not None:
        result.limit = spec.limit
    return result


class Steps:
    """A fake runner: each step is a `Result` or a function of the spec giving one."""

    def __init__(self, *steps):
        self.steps, self.specs, self.now = list(steps), [], 1000.0

    def clock(self):
        return self.now

    def __call__(self, spec):
        self.specs.append(spec)
        step = self.steps.pop(0)
        result = step(spec) if callable(step) else step
        result.limit = spec.limit
        self.now += 10
        return result


def reviewed(text):
    return lambda spec: runner.Result(outcome="answered", answer=text.encode(), limit=spec.limit,
                                      requests=[{"n": 1, "bytes": 100, "status": 200, "provider": "wafer", "tokens_in": 1, "tokens_out": 1,
                                                 "cost": 0.01, "charged": 0.01}])


def ended(err):
    return [(e["pass"], e["outcome"], e["reason"]) for e in events(err, "HARNESS_PASS_ENDED")]


# ---- the runner: what a failed worker came to

def test_i_a_cut_draft_with_parts_exported_is_answered_and_cut():
    result = worker([part(1, 40), part(41, 40)], [3000, CAP])
    assert result.outcome == "answered" and result.cut and result.reason is None and len(result.parts) == 2
    assert result.tokens_out_max == CAP


def test_v_a_failed_worker_with_parts_and_no_reply_at_the_cap_ends_harness_worker_exit():
    result = worker([part(1, 40), part(41, 40)], [3000, CAP - 1])
    assert (result.outcome, result.reason, result.cut) == ("failed", "harness_worker_exit", False)


def test_vi_a_cut_with_no_part_written_ends_harness_worker_exit():
    result = worker([], [CAP])
    assert (result.outcome, result.reason, result.cut) == ("failed", "harness_worker_exit", False)


def test_vi_b_a_quota_fault_after_parts_were_written_is_judged_before_the_cut():
    result = worker([part(1, 40), part(41, 40)], [3000, CAP], status=402, quota=True)
    assert result.reason == "quota_exhausted" and not result.cut


def test_vi_c_an_upstream_failure_after_parts_were_written_keeps_its_name():
    result = worker([part(1, 40), part(41, 40)], [3000, CAP], status=502)
    assert result.reason == "harness_upstream" and not result.cut


def test_vi_d_a_helpers_reply_at_the_cap_arriving_out_of_request_order_cuts_the_pass():
    result = worker([part(1, 40), part(41, 40)], [100, CAP, 200])
    assert result.cut and result.tokens_out_max == CAP and len(result.parts) == 2


def test_a_worker_that_exits_0_with_an_answer_is_not_cut_whatever_its_replies():
    state = AttemptState(DIGEST)
    for row in broker_rows(CAP):
        state.receive_broker(row)
    state.receive_worker({"type": "session", "sessionId": "session-" + "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12})
    state.receive_worker({"type": "final", "sessionId": "session-" + "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12, "reason": {"kind": "completed"}})
    state.receive_worker({"carrier_answer": b64(part(1, 3)), "bundle_sha256": DIGEST, "bundle_bytes": 1})
    result = state.result(returncode=0)
    assert result.outcome == "answered" and not result.cut


def test_the_worker_script_exports_after_a_failed_dsh_and_exits_with_its_status():
    text = runner.WORKER
    assert "|| status=$?" in text and text.index("export.py") > text.index("|| status=$?") and text.rstrip().endswith('exit "$status"')


def _finished(parts):
    state = AttemptState(DIGEST)
    for row in broker_rows(3000):
        state.receive_broker(row)
    session = "session-" + "a" * 8 + "-aaaa-aaaa-aaaa-" + "a" * 12
    state.receive_worker({"type": "session", "sessionId": session})
    state.receive_worker({"type": "final", "sessionId": session, "reason": {"kind": "completed"}})
    state.receive_worker({"carrier_parts": [b64(p) for p in parts], "bundle_sha256": DIGEST, "bundle_bytes": 1})
    return state.result(returncode=0)


# ---- the route: what a pass comes to

def test_i_a_cut_draft_keeps_its_80_items_with_an_answer_cut_remark_and_the_review_is_told(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(lambda spec: worker([part(1, 40), part(41, 40)], [3000, CAP]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert ended(err)[0] == ("1", "described", "-")
    first = events(err, "HARNESS_PASS_ENDED")[0]
    assert (first["cut"], first["parts"], first["parts_dropped"], first["tokens_out_max"]) == ("1", "2", "0", str(CAP))
    checked = events(err, "HARNESS_PASS_CHECKED")[0]
    assert (checked["proposed"], checked["kept"]) == ("80", "80")
    assert any(e["reason"] == "answer_cut" and e["item"] == "answer" for e in events(err, "HARNESS_ITEM_REMARK"))
    remarks = json.loads(script.specs[1].files[inputs.REMARKS_FILE])
    assert any(r["reason"] == "answer_cut" for r in remarks)
    assert len(json.loads(script.specs[1].files[inputs.PREVIOUS_FILE])["items"]) == 80
    assert decided(err)[0]["published"] == "1"


def test_ii_a_cut_review_is_no_output_answer_cut_the_120_item_answer_stays_and_pass_3_reviews_it(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(reviewed(items(*[obj(f"o{n}", "organization", f"Company {n}", QUOTE) for n in range(1, 121)])),
                   lambda spec: worker([part(1, 40, changed=True), part(41, 40)], [3000, CAP]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert ended(err)[:3] == [("1", "described", "-"), ("2", "no_output", "answer_cut"), ("3", "unchanged", "-")]
    assert decided(err)[0]["published"] == "1" and len(script.specs) == 3
    assert len(json.loads(script.specs[2].files[inputs.PREVIOUS_FILE])["items"]) == 120          # pass 3 is a review of the 120-item answer
    assert any(r["reason"] == "answer_cut" for r in json.loads(script.specs[2].files[inputs.REMARKS_FILE]))
    store = Store.open(data, write=False)
    assert [(r["attempt"], r["outcome"], r["reason"]) for r in store.q("SELECT * FROM run_harness_attempts ORDER BY attempt")][1] == (2, "no_output", "answer_cut")


def test_iii_a_draft_whose_part_2_of_3_is_not_json_drops_that_part_alone_and_keeps_the_others_in_order(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(_finished([part(1, 5), "not json at all", part(6, 5)]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    first = events(err, "HARNESS_PASS_ENDED")[0]
    assert (first["outcome"], first["parts"], first["parts_dropped"], first["cut"]) == ("described", "3", "1", "0")
    remark = [e for e in events(err, "HARNESS_ITEM_REMARK") if e["reason"] == "part_invalid"]
    assert len(remark) == 1 and "not_json" not in err
    assert json.loads(script.specs[1].files[inputs.PREVIOUS_FILE])["items"][0]["id"] == "o1"
    assert [i["id"] for i in json.loads(script.specs[1].files[inputs.PREVIOUS_FILE])["items"]] == [f"o{n}" for n in range(1, 11)]
    rows = json.loads(script.specs[1].files[inputs.REMARKS_FILE])
    assert [r["as_written"] for r in rows if r["reason"] == "part_invalid"] == ["answer.part2.json"]


def test_iv_a_review_whose_part_2_of_3_is_not_json_is_no_output_part_invalid_and_the_previous_answer_stands(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(reviewed(part(1, 10)), lambda spec: _finished([part(1, 5, changed=True), "[1]", part(6, 5)]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert ended(err)[:3] == [("1", "described", "-"), ("2", "no_output", "part_invalid"), ("3", "unchanged", "-")]
    assert decided(err)[0]["published"] == "1"
    assert any(r["reason"] == "part_invalid" for r in json.loads(script.specs[2].files[inputs.REMARKS_FILE]))


def test_vi_b_a_quota_fault_after_parts_stops_the_command_with_exit_8_and_starts_no_further_note(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(lambda spec: worker([part(1, 40), part(41, 40)], [3000, CAP], status=402, quota=True), reviewed(part(1, 3)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], CIDS[1])
    assert code == 8 and len(script.specs) == 1
    assert ended(err)[0][1:] == ("no_output", "quota_exhausted")


def test_vi_c_an_upstream_failure_after_parts_ends_the_pass_harness_upstream(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(lambda spec: worker([part(1, 40)], [3000, CAP], status=502), lambda spec: worker([part(1, 40)], [3000, CAP], status=502),
                   lambda spec: worker([part(1, 40)], [3000, CAP], status=502))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert {r for _, _, r in ended(err)} == {"harness_upstream"}


def test_vi_d_a_draft_with_two_helpers_one_of_them_cut_keeps_parts_1_and_2(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(lambda spec: worker([part(1, 40), part(41, 40)], [100, CAP, 200]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    first = events(err, "HARNESS_PASS_ENDED")[0]
    assert (first["outcome"], first["cut"], first["tokens_out_max"], first["parts"]) == ("described", "1", str(CAP), "2")
    assert events(err, "HARNESS_PASS_CHECKED")[0]["kept"] == "80"


def test_vi_e_a_draft_whose_every_part_is_not_json_is_no_output_part_invalid_never_described_with_0_items(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(lambda spec: _finished(["x", "y"]), lambda spec: _finished(["{}", "[]"]), lambda spec: _finished(["q"]))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert {(o, r) for _, o, r in ended(err)} == {("no_output", "part_invalid")}
    assert decided(err)[0]["published"] == "0"


def test_a_pass_ended_line_never_holds_a_parts_content(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    secret = obj("o1", "organization", "Zephyr Reed Secret", QUOTE)
    script = Steps(lambda spec: worker([items(secret), "garbage Zephyr"], [CAP]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert "Zephyr" not in "\n".join(l for l in err.splitlines() if "HARNESS" in l)


# ---- the reply cap, the money and the prompts

def test_vii_a_request_asking_for_20000_tokens_is_forwarded_with_16384_and_reserves_0_0793(monkeypatch):
    stand = Stand(monkeypatch)
    try:
        stand.start(broker.Budget(0.29, 80))
        body = message("x", max_tokens=20_000)
        body["messages"][0]["content"] = "x"
        overhead = len(broker._json(broker._generation_request(body))) - 1          # the rebuilt request is what the reservation counts
        body["messages"][0]["content"] = "x" * (broker.MAX_BYTES - overhead)         # a request of 384 KiB: the old bound, now an ordinary size
        assert len(broker._json(broker._generation_request(body))) == broker.MAX_BYTES == 384 * 1024
        assert stand.post(body)[0] == 200
        assert stand.upstream.seen[0]["max_tokens"] == 16384
        row = next(r for r in stand.rows if r["event"] == "request")
        assert row["charged_upper_usd"] == pytest.approx(0.0793, abs=0.0001)
    finally:
        stand.stop()


def test_viii_a_pass_budget_of_0_08_starts_nothing_and_0_09_starts_a_pass(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(reviewed(part(1, 3)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0], cap="0.09")                 # budget 0.08
    assert len(script.specs) == 0 and "harness_budget" in err
    script = Steps(reviewed(part(1, 3)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[1], cap="0.10")                 # budget 0.09
    assert len(script.specs) == 1 and round(script.specs[0].limit, 8) == 0.09


def test_3b_passes_that_spent_0_41_of_the_note_cap_leave_no_pass_and_0_40_leaves_one(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    for spent, passes_run, why in ((0.41, 1, "note_cap"), (0.40, 2, "unchanged")):
        cost = lambda spec, s=spent: runner.Result(outcome="answered", answer=part(1, 3).encode(), limit=spec.limit,
                                                   requests=[{"n": 1, "bytes": 1, "status": 200, "provider": "wafer", "tokens_in": 1, "tokens_out": 1,
                                                              "cost": s, "charged": s}])
        script = Steps(cost, reviewed(items(changed=False)))
        cid = CIDS[0] if spent == 0.41 else CIDS[1]
        code, out, err = process(lake, data, capsys, monkeypatch, script, cid, cap="1.0")
        assert len(script.specs) == passes_run and decided(err)[0]["reason"] == why


def test_the_pins_of_the_amendment():
    assert (pins.MAX_OUTPUT_TOKENS, broker.MAX_OUTPUT, pins.MIN_PASS_USD, pins.ANSWER_PARTS, pins.PART_ITEMS) == (16384, 16384, 0.09, 16, 40)
    assert "maxTokens: 16384" in Path(runner.__file__).read_text() and "maxTokens: 6000" not in Path(runner.__file__).read_text()


@pytest.mark.parametrize("review", [False, True])
@pytest.mark.parametrize("backfill", [False, True])
def test_ix_the_prompts_hold_the_parts_rule_and_the_16384_sentence_and_no_6000(review, backfill):
    text = passes.render(review=review, backfill=backfill, chars=100, runs=[0], known_rows=1, known_cut=0, header_cut=0, previous_items=120)
    for must in ("/work/scratch/answer.json", "answer.part1.json", "Never put more than 40 items in one file",
                 "first delete every answer file you wrote before", "One model reply is at most 16,384 tokens; a file of 40 items fits in one."):
        assert must in text, must
    assert "6,000" not in text and "6000" not in text and not __import__("re").findall(r"\{[A-Z_]+\}", text)
    assert ("which holds 120 items, in parts as above" in text) == review and ("Write only the changes" in text) == review
    assert ("answer_cut (the earlier pass was cut" in text and "part_invalid (one of its part files" in text) == review
    assert text.index("answer.part1.json") < text.index("in parts as above") if review else True


def test_a_cut_review_that_says_changed_false_is_still_no_output_answer_cut_and_the_earlier_answer_stays(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(reviewed(items(*[obj(f"o{n}", "organization", f"Company {n}", QUOTE) for n in range(1, 121)])),
                   lambda spec: worker([part(1, 40, changed=False), part(41, 40)], [3000, CAP]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    assert ended(err)[:3] == [("1", "described", "-"), ("2", "no_output", "answer_cut"), ("3", "unchanged", "-")]
    assert decided(err)[0]["published"] == "1" and len(script.specs) == 3


def test_the_remark_a_lost_review_hands_on_is_marked_as_the_earlier_reviews_not_the_previous_answers(stand, capsys, monkeypatch):
    lake, data, tmp = stand
    script = Steps(reviewed(part(1, 10)), lambda spec: worker([part(1, 5, changed=True)], [CAP]), reviewed(items(changed=False)))
    code, out, err = process(lake, data, capsys, monkeypatch, script, CIDS[0])
    rows = [r for r in json.loads(script.specs[2].files[inputs.REMARKS_FILE]) if r["reason"] == "answer_cut"]
    assert [r["item"] for r in rows] == ["earlier_review"]
    assert 'a row whose item is "earlier_review"' in passes.render(review=True, backfill=False, chars=1, runs=[0], known_rows=1, known_cut=0,
                                                               header_cut=0, previous_items=10)
