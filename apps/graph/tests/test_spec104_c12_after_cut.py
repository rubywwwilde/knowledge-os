"""SPEC-104 C12.11, AC-45 (T-165): after a pass's first cut, every later request of its worker carries the retry's sampling (B's temperature and
top_p), chosen at its reservation; before the cut, and in a pass with no cut, nothing sent changes. The broker in-process on a unix socket and the
fake upstream that cuts (`c12_support`, as AC-41's tests); no network, no key."""

import json
import re
import threading
import time

import pytest

from c12_support import CutStand, cut_reply, error_event, short_reply, turn_request

from kos_graph.harness import broker


@pytest.fixture
def made(monkeypatch):
    stands = []
    monkeypatch.setattr(broker, "KEEPALIVE_SECONDS", 0.4, raising=False)
    monkeypatch.setattr(broker, "WAIT_STEP", 0.05, raising=False)

    def build(replies, **more):
        stands.append(CutStand(monkeypatch, replies, **more))
        return stands[-1]
    yield build
    for stand in stands:
        stand.stop()


def body_with_no_cut(stand, request, sampling=None):
    """The bytes the broker sends for `request` in a pass with no cut (the code at `5601627` sends these in every case)."""
    return broker._json(broker._generation_request(request, stand.recipient, sampling))


def at_b(raw):
    """`raw` with B's temperature and top_p in place of the pass's, top_p right after temperature (as the retry's body is made)."""
    return broker._json(broker.retry_payload(json.loads(raw)))


def sent_for(stand, n):
    """The upstream's body for the worker request `turn_request(n)` (each carries its own "go n")."""
    found = [raw for raw in stand.upstream.raw if f'"go {n}"'.encode() in raw]
    return found


# ---- (a) at the defaults: the worker's second request (the upstream's third) carries B's values

def test_a_after_the_first_cut_the_workers_next_request_carries_bs_temperature_and_top_p_and_nothing_else_differs(made):
    stand = made([cut_reply(), short_reply(), short_reply()]).start()
    stand.post(turn_request(1))
    stand.post(turn_request(2))
    raws = stand.upstream.raw
    assert len(raws) == 3
    assert raws[0] == body_with_no_cut(stand, turn_request(1))                       # before the cut: unchanged
    no_cut = body_with_no_cut(stand, turn_request(2))
    assert re.subn(rb'"temperature":0(?=[,}])', b'"temperature":1.0,"top_p":0.95', no_cut) == (raws[2], 1)
    third = json.loads(raws[2])
    assert (third["temperature"], third["top_p"]) == (1.0, 0.95)
    rows = stand.rows_of("request")
    assert [r["retry_of"] for r in rows] == ["-", 1, "-"]
    assert [(r["temperature"], r["top_p"]) for r in rows] == [(0, "-"), (100, 95), (100, 95)]
    assert stand.rows_of("outcome")[2]["withheld"] == "-" and stand.rows_of("outcome")[2]["delivered"] == "ok"


# ---- (b) thinking on and a cap of 32,768 at temperature 0: they stay, only temperature and top_p change

def test_b_with_thinking_on_and_a_cap_of_32768_the_next_request_keeps_both_and_only_temperature_and_top_p_differ(made):
    sampling = {"temperature": 0, "top_p": None, "thinking_budget": 8192, "max_output": 32768}
    stand = made([cut_reply(), short_reply(), short_reply()]).start(sampling=sampling)
    stand.post(turn_request(1))
    stand.post(turn_request(2))
    before = json.loads(body_with_no_cut(stand, turn_request(2), sampling))
    after = json.loads(stand.upstream.raw[2])
    assert after["max_tokens"] == before["max_tokens"] == 32768
    assert after["thinking"] == before["thinking"] == {"type": "enabled", "budget_tokens": 8192}
    assert {k for k in set(before) | set(after) if before.get(k) != after.get(k)} == {"temperature", "top_p"}
    assert (after["temperature"], after["top_p"]) == (1.0, 0.95)
    row = stand.rows_of("request")[2]
    assert (row["temperature"], row["top_p"], row["thinking_budget"], row["max_output"]) == (100, 95, 8192, 32768)


# ---- (c) a temperature the user set: B's values after the cut, not the user's

def test_c_a_temperature_the_user_set_is_replaced_by_bs_for_every_request_after_the_first_cut(made):
    sampling = {"temperature": 30, "top_p": None, "thinking_budget": None, "max_output": 16384}
    stand = made([cut_reply(), short_reply(), short_reply()]).start(sampling=sampling)
    stand.post(turn_request(1))
    stand.post(turn_request(2))
    first, _, third = [json.loads(raw) for raw in stand.upstream.raw]
    assert first["temperature"] == 0.3 and "top_p" not in first
    assert (third["temperature"], third["top_p"]) == (1.0, 0.95)
    assert stand.upstream.raw[2] == at_b(body_with_no_cut(stand, turn_request(2), sampling))
    assert [r["temperature"] for r in stand.rows_of("request")] == [30, 100, 100]


# ---- (d) a child's request reserved before the first cut was counted keeps the pass's sampling

def test_d_a_childs_request_reserved_before_the_first_cut_was_counted_keeps_the_passes_sampling(made, monkeypatch):
    stand = made([cut_reply(), short_reply(), short_reply()]).start()
    original = broker.Handler._cut

    def counted_after_the_child(self, call, again):     # the lead's cut is counted only once the child's request is reserved
        deadline = time.monotonic() + 10
        while len(stand.rows_of("request")) < 2 and time.monotonic() < deadline:
            time.sleep(0.02)
        return original(self, call, again)
    monkeypatch.setattr(broker.Handler, "_cut", counted_after_the_child)
    answers = {}
    lead = threading.Thread(target=lambda: answers.update(lead=stand.post(turn_request(1))))
    lead.start()
    deadline = time.monotonic() + 10
    while not stand.rows_of("request") and time.monotonic() < deadline:
        time.sleep(0.02)
    child = threading.Thread(target=lambda: answers.update(child=stand.post(turn_request(2))))
    child.start()
    lead.join(30)
    child.join(30)
    assert sent_for(stand, 2) == [body_with_no_cut(stand, turn_request(2))]       # the pass's own sampling, as reserved
    assert len(sent_for(stand, 1)) == 2 and json.loads(sent_for(stand, 1)[1])["temperature"] == 1.0      # the lead's retry at B
    order = [(r["event"], r["request"], r.get("retry_of"), r.get("temperature")) for r in stand.rows
             if r["event"] in ("request", "outcome")]
    child_row = next(i for i, row in enumerate(order) if row[0] == "request" and row[1] == 2)
    cut_outcome = next(i for i, row in enumerate(order) if row[0] == "outcome" and row[1] == 1)
    assert order[child_row][2:] == ("-", 0) and child_row < cut_outcome
    assert answers["child"].events()[-1]["type"] == "message_stop" and answers["lead"].events()[-1]["type"] == "message_stop"


# ---- (e) a later request cut after the retry is the pass's second cut: it stops the pass, and it was sent at B

def test_e_a_later_request_cut_after_the_retry_stops_the_pass_with_reply_cut(made):
    stand = made([cut_reply(), short_reply(), cut_reply()]).start()
    stand.post(turn_request(1))
    two = stand.post(turn_request(2))
    assert error_event(two) == ("error", "invalid_request_error", "reply_cut")
    assert len(stand.upstream.raw) == 3 and json.loads(stand.upstream.raw[2])["temperature"] == 1.0
    assert stand.rows_of("outcome")[2]["withheld"] == "stop" and stand.rows_of("stop")[0]["cuts"] == 2
    assert stand.rows_of("request")[2]["temperature"] == 100


# ---- (f) a request rebuilt while `cuts` was 0 and reserved after the first cut was counted carries B's values: the choice is at reservation

def test_f_a_request_rebuilt_before_the_first_cut_and_reserved_after_it_was_counted_carries_bs_sampling(made, monkeypatch):
    stand = made([cut_reply(gaps={0: 0.6}), short_reply(), short_reply()]).start()
    original = broker.last_turn
    held = threading.Event()

    def hook(messages):                     # runs between the rebuild and the reservation in `do_POST`
        if any(m.get("content") == "go 2" for m in messages):
            held.set()
            deadline = time.monotonic() + 10
            while stand.server.cuts < 1 and time.monotonic() < deadline:
                time.sleep(0.02)
        return original(messages)
    monkeypatch.setattr(broker, "last_turn", hook)
    answers = {}
    lead = threading.Thread(target=lambda: answers.update(lead=stand.post(turn_request(1))))
    lead.start()
    time.sleep(0.2)
    child = threading.Thread(target=lambda: answers.update(child=stand.post(turn_request(2))))
    child.start()
    assert held.wait(5)
    lead.join(30)
    child.join(30)
    assert stand.server.cuts == 1
    assert sent_for(stand, 2) == [at_b(body_with_no_cut(stand, turn_request(2)))]
    child_row = [r for r in stand.rows_of("request") if r["retry_of"] == "-" and r["request"] != 1]
    assert len(child_row) == 1 and (child_row[0]["temperature"], child_row[0]["top_p"]) == (100, 95)


# ---- a cut whose worker was gone counts: the request dsh sends again carries B's values; a cut from a denied provider counts none

def test_a_cut_whose_worker_was_gone_counts_so_the_request_sent_again_carries_bs_sampling(made):
    stand = made([cut_reply(status_delay=0.2, gaps={3: 2.0}), short_reply()]).start()
    stand.post(turn_request(1), hold_open=lambda sock: sock.close())
    deadline = time.monotonic() + 10
    while not stand.rows_of("outcome") and time.monotonic() < deadline:
        time.sleep(0.05)
    assert stand.rows_of("outcome")[0]["delivered"] == "closed" and stand.server.cuts == 1
    stand.post(turn_request(1))                                                  # dsh's own resend: a new request of the worker
    assert len(stand.upstream.raw) == 2 and stand.upstream.raw[1] == at_b(stand.upstream.raw[0])
    assert [(r["temperature"], r["retry_of"]) for r in stand.rows_of("request")] == [(0, "-"), (100, "-")]


def test_a_cut_from_a_provider_the_pin_denies_counts_no_cut_and_the_next_request_keeps_the_passes_sampling(made):
    stand = made([cut_reply(last_provider="intruder"), short_reply()]).start()
    stand.post(turn_request(1))
    assert [r["withheld"] for r in stand.rows_of("outcome")] == ["denied_provider"] and stand.server.cuts == 0
    stand.post(turn_request(2))
    assert stand.upstream.raw[1] == body_with_no_cut(stand, turn_request(2))
    assert [r["temperature"] for r in stand.rows_of("request")] == [0, 0]


# ---- no cut: every request carries the pass's own sampling (AC-43's pins cover the bodies)

def test_a_pass_with_no_cut_sends_every_request_at_its_own_sampling(made):
    stand = made([short_reply(), short_reply()]).start()
    stand.post(turn_request(1))
    stand.post(turn_request(2))
    assert stand.upstream.raw == [body_with_no_cut(stand, turn_request(1)), body_with_no_cut(stand, turn_request(2))]
    assert [(r["temperature"], r["top_p"]) for r in stand.rows_of("request")] == [(0, "-"), (0, "-")]


def test_after_cut_gives_bs_temperature_and_top_p_and_keeps_the_rest():
    pass_sampling = {"temperature": 30, "top_p": None, "thinking_budget": 8192, "max_output": 32768}
    assert broker.after_cut(pass_sampling) == {"temperature": 100, "top_p": 95, "thinking_budget": 8192, "max_output": 32768}
    assert pass_sampling["temperature"] == 30                                   # the pass's own is not changed
